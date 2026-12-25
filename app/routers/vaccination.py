from __future__ import annotations

from datetime import date
import json
import secrets
from typing import Any

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.permissions import (
    get_client_ip,
    require_authenticated_web,
    require_csrf_web,
    require_roles,
)
from app.core.security import ensure_utc
from app.models.base import utc_now
from app.models.session import UserSession
from app.repositories.vaccination_repository import VaccinationRepository
from app.routers.templates import (
    extract_validation_error,
    is_htmx_request,
    parse_checkbox,
    parse_optional_int,
    render_template,
)
from app.schemas.vaccination import (
    PatientDeclaredVaccinationInput,
    VaccinationRecordCorrectionInput,
    VaccinationRecordCreateInput,
    VaccineCatalogCreateInput,
    VaccineCatalogVersionInput,
)
from app.services.admin_service import AdminService
from app.services.appointments.timezone_utils import to_luanda
from app.services.exceptions import (
    ConflictDomainError,
    DomainError,
    NotFoundDomainError,
    PermissionDomainError,
    ValidationDomainError,
)
from app.services.vaccination import (
    QRVerificationService,
    VaccinationService,
    VaccineCatalogService,
)

router = APIRouter(tags=["vaccination"])

VERIFICATION_STATUS_META: dict[str, tuple[str, str, str]] = {
    "CONFIRMED": ("Confirmada por Profissional", "success", "check"),
    "CORRECTED": ("Registo Corrigido (Auditado)", "secondary", "info"),
    "DECLARED_UNVERIFIED": ("Declarada pelo Paciente (Não Verificada)", "warning", "warning"),
}

NEXT_DUE_SOURCE_LABELS: dict[str, tuple[str, str]] = {
    "VALIDATED_RULE": ("Regra clinicamente validada", "success"),
    "DEMO_RULE": ("Cálculo demonstrativo (PV-02 pendente)", "warning"),
    "MANUAL_OVERRIDE": ("Ajuste manual do profissional", "secondary"),
    "NONE": ("Sem regra de calendário", "offline"),
}

DEMO_VACCINE_DISCLAIMER = (
    "Modo Protótipo Académico (PV-02 pendente): o catálogo e as regras de calendário "
    "assinaladas como DEMO_ACADEMICO são estritamente sintéticas e não representam protocolos "
    "oficiais do PAV/MINSA nem substituem o boletim oficial de vacinação."
)

ABSENCE_NOT_PROOF_NOTICE = (
    "A ausência de registos nesta carteira digital não constitui prova de que o paciente "
    "não foi vacinado."
)


def _parse_required_date(raw: str, field_label: str = "data") -> date:
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as exc:
        raise ValidationDomainError(f"Indique uma {field_label} válida.") from exc


def _parse_optional_date(raw: str | None) -> date | None:
    if not raw or not raw.strip():
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as exc:
        raise ValidationDomainError("Indique uma data prevista válida.") from exc


