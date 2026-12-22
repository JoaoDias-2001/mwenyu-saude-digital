from __future__ import annotations

from datetime import date, datetime, time, timedelta
import secrets
from typing import Any

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.permissions import get_client_ip, require_csrf_web, require_roles
from app.core.security import ensure_utc
from app.models.appointment import Appointment
from app.models.base import utc_now
from app.models.session import UserSession
from app.models.triage import TriageSession
from app.repositories.appointment_repository import AppointmentRepository
from app.routers.templates import (
    extract_validation_error,
    is_htmx_request,
    parse_checkbox,
    parse_optional_int,
    render_template,
)
from app.schemas.appointment import (
    AppointmentCancelInput,
    AppointmentCreateInput,
    AppointmentObservationsInput,
    AppointmentRescheduleInput,
    AvailabilityCreateInput,
    AvailabilityUpdateInput,
    ConsultationMessageCreateInput,
    VideoLinkUpdateInput,
)
from app.services.admin_service import AdminService
from app.services.appointments.service import AppointmentService
from app.services.appointments.timezone_utils import to_luanda
from app.services.exceptions import (
    ConflictDomainError,
    DomainError,
    NotFoundDomainError,
    PermissionDomainError,
    ValidationDomainError,
)
from app.services.telemedicine.service import TelemedicineService

router = APIRouter(tags=["appointments"])

STATUS_META_PT: dict[str, tuple[str, str, str]] = {
    "REQUESTED": ("Solicitada (aguarda confirmação)", "warning", "clock"),
    "CONFIRMED": ("Confirmada", "primary", "check"),
    "IN_PROGRESS": ("Em curso", "success", "stethoscope"),
    "COMPLETED": ("Concluída", "secondary", "check"),
    "CANCELLED": ("Cancelada", "danger", "danger"),
    "RESCHEDULED": ("Reagendada", "offline", "clock"),
    "NO_SHOW": ("Não comparência", "danger", "warning"),
}

CONSULTATION_TYPE_LABELS: dict[str, str] = {
    "TELECONSULTA": "Teleconsulta (vídeo + mensagens)",
    "PRESENCIAL": "Consulta Presencial",
}

ASYNC_CHANNEL_NOTICE = (
    "As mensagens assíncronas constituem um canal complementar de acompanhamento da consulta "
    "e podem não ser acompanhadas em tempo real. Em caso de urgência, procure imediatamente "
    "uma unidade sanitária."
)

VIDEO_PRIVACY_NOTICE = (
    "A videoconferência decorre numa plataforma externa validada pela lista branca institucional "
    "(modo de protótipo académico). A abertura da ligação não conclui automaticamente a consulta."
)


def _compute_ui_experience_state(appointment: Appointment) -> dict[str, str]:
    """Determina o estado visual distinto da experiência de teleconsulta (Fase 7)."""
    now = utc_now()
    start_utc = ensure_utc(appointment.scheduled_start_at)
    minutes_until = (start_utc - now).total_seconds() / 60.0

    if appointment.status == "REQUESTED":
        return {
            "code": "UNCONFIRMED",
            "label": "Consulta ainda não confirmada",
            "variant": "warning",
            "icon": "clock",
            "hint": "O profissional responsável irá confirmar o horário e disponibilizar o acesso.",
        }
    if appointment.status == "CANCELLED":
        return {
            "code": "CANCELLED",
            "label": "Consulta cancelada",
            "variant": "danger",
            "icon": "danger",
            "hint": "Esta marcação foi cancelada e a ligação de videoconferência foi desactivada.",
        }
    if appointment.status == "RESCHEDULED":
        return {
            "code": "RESCHEDULED",
            "label": "Consulta reagendada",
            "variant": "offline",
            "icon": "clock",
            "hint": "Esta marcação foi substituída por um novo horário registado no histórico.",
        }
    if appointment.status == "COMPLETED":
        return {
            "code": "COMPLETED",
            "label": "Consulta concluída",
            "variant": "secondary",
            "icon": "check",
            "hint": "O atendimento foi formalmente encerrado pelo profissional. O histórico permanece disponível para leitura.",
        }
    if appointment.status == "NO_SHOW":
        return {
            "code": "NO_SHOW",
            "label": "Não comparência registada",
            "variant": "danger",
            "icon": "warning",
            "hint": "Registo administrativo de ausência na consulta agendada.",
        }
    if appointment.video_unavailable:
        return {
            "code": "VIDEO_UNAVAILABLE",
            "label": "Ligação de vídeo indisponível",
            "variant": "offline",
            "icon": "wifi",
            "hint": "O vídeo encontra-se temporariamente indisponível. Continue o acompanhamento através das mensagens assíncronas abaixo.",
        }
    if appointment.status == "IN_PROGRESS":
        return {
            "code": "IN_PROGRESS",
            "label": "Consulta em curso",
            "variant": "success",
            "icon": "stethoscope",
            "hint": "O profissional iniciou o atendimento. Utilize a ligação externa segura ou as mensagens internas.",
        }
    if appointment.status == "CONFIRMED" and -15 <= minutes_until <= 30:
        return {
            "code": "STARTING_SOON",
            "label": "Consulta prestes a iniciar",
            "variant": "primary",
            "icon": "clock",
            "hint": "Verifique a sua ligação de rede, câmara e microfone antes de abrir a sala externa.",
        }
    return {
        "code": "CONFIRMED",
        "label": "Consulta confirmada",
        "variant": "primary",
        "icon": "check",
        "hint": "A consulta está confirmada. Regresse a esta página no horário marcado (hora de Luanda).",
    }


def _parse_iso_date(raw: str | None) -> date | None:
    if not raw or not raw.strip():
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        return None


def _parse_luanda_date_time(date_str: str, time_str: str) -> datetime:
    try:
        d = date.fromisoformat(date_str.strip())
        t = time.fromisoformat(time_str.strip())
    except ValueError as exc:
        raise ValidationDomainError("Indique uma data e hora válidas.") from exc
    return datetime.combine(d, t)


def _parse_slot_datetime(raw: str) -> datetime:
    cleaned = raw.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValidationDomainError("Horário seleccionado inválido.") from exc


def _raise_http_for_domain_error(exc: DomainError) -> None:
    if isinstance(exc, NotFoundDomainError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, PermissionDomainError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if isinstance(exc, ConflictDomainError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def _build_detail_context(
    db: Session,
    *,
    session: UserSession,
    appointment: Appointment,
    error_message: str | None = None,
    success_message: str | None = None,
    show_thread_feedback: bool = False,
) -> dict[str, Any]:
    actor = session.user
    accessible_video_url = TelemedicineService.get_accessible_video_url(appointment, actor)
    embeddable_video_url = TelemedicineService.get_embeddable_video_url(appointment, actor)
    messages = AppointmentRepository.list_messages_for_appointment(db, appointment.id)
    can_reschedule = appointment.status in {"REQUESTED", "CONFIRMED"}
    reschedule_slots = (
        AppointmentService.get_available_slots(db, professional_id=appointment.professional_id)[:20]
        if can_reschedule
        else []
    )
    can_send_messages = appointment.status in {"REQUESTED", "CONFIRMED", "IN_PROGRESS"}
    can_cancel = appointment.status in {"REQUESTED", "CONFIRMED", "IN_PROGRESS"}

    return {
        "appointment": appointment,
        "ui_state": _compute_ui_experience_state(appointment),
        "status_meta": STATUS_META_PT,
        "type_labels": CONSULTATION_TYPE_LABELS,
        "accessible_video_url": accessible_video_url,
        "embeddable_video_url": embeddable_video_url,
        "embeddable_video_domains": settings.embeddable_video_domain_list,
        "messages": messages,
        "can_send_messages": can_send_messages,
        "can_cancel": can_cancel,
        "can_reschedule": can_reschedule,
        "reschedule_slots": reschedule_slots,
        "async_notice": ASYNC_CHANNEL_NOTICE,
        "video_privacy_notice": VIDEO_PRIVACY_NOTICE,
        "allowed_video_domains": settings.allowed_video_domain_list,
        "video_url_placeholder": f"https://{settings.default_video_provider_host}/mwenyu-sala-exemplo",
        "error_message": error_message,
        "success_message": success_message,
        "show_thread_feedback": show_thread_feedback,
    }


# =============================================================================
# ROTAS DO PACIENTE (Fase 3 / UI-PAT-07)
# =============================================================================


@router.get("/appointments", response_class=HTMLResponse)
def patient_appointments_list(
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
):
    all_appointments = AppointmentService.list_appointments_for_actor(db, actor=session.user)
    active_appointments = [
        apt for apt in all_appointments if apt.status in {"REQUESTED", "CONFIRMED", "IN_PROGRESS"}
    ]
    return render_template(
        request,
        "appointments/patient_list.html",
        {
            "appointments": active_appointments,
            "is_history_view": False,
            "status_meta": STATUS_META_PT,
            "type_labels": CONSULTATION_TYPE_LABELS,
            "selected_status": "",
        },
        session=session,
    )


@router.get("/appointments/history", response_class=HTMLResponse)
def patient_appointments_history(
    request: Request,
    status_filter: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
):
    clean_status = status_filter.strip().upper() if status_filter and status_filter.strip() else None
    appointments = AppointmentService.list_appointments_for_actor(
        db, actor=session.user, status=clean_status
    )
    return render_template(
        request,
        "appointments/patient_list.html",
        {
            "appointments": appointments,
            "is_history_view": True,
            "status_meta": STATUS_META_PT,
            "type_labels": CONSULTATION_TYPE_LABELS,
            "selected_status": clean_status or "",
        },
        session=session,
    )


@router.get("/appointments/slots", response_class=HTMLResponse)
def patient_available_slots_partial(
    request: Request,
    professional_id: str | None = Query(default=None),
    target_date: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
):
    prof_id = parse_optional_int(professional_id)
    parsed_date = _parse_iso_date(target_date)
    slots = (
        AppointmentService.get_available_slots(
            db,
            professional_id=prof_id,
            target_date_luanda=parsed_date,
        )
        if prof_id
        else []
    )
    return render_template(
        request,
        "appointments/partials/slots_picker.html",
        {
            "slots": slots,
            "selected_professional_id": prof_id,
            "selected_date": target_date or "",
            "selected_slot_iso": "",
        },
        session=session,
    )


def _render_patient_new_form(
    request: Request,
    db: Session,
    session: UserSession,
    *,
    health_unit_id: int | None = None,
    specialty: str | None = None,
    professional_id: int | None = None,
    target_date: str | None = None,
    selected_slot_iso: str = "",
    consultation_type: str = "TELECONSULTA",
    reason_summary: str = "",
    triage_session_id: int | None = None,
    client_operation_id: str | None = None,
    error_message: str | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    units = AdminService.list_health_units(db, only_active=True)
    professionals = AppointmentService.list_eligible_professionals(
        db,
        health_unit_id=health_unit_id,
        specialty=specialty,
    )

    selected_prof = None
    if professional_id:
        selected_prof = next((p for p in professionals if p.id == professional_id), None)
    elif professionals:
        selected_prof = professionals[0]
        professional_id = selected_prof.id

    parsed_date = _parse_iso_date(target_date)
    slots = (
        AppointmentService.get_available_slots(
            db,
            professional_id=professional_id,
            target_date_luanda=parsed_date,
        )
        if professional_id
        else []
    )

    linked_triage = None
    if triage_session_id and session.user.patient_profile is not None:
        candidate = db.get(TriageSession, triage_session_id)
        if candidate is not None and candidate.patient_id == session.user.patient_profile.id:
            linked_triage = candidate
        else:
            triage_session_id = None

    return render_template(
        request,
        "appointments/patient_new.html",
        {
            "health_units": units,
            "professionals": professionals,
            "selected_health_unit_id": health_unit_id,
            "selected_specialty": specialty or "",
            "selected_professional_id": professional_id,
            "selected_professional": selected_prof,
            "selected_date": target_date or "",
            "slots": slots,
            "selected_slot_iso": selected_slot_iso,
            "consultation_type": consultation_type,
            "type_labels": CONSULTATION_TYPE_LABELS,
            "reason_summary": reason_summary,
            "linked_triage": linked_triage,
            "triage_session_id": triage_session_id,
            "client_operation_id": client_operation_id or secrets.token_hex(16),
            "error_message": error_message,
        },
        session=session,
        status_code=status_code,
    )


@router.get("/appointments/new", response_class=HTMLResponse)
def patient_new_appointment_page(
    request: Request,
    health_unit_id: str | None = Query(default=None),
    specialty: str | None = Query(default=None),
    professional_id: str | None = Query(default=None),
    target_date: str | None = Query(default=None),
    triage_session_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
):
    return _render_patient_new_form(
        request,
        db,
        session,
        health_unit_id=parse_optional_int(health_unit_id),
        specialty=specialty,
        professional_id=parse_optional_int(professional_id),
        target_date=target_date,
        triage_session_id=parse_optional_int(triage_session_id),
    )


@router.post("/appointments/new")
def patient_create_appointment_submit(
    request: Request,
    professional_id: str = Form(...),
    scheduled_start_at: str = Form(...),
    consultation_type: str = Form(default="TELECONSULTA"),
    reason_summary: str = Form(default=""),
    triage_session_id: str = Form(default=""),
    client_operation_id: str = Form(default=""),
    target_date: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    prof_id = parse_optional_int(professional_id)
    triage_id = parse_optional_int(triage_session_id)
    try:
        if not prof_id:
            raise ValidationDomainError("Seleccione um profissional verificado.")
        parsed_slot = _parse_slot_datetime(scheduled_start_at)
        payload = AppointmentCreateInput(
            professional_id=prof_id,
            scheduled_start_at=parsed_slot,
            consultation_type=consultation_type,
            reason_summary=reason_summary or None,
            triage_session_id=triage_id,
            client_operation_id=client_operation_id or None,
        )
        appointment = AppointmentService.create_appointment(
            db,
            actor=session.user,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except ValidationError as exc:
        return _render_patient_new_form(
            request,
            db,
            session,
            professional_id=prof_id,
            target_date=target_date,
            selected_slot_iso=scheduled_start_at,
            consultation_type=consultation_type,
            reason_summary=reason_summary,
            triage_session_id=triage_id,
            client_operation_id=client_operation_id or None,
            error_message=extract_validation_error(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    except ConflictDomainError as exc:
        return _render_patient_new_form(
            request,
            db,
            session,
            professional_id=prof_id,
            target_date=target_date,
            selected_slot_iso="",
            consultation_type=consultation_type,
            reason_summary=reason_summary,
            triage_session_id=triage_id,
            error_message=str(exc),
            status_code=status.HTTP_409_CONFLICT,
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainError as exc:
        return _render_patient_new_form(
            request,
            db,
            session,
            professional_id=prof_id,
            target_date=target_date,
            selected_slot_iso=scheduled_start_at,
            consultation_type=consultation_type,
            reason_summary=reason_summary,
            triage_session_id=triage_id,
            error_message=str(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url=f"/appointments/{appointment.id}?created=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/appointments/{appointment_id}", response_class=HTMLResponse)
def patient_appointment_detail(
    appointment_id: int,
    request: Request,
    created: str | None = Query(default=None),
    cancelled: str | None = Query(default=None),
    rescheduled: str | None = Query(default=None),
    msg_sent: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
):
    try:
        appointment = AppointmentService.get_appointment_for_actor(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            ip_address=get_client_ip(request),
        )
    except DomainError as exc:
        _raise_http_for_domain_error(exc)

    success_message = None
    if created == "1":
        success_message = "Pedido de consulta registado com sucesso. Aguarde a confirmação do profissional."
    elif cancelled == "1":
        success_message = "Consulta cancelada com sucesso. O horário foi libertado."
    elif rescheduled == "1":
        success_message = "Consulta reagendada com sucesso. A marcação anterior ficou preservada no histórico."
    elif msg_sent == "1":
        success_message = "Mensagem enviada com sucesso."

    ctx = _build_detail_context(
        db,
        session=session,
        appointment=appointment,
        success_message=success_message,
    )
    return render_template(request, "appointments/patient_detail.html", ctx, session=session)


@router.post("/appointments/{appointment_id}/cancel")
def patient_cancel_appointment(
    appointment_id: int,
    request: Request,
    confirm_cancel: str | None = Form(default=None),
    cancellation_reason: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        appointment = AppointmentService.get_appointment_for_actor(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            ip_address=get_client_ip(request),
        )
    except DomainError as exc:
        _raise_http_for_domain_error(exc)

    if not parse_checkbox(confirm_cancel):
        ctx = _build_detail_context(
            db,
            session=session,
            appointment=appointment,
            error_message="Assinale a confirmação de intenção antes de cancelar a consulta.",
        )
        return render_template(
            request,
            "appointments/patient_detail.html",
            ctx,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    try:
        AppointmentService.cancel_appointment(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            data=AppointmentCancelInput(cancellation_reason=cancellation_reason or None),
            ip_address=get_client_ip(request),
        )
    except (ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        ctx = _build_detail_context(db, session=session, appointment=appointment, error_message=msg)
        return render_template(
            request,
            "appointments/patient_detail.html",
            ctx,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url=f"/appointments/{appointment_id}?cancelled=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/appointments/{appointment_id}/reschedule")
def patient_reschedule_appointment(
    appointment_id: int,
    request: Request,
    new_scheduled_start_at: str = Form(...),
    reason: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        appointment = AppointmentService.get_appointment_for_actor(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            ip_address=get_client_ip(request),
        )
    except DomainError as exc:
        _raise_http_for_domain_error(exc)

    try:
        parsed_slot = _parse_slot_datetime(new_scheduled_start_at)
        new_apt = AppointmentService.reschedule_appointment(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            data=AppointmentRescheduleInput(
                new_scheduled_start_at=parsed_slot,
                reason=reason or None,
            ),
            ip_address=get_client_ip(request),
        )
    except (ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        code = status.HTTP_409_CONFLICT if isinstance(exc, ConflictDomainError) else status.HTTP_400_BAD_REQUEST
        ctx = _build_detail_context(db, session=session, appointment=appointment, error_message=msg)
        return render_template(
            request,
            "appointments/patient_detail.html",
            ctx,
            session=session,
            status_code=code,
        )

    return RedirectResponse(
        url=f"/appointments/{new_apt.id}?rescheduled=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/appointments/{appointment_id}/messages")
def patient_send_message(
    appointment_id: int,
    request: Request,
    body: str = Form(...),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        payload = ConsultationMessageCreateInput(body=body)
        AppointmentService.send_message(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            data=payload,
            ip_address=get_client_ip(request),
        )
        appointment = AppointmentService.get_appointment_for_actor(
            db, actor=session.user, appointment_id=appointment_id
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        appointment = AppointmentService.get_appointment_for_actor(
            db, actor=session.user, appointment_id=appointment_id
        )
        htmx = is_htmx_request(request)
        ctx = _build_detail_context(
            db,
            session=session,
            appointment=appointment,
            error_message=msg,
            show_thread_feedback=htmx,
        )
        tpl = (
            "appointments/partials/messages_thread.html"
            if htmx
            else "appointments/patient_detail.html"
        )
        return render_template(
            request,
            tpl,
            ctx,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if is_htmx_request(request):
        ctx = _build_detail_context(
            db,
            session=session,
            appointment=appointment,
            success_message="Mensagem enviada com sucesso.",
            show_thread_feedback=True,
        )
        return render_template(
            request,
            "appointments/partials/messages_thread.html",
            ctx,
            session=session,
        )

    return RedirectResponse(
        url=f"/appointments/{appointment_id}?msg_sent=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


# =============================================================================
# ROTAS DO PROFISSIONAL — DISPONIBILIDADE (Fase 4)
# =============================================================================


@router.get("/professional/availability", response_class=HTMLResponse)
def professional_availability_list(
    request: Request,
    saved: str | None = Query(default=None),
    deactivated: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
):
    availabilities = AppointmentService.list_professional_availabilities(
        db,
        actor=session.user,
        ip_address=get_client_ip(request),
    )
    availability_rows = [
        {
            "availability": av,
            "has_active": AppointmentRepository.has_active_appointments_for_availability(db, av.id),
        }
        for av in availabilities
    ]
    success_message = None
    if saved == "1":
        success_message = "Período de disponibilidade guardado com sucesso."
    elif deactivated == "1":
        success_message = "Período de disponibilidade desactivado com sucesso."

    return render_template(
        request,
        "appointments/professional_availability_list.html",
        {
            "availability_rows": availability_rows,
            "success_message": success_message,
            "error_message": None,
        },
        session=session,
    )


@router.get("/professional/availability/new", response_class=HTMLResponse)
def professional_availability_new_page(
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
):
    tomorrow = (to_luanda(utc_now()) + timedelta(days=1)).date().isoformat()
    units = AdminService.list_health_units(db, only_active=True)
    default_unit = (
        session.user.professional_profile.health_unit_id
        if session.user.professional_profile
        else None
    )
    return render_template(
        request,
        "appointments/professional_availability_form.html",
        {
            "is_edit": False,
            "availability": None,
            "health_units": units,
            "form_values": {
                "availability_date": tomorrow,
                "start_time": "09:00",
                "end_time": "12:00",
                "slot_duration_minutes": settings.appointment_default_duration_minutes,
                "health_unit_id": default_unit,
                "notes": "",
                "is_active": True,
            },
            "error_message": None,
        },
        session=session,
    )


@router.post("/professional/availability/new")
def professional_availability_create(
    request: Request,
    availability_date: str = Form(...),
    start_time: str = Form(...),
    end_time: str = Form(...),
    slot_duration_minutes: int = Form(default=30),
    health_unit_id: str = Form(default=""),
    notes: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    unit_id = parse_optional_int(health_unit_id)
    try:
        starts_local = _parse_luanda_date_time(availability_date, start_time)
        ends_local = _parse_luanda_date_time(availability_date, end_time)
        payload = AvailabilityCreateInput(
            starts_at=starts_local,
            ends_at=ends_local,
            slot_duration_minutes=slot_duration_minutes,
            health_unit_id=unit_id,
            notes=notes or None,
        )
        AppointmentService.create_availability(
            db,
            actor=session.user,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except (ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        code = status.HTTP_409_CONFLICT if isinstance(exc, ConflictDomainError) else status.HTTP_400_BAD_REQUEST
        units = AdminService.list_health_units(db, only_active=True)
        return render_template(
            request,
            "appointments/professional_availability_form.html",
            {
                "is_edit": False,
                "availability": None,
                "health_units": units,
                "form_values": {
                    "availability_date": availability_date,
                    "start_time": start_time,
                    "end_time": end_time,
                    "slot_duration_minutes": slot_duration_minutes,
                    "health_unit_id": unit_id,
                    "notes": notes,
                    "is_active": True,
                },
                "error_message": msg,
            },
            session=session,
            status_code=code,
        )

    return RedirectResponse(
        url="/professional/availability?saved=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/professional/availability/{availability_id}/edit", response_class=HTMLResponse)
def professional_availability_edit_page(
    availability_id: int,
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
):
    availability = AppointmentRepository.get_availability_by_id(db, availability_id)
    if availability is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Período não encontrado.")
    if availability.professional_id != session.user.professional_profile.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Não tem permissão para editar a disponibilidade de outro profissional.",
        )

    start_local = to_luanda(availability.starts_at)
    end_local = to_luanda(availability.ends_at)
    units = AdminService.list_health_units(db, only_active=True)
    return render_template(
        request,
        "appointments/professional_availability_form.html",
        {
            "is_edit": True,
            "availability": availability,
            "health_units": units,
            "form_values": {
                "availability_date": start_local.date().isoformat(),
                "start_time": start_local.strftime("%H:%M"),
                "end_time": end_local.strftime("%H:%M"),
                "slot_duration_minutes": availability.slot_duration_minutes,
                "health_unit_id": availability.health_unit_id,
                "notes": availability.notes or "",
                "is_active": availability.is_active,
            },
            "error_message": None,
        },
        session=session,
    )


@router.post("/professional/availability/{availability_id}/edit")
def professional_availability_update(
    availability_id: int,
    request: Request,
    availability_date: str = Form(...),
    start_time: str = Form(...),
    end_time: str = Form(...),
    slot_duration_minutes: int = Form(default=30),
    health_unit_id: str = Form(default=""),
    notes: str = Form(default=""),
    is_active: str | None = Form(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    unit_id = parse_optional_int(health_unit_id)
    active_flag = parse_checkbox(is_active)
    try:
        starts_local = _parse_luanda_date_time(availability_date, start_time)
        ends_local = _parse_luanda_date_time(availability_date, end_time)
        payload = AvailabilityUpdateInput(
            starts_at=starts_local,
            ends_at=ends_local,
            slot_duration_minutes=slot_duration_minutes,
            health_unit_id=unit_id,
            notes=notes or None,
            is_active=active_flag,
        )
        AppointmentService.update_availability(
            db,
            actor=session.user,
            availability_id=availability_id,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        code = status.HTTP_409_CONFLICT if isinstance(exc, ConflictDomainError) else status.HTTP_400_BAD_REQUEST
        availability = AppointmentRepository.get_availability_by_id(db, availability_id)
        units = AdminService.list_health_units(db, only_active=True)
        return render_template(
            request,
            "appointments/professional_availability_form.html",
            {
                "is_edit": True,
                "availability": availability,
                "health_units": units,
                "form_values": {
                    "availability_date": availability_date,
                    "start_time": start_time,
                    "end_time": end_time,
                    "slot_duration_minutes": slot_duration_minutes,
                    "health_unit_id": unit_id,
                    "notes": notes,
                    "is_active": active_flag,
                },
                "error_message": msg,
            },
            session=session,
            status_code=code,
        )

    return RedirectResponse(
        url="/professional/availability?saved=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/professional/availability/{availability_id}/deactivate")
def professional_availability_deactivate(
    availability_id: int,
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        AppointmentService.deactivate_availability(
            db,
            actor=session.user,
            availability_id=availability_id,
            ip_address=get_client_ip(request),
        )
    except DomainError as exc:
        _raise_http_for_domain_error(exc)

    return RedirectResponse(
        url="/professional/availability?deactivated=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


# =============================================================================
# ROTAS DO PROFISSIONAL — CONSULTAS E TELEMEDICINA (Fase 4 / UI-PRO-05)
# =============================================================================


@router.get("/professional/appointments", response_class=HTMLResponse)
def professional_appointments_list(
    request: Request,
    status_filter: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
):
    clean_status = status_filter.strip().upper() if status_filter and status_filter.strip() else None
    appointments = AppointmentService.list_appointments_for_actor(
        db,
        actor=session.user,
        status=clean_status,
    )
    ctx = {
        "appointments": appointments,
        "status_meta": STATUS_META_PT,
        "type_labels": CONSULTATION_TYPE_LABELS,
        "selected_status": clean_status or "",
    }
    if is_htmx_request(request):
        return render_template(
            request,
            "appointments/partials/professional_appointments_table.html",
            ctx,
            session=session,
        )
    return render_template(
        request,
        "appointments/professional_list.html",
        ctx,
        session=session,
    )


@router.get("/professional/appointments/{appointment_id}", response_class=HTMLResponse)
def professional_appointment_detail(
    appointment_id: int,
    request: Request,
    updated: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
):
    try:
        appointment = AppointmentService.get_appointment_for_actor(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            ip_address=get_client_ip(request),
        )
    except DomainError as exc:
        _raise_http_for_domain_error(exc)

    messages_map = {
        "confirmed": "Consulta confirmada com sucesso.",
        "started": "Teleconsulta marcada como em curso.",
        "completed": "Consulta concluída e encerrada com sucesso.",
        "no_show": "Registo de não comparência gravado.",
        "cancelled": "Consulta cancelada e horário libertado.",
        "rescheduled": "Consulta reagendada com rastreabilidade preservada.",
        "video": "Configuração da ligação de videoconferência actualizada.",
        "observations": "Observações profissionais guardadas.",
        "message": "Mensagem enviada ao paciente.",
    }
    ctx = _build_detail_context(
        db,
        session=session,
        appointment=appointment,
        success_message=messages_map.get(updated or ""),
    )
    return render_template(request, "appointments/professional_detail.html", ctx, session=session)


@router.post("/professional/appointments/{appointment_id}/confirm")
def professional_confirm_appointment(
    appointment_id: int,
    request: Request,
    video_meeting_url: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        AppointmentService.confirm_appointment(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            video_url=video_meeting_url.strip() or None,
            auto_generate_video_link=True,
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DomainError as exc:
        appointment = AppointmentService.get_appointment_for_actor(
            db, actor=session.user, appointment_id=appointment_id
        )
        ctx = _build_detail_context(db, session=session, appointment=appointment, error_message=str(exc))
        return render_template(
            request,
            "appointments/professional_detail.html",
            ctx,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url=f"/professional/appointments/{appointment_id}?updated=confirmed",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/professional/appointments/{appointment_id}/start")
def professional_start_appointment(
    appointment_id: int,
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        AppointmentService.start_appointment(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DomainError as exc:
        appointment = AppointmentService.get_appointment_for_actor(
            db, actor=session.user, appointment_id=appointment_id
        )
        ctx = _build_detail_context(db, session=session, appointment=appointment, error_message=str(exc))
        return render_template(
            request,
            "appointments/professional_detail.html",
            ctx,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url=f"/professional/appointments/{appointment_id}?updated=started",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/professional/appointments/{appointment_id}/complete")
def professional_complete_appointment(
    appointment_id: int,
    request: Request,
    professional_observations: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        AppointmentService.complete_appointment(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            observations=professional_observations or None,
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DomainError as exc:
        appointment = AppointmentService.get_appointment_for_actor(
            db, actor=session.user, appointment_id=appointment_id
        )
        ctx = _build_detail_context(db, session=session, appointment=appointment, error_message=str(exc))
        return render_template(
            request,
            "appointments/professional_detail.html",
            ctx,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url=f"/professional/appointments/{appointment_id}?updated=completed",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/professional/appointments/{appointment_id}/no-show")
def professional_mark_no_show(
    appointment_id: int,
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        AppointmentService.mark_no_show(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DomainError as exc:
        appointment = AppointmentService.get_appointment_for_actor(
            db, actor=session.user, appointment_id=appointment_id
        )
        ctx = _build_detail_context(db, session=session, appointment=appointment, error_message=str(exc))
        return render_template(
            request,
            "appointments/professional_detail.html",
            ctx,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url=f"/professional/appointments/{appointment_id}?updated=no_show",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/professional/appointments/{appointment_id}/cancel")
def professional_cancel_appointment(
    appointment_id: int,
    request: Request,
    cancellation_reason: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        AppointmentService.cancel_appointment(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            data=AppointmentCancelInput(cancellation_reason=cancellation_reason or None),
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        appointment = AppointmentService.get_appointment_for_actor(
            db, actor=session.user, appointment_id=appointment_id
        )
        ctx = _build_detail_context(db, session=session, appointment=appointment, error_message=msg)
        return render_template(
            request,
            "appointments/professional_detail.html",
            ctx,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url=f"/professional/appointments/{appointment_id}?updated=cancelled",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/professional/appointments/{appointment_id}/reschedule")
def professional_reschedule_appointment(
    appointment_id: int,
    request: Request,
    new_scheduled_start_at: str = Form(...),
    reason: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        parsed_slot = _parse_slot_datetime(new_scheduled_start_at)
        new_apt = AppointmentService.reschedule_appointment(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            data=AppointmentRescheduleInput(
                new_scheduled_start_at=parsed_slot,
                reason=reason or None,
            ),
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        code = status.HTTP_409_CONFLICT if isinstance(exc, ConflictDomainError) else status.HTTP_400_BAD_REQUEST
        appointment = AppointmentService.get_appointment_for_actor(
            db, actor=session.user, appointment_id=appointment_id
        )
        ctx = _build_detail_context(db, session=session, appointment=appointment, error_message=msg)
        return render_template(
            request,
            "appointments/professional_detail.html",
            ctx,
            session=session,
            status_code=code,
        )

    return RedirectResponse(
        url=f"/professional/appointments/{new_apt.id}?updated=rescheduled",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/professional/appointments/{appointment_id}/video-link")
def professional_update_video_link(
    appointment_id: int,
    request: Request,
    video_meeting_url: str = Form(default=""),
    video_unavailable: str | None = Form(default=None),
    generate_default: str | None = Form(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        appointment = AppointmentService.get_appointment_for_actor(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            ip_address=get_client_ip(request),
        )
    except DomainError as exc:
        _raise_http_for_domain_error(exc)

    try:
        unavail_flag = parse_checkbox(video_unavailable)
        target_url = video_meeting_url.strip() or None
        if parse_checkbox(generate_default) and not unavail_flag:
            target_url = TelemedicineService.generate_default_video_link(
                appointment.appointment_code
            ).normalized_url

        TelemedicineService.update_appointment_video_link(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            data=VideoLinkUpdateInput(
                video_meeting_url=target_url,
                video_unavailable=unavail_flag,
            ),
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        ctx = _build_detail_context(db, session=session, appointment=appointment, error_message=msg)
        return render_template(
            request,
            "appointments/professional_detail.html",
            ctx,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url=f"/professional/appointments/{appointment_id}?updated=video",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/professional/appointments/{appointment_id}/observations")
def professional_update_observations(
    appointment_id: int,
    request: Request,
    professional_observations: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        AppointmentService.update_professional_observations(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            data=AppointmentObservationsInput(
                professional_observations=professional_observations or None
            ),
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        appointment = AppointmentService.get_appointment_for_actor(
            db, actor=session.user, appointment_id=appointment_id
        )
        ctx = _build_detail_context(db, session=session, appointment=appointment, error_message=msg)
        return render_template(
            request,
            "appointments/professional_detail.html",
            ctx,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url=f"/professional/appointments/{appointment_id}?updated=observations",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/professional/appointments/{appointment_id}/messages")
def professional_send_message(
    appointment_id: int,
    request: Request,
    body: str = Form(...),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        payload = ConsultationMessageCreateInput(body=body)
        AppointmentService.send_message(
            db,
            actor=session.user,
            appointment_id=appointment_id,
            data=payload,
            ip_address=get_client_ip(request),
        )
        appointment = AppointmentService.get_appointment_for_actor(
            db, actor=session.user, appointment_id=appointment_id
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        appointment = AppointmentService.get_appointment_for_actor(
            db, actor=session.user, appointment_id=appointment_id
        )
        htmx = is_htmx_request(request)
        ctx = _build_detail_context(
            db,
            session=session,
            appointment=appointment,
            error_message=msg,
            show_thread_feedback=htmx,
        )
        tpl = (
            "appointments/partials/messages_thread.html"
            if htmx
            else "appointments/professional_detail.html"
        )
        return render_template(
            request,
            tpl,
            ctx,
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if is_htmx_request(request):
        ctx = _build_detail_context(
            db,
            session=session,
            appointment=appointment,
            success_message="Mensagem enviada ao paciente.",
            show_thread_feedback=True,
        )
        return render_template(
            request,
            "appointments/partials/messages_thread.html",
            ctx,
            session=session,
        )

    return RedirectResponse(
        url=f"/professional/appointments/{appointment_id}?updated=message",
        status_code=status.HTTP_303_SEE_OTHER,
    )