def _raise_http_for_domain_error(exc: DomainError) -> None:
    if isinstance(exc, NotFoundDomainError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, PermissionDomainError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if isinstance(exc, ConflictDomainError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def _annotate_qr_tokens(tokens: list[Any]) -> list[dict[str, Any]]:
    now = utc_now()
    rows: list[dict[str, Any]] = []
    for tok in tokens:
        expires_utc = ensure_utc(tok.expires_at)
        if tok.revoked_at is not None:
            state_label, state_variant = "Revogado", "danger"
            is_active = False
        elif now >= expires_utc:
            state_label, state_variant = "Expirado", "offline"
            is_active = False
        else:
            state_label, state_variant = "Activo", "success"
            is_active = True
        rows.append(
            {
                "token": tok,
                "state_label": state_label,
                "state_variant": state_variant,
                "is_active": is_active,
            }
        )
    return rows


# =============================================================================
# CATÁLOGO DE VACINAS — CONSULTA (CT-VAC-01 / Fase 1)
# =============================================================================


@router.get("/vaccination/catalog", response_class=HTMLResponse)
def vaccination_catalog_public_view(
    request: Request,
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_authenticated_web),
):
    vaccines = VaccineCatalogService.list_catalog(
        db,
        search=search,
        only_active=True,
    )
    ctx = {
        "vaccines": vaccines,
        "search": search or "",
        "demo_disclaimer": DEMO_VACCINE_DISCLAIMER,
    }
    if is_htmx_request(request):
        return render_template(
            request,
            "vaccination/partials/catalog_table.html",
            ctx,
            session=session,
        )
    return render_template(
        request,
        "vaccination/catalog.html",
        ctx,
        session=session,
    )


# =============================================================================
# CARTEIRA VACINAL DIGITAL DO PACIENTE (UI-PAT-09 / Fase 3 & Fase 4)
# =============================================================================


def _render_patient_wallet(
    request: Request,
    db: Session,
    session: UserSession,
    *,
    error_message: str | None = None,
    success_message: str | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    wallet = VaccinationService.get_patient_wallet(
        db,
        actor=session.user,
        ip_address=get_client_ip(request),
    )
    active_vaccines = VaccineCatalogService.list_catalog(db, only_active=True)
    qr_tokens = QRVerificationService.list_patient_tokens(db, actor=session.user)
    today_str = to_luanda(utc_now()).date().isoformat()
    return render_template(
        request,
        "vaccination/patient_wallet.html",
        {
            "wallet": wallet,
            "active_vaccines": active_vaccines,
            "qr_token_rows": _annotate_qr_tokens(qr_tokens),
            "verification_meta": VERIFICATION_STATUS_META,
            "next_due_labels": NEXT_DUE_SOURCE_LABELS,
            "demo_disclaimer": DEMO_VACCINE_DISCLAIMER,
            "absence_notice": ABSENCE_NOT_PROOF_NOTICE,
            "qr_default_ttl_hours": settings.qr_default_ttl_hours,
            "today_iso": today_str,
            "client_operation_id": secrets.token_hex(16),
            "error_message": error_message,
            "success_message": success_message,
        },
        session=session,
        status_code=status_code,
    )


@router.get("/vaccination/wallet", response_class=HTMLResponse)
def patient_wallet_page(
    request: Request,
    declared: str | None = Query(default=None),
    revoked: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
):
    success_message = None
    if declared == "1":
        success_message = (
            "Declaração pessoal registada (estado: Não Verificada). "
            "Apenas um profissional de saúde verificado pode emitir um registo oficial confirmado."
        )
    elif revoked == "1":
        success_message = "Código QR revogado imediatamente com sucesso."

    return _render_patient_wallet(
        request,
        db,
        session,
        success_message=success_message,
    )


@router.post("/vaccination/declare")
def patient_declare_vaccination_submit(
    request: Request,
    vaccine_id: str = Form(...),
    dose_number: int = Form(...),
    dose_label: str = Form(default=""),
    administered_date: str = Form(...),
    notes: str = Form(default=""),
    client_operation_id: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    vac_id = parse_optional_int(vaccine_id)
    try:
        if not vac_id:
            raise ValidationDomainError("Seleccione uma vacina do catálogo.")
        parsed_date = _parse_required_date(administered_date, "data de administração")
        payload = PatientDeclaredVaccinationInput(
            vaccine_id=vac_id,
            dose_number=dose_number,
            dose_label=dose_label or None,
            administered_date=parsed_date,
            notes=notes or None,
            client_operation_id=client_operation_id or None,
        )
        VaccinationService.record_patient_declaration(
            db,
            actor=session.user,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except (ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        code = status.HTTP_409_CONFLICT if isinstance(exc, ConflictDomainError) else status.HTTP_400_BAD_REQUEST
        return _render_patient_wallet(
            request,
            db,
            session,
            error_message=msg,
            status_code=code,
        )

    return RedirectResponse(
        url="/vaccination/wallet?declared=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/vaccination/qr/generate", response_class=HTMLResponse)
def patient_generate_qr_token(
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    verify_base_url = str(request.url_for("professional_qr_verify_get"))
    try:
        generated = QRVerificationService.generate_wallet_token(
            db,
            actor=session.user,
            verify_base_url=verify_base_url,
            ttl_hours=settings.qr_default_ttl_hours,
            revoke_previous=True,
            ip_address=get_client_ip(request),
        )
    except DomainError as exc:
        return _render_patient_wallet(
            request,
            db,
            session,
            error_message=str(exc),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return render_template(
        request,
        "vaccination/qr_share.html",
        {
            "generated": generated,
            "qr_default_ttl_hours": settings.qr_default_ttl_hours,
            "demo_disclaimer": DEMO_VACCINE_DISCLAIMER,
        },
        session=session,
    )


@router.post("/vaccination/qr/{token_id}/revoke")
def patient_revoke_qr_token(
    token_id: int,
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        QRVerificationService.revoke_token(
            db,
            actor=session.user,
            token_id=token_id,
            ip_address=get_client_ip(request),
        )
    except DomainError as exc:
        _raise_http_for_domain_error(exc)

    return RedirectResponse(
        url="/vaccination/wallet?revoked=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


# =============================================================================
# GESTÃO DE VACINAÇÃO PELO PROFISSIONAL (Fase 6)
# =============================================================================


@router.get("/professional/vaccinations", response_class=HTMLResponse)
def professional_vaccinations_index(
    request: Request,
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
):
    patients = VaccinationService.list_authorized_patients(
        db,
        actor=session.user,
        search=search,
        ip_address=get_client_ip(request),
    )
    ctx = {
        "patients": patients,
        "search": search or "",
        "demo_disclaimer": DEMO_VACCINE_DISCLAIMER,
    }
    if is_htmx_request(request):
        return render_template(
            request,
            "vaccination/partials/authorized_patients_table.html",
            ctx,
            session=session,
        )
    return render_template(
        request,
        "vaccination/professional_patients.html",
        ctx,
        session=session,
    )


def _render_professional_patient_wallet(
    request: Request,
    db: Session,
    session: UserSession,
    patient_id: int,
    *,
    error_message: str | None = None,
    success_message: str | None = None,
    informational_warnings: list[str] | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    wallet = VaccinationService.get_patient_wallet(
        db,
        actor=session.user,
        target_patient_id=patient_id,
        ip_address=get_client_ip(request),
    )
    active_vaccines = VaccineCatalogService.list_catalog(db, only_active=True)
    health_units = AdminService.list_health_units(db, only_active=True)
    default_unit = (
        session.user.professional_profile.health_unit_id
        if session.user.professional_profile
        else None
    )
    today_iso = to_luanda(utc_now()).date().isoformat()
    return render_template(
        request,
        "vaccination/professional_patient_wallet.html",
        {
            "wallet": wallet,
            "active_vaccines": active_vaccines,
            "health_units": health_units,
            "default_health_unit_id": default_unit,
            "verification_meta": VERIFICATION_STATUS_META,
            "next_due_labels": NEXT_DUE_SOURCE_LABELS,
            "demo_disclaimer": DEMO_VACCINE_DISCLAIMER,
            "absence_notice": ABSENCE_NOT_PROOF_NOTICE,
            "today_iso": today_iso,
            "client_operation_id": secrets.token_hex(16),
            "error_message": error_message,
            "success_message": success_message,
            "informational_warnings": informational_warnings or [],
        },
        session=session,
        status_code=status_code,
    )


@router.get("/professional/vaccinations/patients/{patient_id}", response_class=HTMLResponse)
def professional_patient_wallet_page(
    patient_id: int,
    request: Request,
    recorded: str | None = Query(default=None),
    corrected: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
):
    success_message = None
    if recorded == "1":
        success_message = "Dose de vacinação confirmada e registada com sucesso."
    elif corrected == "1":
        success_message = "Correcção auditada gravada com preservação dos valores anteriores."

    try:
        return _render_professional_patient_wallet(
            request,
            db,
            session,
            patient_id,
            success_message=success_message,
        )
    except DomainError as exc:
        _raise_http_for_domain_error(exc)


@router.post("/professional/vaccinations/patients/{patient_id}/records", response_class=HTMLResponse)
def professional_record_dose_submit(
    patient_id: int,
    request: Request,
    vaccine_id: str = Form(...),
    dose_number: int = Form(...),
    dose_label: str = Form(default=""),
    administered_date: str = Form(...),
    batch_number: str = Form(default=""),
    health_unit_id: str = Form(default=""),
    manual_next_due_date: str = Form(default=""),
    next_due_date_justification: str = Form(default=""),
    notes: str = Form(default=""),
    client_operation_id: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    vac_id = parse_optional_int(vaccine_id)
    unit_id = parse_optional_int(health_unit_id)
    try:
        if not vac_id:
            raise ValidationDomainError("Seleccione uma vacina activa do catálogo.")
        parsed_admin_date = _parse_required_date(administered_date, "data de administração")
        parsed_manual_next = _parse_optional_date(manual_next_due_date)
        payload = VaccinationRecordCreateInput(
            patient_id=patient_id,
            vaccine_id=vac_id,
            dose_number=dose_number,
            dose_label=dose_label or None,
            administered_date=parsed_admin_date,
            batch_number=batch_number or None,
            health_unit_id=unit_id,
            manual_next_due_date=parsed_manual_next,
            next_due_date_justification=next_due_date_justification or None,
            notes=notes or None,
            client_operation_id=client_operation_id or None,
        )
        _record, warnings = VaccinationService.record_professional_dose(
            db,
            actor=session.user,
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
        return _render_professional_patient_wallet(
            request,
            db,
            session,
            patient_id,
            error_message=msg,
            status_code=code,
        )

    if warnings:
        return _render_professional_patient_wallet(
            request,
            db,
            session,
            patient_id,
            success_message="Dose de vacinação confirmada e registada com sucesso.",
            informational_warnings=warnings,
        )

    return RedirectResponse(
        url=f"/professional/vaccinations/patients/{patient_id}?recorded=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


def _decode_corrections_for_view(record: Any) -> list[dict[str, Any]]:
    rows = []
    for corr in record.corrections:
        try:
            prev_obj = json.loads(corr.previous_values_json)
        except ValueError:
            prev_obj = {}
        try:
            new_obj = json.loads(corr.new_values_json)
        except ValueError:
            new_obj = {}
        rows.append({"correction": corr, "previous": prev_obj, "new": new_obj})
    return rows


@router.get("/professional/vaccinations/records/{record_id}/correct", response_class=HTMLResponse)
def professional_correct_record_page(
    record_id: int,
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
):
    record = VaccinationRepository.get_record_by_id(db, record_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registo vacinal não encontrado.")
    if not VaccinationRepository.has_care_relationship(
        db,
        professional=session.user.professional_profile,
        patient=record.patient,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sem autorização para corrigir registos deste paciente.",
        )

    return render_template(
        request,
        "vaccination/professional_record_correct.html",
        {
            "record": record,
            "correction_rows": _decode_corrections_for_view(record),
            "verification_meta": VERIFICATION_STATUS_META,
            "error_message": None,
        },
        session=session,
    )


@router.post("/professional/vaccinations/records/{record_id}/correct")
def professional_correct_record_submit(
    record_id: int,
    request: Request,
    dose_number: int = Form(...),
    dose_label: str = Form(default=""),
    administered_date: str = Form(...),
    batch_number: str = Form(default=""),
    manual_next_due_date: str = Form(default=""),
    next_due_date_justification: str = Form(default=""),
    notes: str = Form(default=""),
    reason: str = Form(...),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        parsed_admin_date = _parse_required_date(administered_date, "data de administração")
        parsed_manual_next = _parse_optional_date(manual_next_due_date)
        payload = VaccinationRecordCorrectionInput(
            dose_number=dose_number,
            dose_label=dose_label or None,
            administered_date=parsed_admin_date,
            batch_number=batch_number or None,
            manual_next_due_date=parsed_manual_next,
            next_due_date_justification=next_due_date_justification or None,
            notes=notes or None,
            reason=reason,
        )
        updated = VaccinationService.correct_record(
            db,
            actor=session.user,
            record_id=record_id,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        record = VaccinationRepository.get_record_by_id(db, record_id)
        return render_template(
            request,
            "vaccination/professional_record_correct.html",
            {
                "record": record,
                "correction_rows": _decode_corrections_for_view(record) if record else [],
                "verification_meta": VERIFICATION_STATUS_META,
                "error_message": msg,
            },
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url=f"/professional/vaccinations/patients/{updated.patient_id}?corrected=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


# =============================================================================
# VERIFICAÇÃO QR PELO PROFISSIONAL (UI-PRO-07 / ADR-008 / Fase 5)
# =============================================================================


@router.get("/professional/qr", response_class=HTMLResponse)
def professional_qr_scanner_page(
    request: Request,
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
):
    return render_template(
        request,
        "vaccination/qr_verify.html",
        {
            "verified_wallet": None,
            "error_message": None,
            "verification_meta": VERIFICATION_STATUS_META,
            "next_due_labels": NEXT_DUE_SOURCE_LABELS,
            "demo_disclaimer": DEMO_VACCINE_DISCLAIMER,
            "absence_notice": ABSENCE_NOT_PROOF_NOTICE,
        },
        session=session,
    )


@router.get("/professional/qr/verify", name="professional_qr_verify_get", response_class=HTMLResponse)
def professional_qr_verify_get(
    request: Request,
    token: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
):
    if not token or not token.strip():
        return render_template(
            request,
            "vaccination/qr_verify.html",
            {
                "verified_wallet": None,
                "error_message": None,
                "verification_meta": VERIFICATION_STATUS_META,
                "next_due_labels": NEXT_DUE_SOURCE_LABELS,
                "demo_disclaimer": DEMO_VACCINE_DISCLAIMER,
                "absence_notice": ABSENCE_NOT_PROOF_NOTICE,
            },
            session=session,
        )

    try:
        verified_wallet = QRVerificationService.verify_token(
            db,
            actor=session.user,
            raw_input=token,
            ip_address=get_client_ip(request),
        )
        return render_template(
            request,
            "vaccination/qr_verify.html",
            {
                "verified_wallet": verified_wallet,
                "error_message": None,
                "verification_meta": VERIFICATION_STATUS_META,
                "next_due_labels": NEXT_DUE_SOURCE_LABELS,
                "demo_disclaimer": DEMO_VACCINE_DISCLAIMER,
                "absence_notice": ABSENCE_NOT_PROOF_NOTICE,
            },
            session=session,
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainError as exc:
        # Mensagem genérica sem ecoar o token recebido (Fase 4.5 / CT-QR-06)
        return render_template(
            request,
            "vaccination/qr_verify.html",
            {
                "verified_wallet": None,
                "error_message": str(exc),
                "verification_meta": VERIFICATION_STATUS_META,
                "next_due_labels": NEXT_DUE_SOURCE_LABELS,
                "demo_disclaimer": DEMO_VACCINE_DISCLAIMER,
                "absence_notice": ABSENCE_NOT_PROOF_NOTICE,
            },
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )


@router.post("/professional/qr/verify", response_class=HTMLResponse)
def professional_qr_verify_post(
    request: Request,
    token_input: str = Form(...),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        verified_wallet = QRVerificationService.verify_token(
            db,
            actor=session.user,
            raw_input=token_input,
            ip_address=get_client_ip(request),
        )
        return render_template(
            request,
            "vaccination/qr_verify.html",
            {
                "verified_wallet": verified_wallet,
                "error_message": None,
                "verification_meta": VERIFICATION_STATUS_META,
                "next_due_labels": NEXT_DUE_SOURCE_LABELS,
                "demo_disclaimer": DEMO_VACCINE_DISCLAIMER,
                "absence_notice": ABSENCE_NOT_PROOF_NOTICE,
            },
            session=session,
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainError as exc:
        return render_template(
            request,
            "vaccination/qr_verify.html",
            {
                "verified_wallet": None,
                "error_message": str(exc),
                "verification_meta": VERIFICATION_STATUS_META,
                "next_due_labels": NEXT_DUE_SOURCE_LABELS,
                "demo_disclaimer": DEMO_VACCINE_DISCLAIMER,
                "absence_notice": ABSENCE_NOT_PROOF_NOTICE,
            },
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )


# =============================================================================
# GESTÃO ADMINISTRATIVA DO CATÁLOGO (Fase 7)
# =============================================================================


@router.get("/admin/vaccines", response_class=HTMLResponse)
def admin_vaccines_list(
    request: Request,
    search: str | None = Query(default=None),
    created: str | None = Query(default=None),
    versioned: str | None = Query(default=None),
    updated: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("ADMIN")),
):
    vaccines = VaccineCatalogService.list_catalog(
        db,
        search=search,
        only_active=False,
    )
    success_message = None
    if created == "1":
        success_message = "Entrada demonstrativa criada no catálogo vacinal (v1 — DEMO_ACADEMICO)."
    elif versioned == "1":
        success_message = "Nova versão criada no catálogo preservando o histórico da versão anterior."
    elif updated == "1":
        success_message = "Estado de activação da entrada actualizado com sucesso."

    return render_template(
        request,
        "admin/vaccines.html",
        {
            "vaccines": vaccines,
            "search": search or "",
            "demo_disclaimer": DEMO_VACCINE_DISCLAIMER,
            "success_message": success_message,
            "error_message": None,
        },
        session=session,
    )


@router.post("/admin/vaccines")
def admin_create_vaccine(
    request: Request,
    code: str = Form(...),
    name: str = Form(...),
    short_description: str = Form(default=""),
    expected_doses_count: str = Form(default=""),
    interval_days_between_doses: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("ADMIN")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        payload = VaccineCatalogCreateInput(
            code=code,
            name=name,
            short_description=short_description or None,
            expected_doses_count=parse_optional_int(expected_doses_count),
            interval_days_between_doses=parse_optional_int(interval_days_between_doses),
        )
        VaccineCatalogService.create_vaccine(
            db,
            actor=session.user,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except (ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        status_code = status.HTTP_409_CONFLICT if isinstance(exc, ConflictDomainError) else status.HTTP_400_BAD_REQUEST
        vaccines = VaccineCatalogService.list_catalog(db, only_active=False)
        return render_template(
            request,
            "admin/vaccines.html",
            {
                "vaccines": vaccines,
                "search": "",
                "demo_disclaimer": DEMO_VACCINE_DISCLAIMER,
                "success_message": None,
                "error_message": msg,
            },
            session=session,
            status_code=status_code,
        )

    return RedirectResponse(
        url="/admin/vaccines?created=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/admin/vaccines/{vaccine_id}/version", response_class=HTMLResponse)
def admin_vaccine_new_version_page(
    vaccine_id: int,
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("ADMIN")),
):
    try:
        vaccine, versions = VaccineCatalogService.get_vaccine_with_history(db, vaccine_id)
    except DomainError as exc:
        _raise_http_for_domain_error(exc)

    return render_template(
        request,
        "admin/vaccine_version.html",
        {
            "vaccine": vaccine,
            "versions": versions,
            "demo_disclaimer": DEMO_VACCINE_DISCLAIMER,
            "error_message": None,
        },
        session=session,
    )


@router.post("/admin/vaccines/{vaccine_id}/version")
def admin_vaccine_create_version_submit(
    vaccine_id: int,
    request: Request,
    name: str = Form(...),
    short_description: str = Form(default=""),
    expected_doses_count: str = Form(default=""),
    interval_days_between_doses: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("ADMIN")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        payload = VaccineCatalogVersionInput(
            name=name,
            short_description=short_description or None,
            expected_doses_count=parse_optional_int(expected_doses_count),
            interval_days_between_doses=parse_optional_int(interval_days_between_doses),
        )
        VaccineCatalogService.create_new_version(
            db,
            actor=session.user,
            vaccine_id=vaccine_id,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        vaccine, versions = VaccineCatalogService.get_vaccine_with_history(db, vaccine_id)
        return render_template(
            request,
            "admin/vaccine_version.html",
            {
                "vaccine": vaccine,
                "versions": versions,
                "demo_disclaimer": DEMO_VACCINE_DISCLAIMER,
                "error_message": msg,
            },
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url="/admin/vaccines?versioned=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/vaccines/{vaccine_id}/status")
def admin_vaccine_toggle_status(
    vaccine_id: int,
    request: Request,
    is_active: str = Form(...),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("ADMIN")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        VaccineCatalogService.set_active_status(
            db,
            actor=session.user,
            vaccine_id=vaccine_id,
            is_active=parse_checkbox(is_active),
            ip_address=get_client_ip(request),
        )
    except DomainError as exc:
        _raise_http_for_domain_error(exc)

    return RedirectResponse(
        url="/admin/vaccines?updated=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )
