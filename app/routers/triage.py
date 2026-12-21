from __future__ import annotations

import uuid
from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_client_ip, require_csrf_web, require_roles
from app.models.session import UserSession
from app.models.triage import TRIAGE_PRIORITIES
from app.routers.templates import (
    extract_validation_error,
    is_htmx_request,
    parse_optional_int,
    render_template,
)
from app.schemas.triage import (
    TriageProfessionalReviewInput,
    TriageStep1Input,
    TriageStep2Input,
    TriageStep3Input,
    TriageSubmissionInput,
)
from app.services.admin_service import AdminService
from app.services.exceptions import (
    ConflictDomainError,
    NotFoundDomainError,
    PermissionDomainError,
    ValidationDomainError,
)
from app.services.triage.catalog import (
    CHIEF_COMPLAINT_LABELS,
    DEMO_CHIEF_COMPLAINTS,
    DEMO_COMPLEMENTARY_SYMPTOMS,
    DEMO_RED_FLAG_QUESTIONS,
    DURATION_LABELS,
    DURATION_OPTIONS,
    INTENSITY_LABELS,
    INTENSITY_OPTIONS,
    RED_FLAG_LABELS,
    SYMPTOM_LABELS,
)
from app.services.triage.engine import NON_DIAGNOSTIC_DISCLAIMER_PT
from app.services.triage.service import TriageService

router = APIRouter(tags=["Triagem de Sintomas"])

PRIORITY_BADGE_MAP = {
    "URGENTE": ("danger", "danger"),
    "ALTA": ("high", "warning"),
    "MEDIA": ("warning", "clock"),
    "BAIXA": ("success", "check"),
}


def _wizard_context(
    db: Session,
    *,
    step: int,
    wizard_data: dict,
    error: str | None = None,
) -> dict:
    units = AdminService.list_health_units(db, only_active=True)
    has_rules = TriageService.has_eligible_rules(db)
    return {
        "step": step,
        "total_steps": 4,
        "wizard_data": wizard_data,
        "chief_complaints": DEMO_CHIEF_COMPLAINTS,
        "red_flag_questions": DEMO_RED_FLAG_QUESTIONS,
        "complementary_symptoms": DEMO_COMPLEMENTARY_SYMPTOMS,
        "duration_options": DURATION_OPTIONS,
        "intensity_options": INTENSITY_OPTIONS,
        "health_units": units,
        "chief_complaint_labels": CHIEF_COMPLAINT_LABELS,
        "red_flag_labels": RED_FLAG_LABELS,
        "symptom_labels": SYMPTOM_LABELS,
        "duration_labels": DURATION_LABELS,
        "intensity_labels": INTENSITY_LABELS,
        "has_eligible_rules": has_rules,
        "disclaimer_text": NON_DIAGNOSTIC_DISCLAIMER_PT,
        "error": error,
    }


def _extract_red_flags_from_form(form_data) -> dict[str, str]:
    extracted: dict[str, str] = {}
    for q in DEMO_RED_FLAG_QUESTIONS:
        code = q["code"]
        val = form_data.get(f"rf_{code}")
        if isinstance(val, str) and val.strip():
            extracted[code] = val.strip().lower()
    return extracted


@router.get("/triage/new", response_class=HTMLResponse)
def triage_new_page(
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
) -> HTMLResponse:
    TriageService.ensure_demo_rules(db)
    default_unit_id = (
        str(session.user.patient_profile.default_health_unit_id)
        if session.user.patient_profile and session.user.patient_profile.default_health_unit_id
        else ""
    )
    wizard_data = {
        "client_operation_id": str(uuid.uuid4()),
        "chief_complaint": "",
        "health_unit_id": default_unit_id,
        "red_flags": {},
        "selected_symptoms": [],
        "duration_category": "",
        "intensity_level": "",
    }
    return render_template(
        request,
        "triage/wizard.html",
        _wizard_context(db, step=1, wizard_data=wizard_data),
        session=session,
    )


@router.post("/triage/new", response_class=HTMLResponse)
async def triage_wizard_step(
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    TriageService.ensure_demo_rules(db)
    form = await request.form()

    current_step = parse_optional_int(str(form.get("current_step", "1"))) or 1
    nav_action = str(form.get("nav_action", "next")).strip().lower()
    client_operation_id = str(form.get("client_operation_id", "")).strip() or str(uuid.uuid4())
    chief_complaint = str(form.get("chief_complaint", "")).strip()
    health_unit_id_raw = str(form.get("health_unit_id", "")).strip()
    red_flags = _extract_red_flags_from_form(form)
    selected_symptoms = [
        str(v).strip()
        for v in form.getlist("selected_symptoms")
        if isinstance(v, str) and v.strip()
    ]
    duration_category = str(form.get("duration_category", "")).strip()
    intensity_level = str(form.get("intensity_level", "")).strip()

    wizard_data = {
        "client_operation_id": client_operation_id,
        "chief_complaint": chief_complaint,
        "health_unit_id": health_unit_id_raw,
        "red_flags": red_flags,
        "selected_symptoms": selected_symptoms,
        "duration_category": duration_category,
        "intensity_level": intensity_level,
    }

    if nav_action == "back":
        previous_step = max(1, min(current_step - 1, 3))
        return render_template(
            request,
            "triage/wizard.html",
            _wizard_context(db, step=previous_step, wizard_data=wizard_data),
            session=session,
        )

    if current_step == 1:
        try:
            TriageStep1Input(
                chief_complaint=chief_complaint,
                health_unit_id=parse_optional_int(health_unit_id_raw),
            )
        except ValidationError as exc:
            return render_template(
                request,
                "triage/wizard.html",
                _wizard_context(
                    db,
                    step=1,
                    wizard_data=wizard_data,
                    error=extract_validation_error(exc),
                ),
                session=session,
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        return render_template(
            request,
            "triage/wizard.html",
            _wizard_context(db, step=2, wizard_data=wizard_data),
            session=session,
        )

    if current_step == 2:
        try:
            step2 = TriageStep2Input(red_flag_answers=red_flags)
        except ValidationError as exc:
            return render_template(
                request,
                "triage/wizard.html",
                _wizard_context(
                    db,
                    step=2,
                    wizard_data=wizard_data,
                    error=extract_validation_error(exc),
                ),
                session=session,
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        red_flag_eval = TriageService.check_red_flags_step(
            db,
            chief_complaint=chief_complaint,
            red_flag_answers=step2.red_flag_answers,
        )
        if red_flag_eval.classified and red_flag_eval.has_red_flags:
            try:
                submission = TriageSubmissionInput(
                    client_operation_id=client_operation_id,
                    chief_complaint=chief_complaint,
                    health_unit_id=parse_optional_int(health_unit_id_raw),
                    red_flag_answers=step2.red_flag_answers,
                )
                created_session, _ = TriageService.submit_triage(
                    db,
                    actor=session.user,
                    data=submission,
                    ip_address=get_client_ip(request),
                )
            except (ValidationError, ValidationDomainError, ConflictDomainError) as exc:
                msg = (
                    extract_validation_error(exc)
                    if isinstance(exc, ValidationError)
                    else str(exc)
                )
                return render_template(
                    request,
                    "triage/wizard.html",
                    _wizard_context(db, step=2, wizard_data=wizard_data, error=msg),
                    session=session,
                    status_code=status.HTTP_400_BAD_REQUEST,
                )

            return RedirectResponse(
                url=f"/triage/{created_session.id}/result",
                status_code=status.HTTP_303_SEE_OTHER,
            )

        return render_template(
            request,
            "triage/wizard.html",
            _wizard_context(db, step=3, wizard_data=wizard_data),
            session=session,
        )

    if current_step == 3:
        try:
            TriageStep3Input(
                selected_symptoms=selected_symptoms,
                duration_category=duration_category,
                intensity_level=intensity_level,
            )
        except ValidationError as exc:
            return render_template(
                request,
                "triage/wizard.html",
                _wizard_context(
                    db,
                    step=3,
                    wizard_data=wizard_data,
                    error=extract_validation_error(exc),
                ),
                session=session,
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        return render_template(
            request,
            "triage/wizard.html",
            _wizard_context(db, step=4, wizard_data=wizard_data),
            session=session,
        )

    try:
        submission = TriageSubmissionInput(
            client_operation_id=client_operation_id,
            chief_complaint=chief_complaint,
            health_unit_id=parse_optional_int(health_unit_id_raw),
            red_flag_answers=red_flags,
            selected_symptoms=selected_symptoms,
            duration_category=duration_category or None,
            intensity_level=intensity_level or None,
        )
        created_session, _ = TriageService.submit_triage(
            db,
            actor=session.user,
            data=submission,
            ip_address=get_client_ip(request),
        )
    except (ValidationError, ValidationDomainError, ConflictDomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        return render_template(
            request,
            "triage/wizard.html",
            _wizard_context(db, step=4, wizard_data=wizard_data, error=msg),
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url=f"/triage/{created_session.id}/result",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/triage/{session_id}/result", response_class=HTMLResponse)
def triage_result_page(
    session_id: int,
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
) -> HTMLResponse:
    try:
        triage_session = TriageService.get_session_for_patient(
            db,
            actor=session.user,
            session_id=session_id,
            ip_address=get_client_ip(request),
        )
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    return render_template(
        request,
        "triage/result.html",
        {
            "triage_session": triage_session,
            "result": triage_session.result,
            "disclaimer_text": NON_DIAGNOSTIC_DISCLAIMER_PT,
            "priority_badge_map": PRIORITY_BADGE_MAP,
            "chief_complaint_labels": CHIEF_COMPLAINT_LABELS,
            "red_flag_labels": RED_FLAG_LABELS,
            "symptom_labels": SYMPTOM_LABELS,
            "duration_labels": DURATION_LABELS,
            "intensity_labels": INTENSITY_LABELS,
        },
        session=session,
    )


@router.get("/triage/history", response_class=HTMLResponse)
def triage_history_page(
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PATIENT")),
) -> HTMLResponse:
    sessions = TriageService.list_history_for_patient(db, actor=session.user)
    return render_template(
        request,
        "triage/history.html",
        {
            "sessions": sessions,
            "priority_badge_map": PRIORITY_BADGE_MAP,
            "chief_complaint_labels": CHIEF_COMPLAINT_LABELS,
        },
        session=session,
    )


@router.get("/professional/triages", response_class=HTMLResponse)
def professional_triages_queue(
    request: Request,
    status_filter: str | None = None,
    priority: str | None = None,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
) -> HTMLResponse:
    only_pending = status_filter == "pending"
    cleaned_priority = (
        priority.strip().upper()
        if priority and priority.strip().upper() in TRIAGE_PRIORITIES
        else None
    )
    sessions = TriageService.list_queue_for_professional(
        db,
        actor=session.user,
        only_pending=only_pending,
        priority_filter=cleaned_priority,
    )
    template_name = (
        "triage/partials/professional_queue_table.html"
        if is_htmx_request(request)
        else "triage/professional_queue.html"
    )
    return render_template(
        request,
        template_name,
        {
            "sessions": sessions,
            "priorities": TRIAGE_PRIORITIES,
            "selected_status": status_filter or "",
            "selected_priority": cleaned_priority or "",
            "priority_badge_map": PRIORITY_BADGE_MAP,
            "chief_complaint_labels": CHIEF_COMPLAINT_LABELS,
        },
        session=session,
    )


@router.get("/professional/triages/{session_id}", response_class=HTMLResponse)
def professional_triage_detail(
    session_id: int,
    request: Request,
    reviewed: str | None = None,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
) -> HTMLResponse:
    try:
        triage_session = TriageService.get_session_for_professional(
            db,
            actor=session.user,
            session_id=session_id,
            ip_address=get_client_ip(request),
        )
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    notice = "Avaliação profissional registada com sucesso." if reviewed else None
    return render_template(
        request,
        "triage/professional_detail.html",
        {
            "triage_session": triage_session,
            "result": triage_session.result,
            "priorities": TRIAGE_PRIORITIES,
            "priority_badge_map": PRIORITY_BADGE_MAP,
            "chief_complaint_labels": CHIEF_COMPLAINT_LABELS,
            "red_flag_labels": RED_FLAG_LABELS,
            "symptom_labels": SYMPTOM_LABELS,
            "duration_labels": DURATION_LABELS,
            "intensity_labels": INTENSITY_LABELS,
            "notice": notice,
        },
        session=session,
    )


@router.post("/professional/triages/{session_id}", response_class=HTMLResponse)
def professional_triage_review_submit(
    session_id: int,
    request: Request,
    professional_notes: str = Form(...),
    professional_priority_override: str | None = Form(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        payload = TriageProfessionalReviewInput(
            professional_notes=professional_notes,
            professional_priority_override=professional_priority_override,
        )
        TriageService.review_session_by_professional(
            db,
            actor=session.user,
            session_id=session_id,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (ValidationError, ValidationDomainError) as exc:
        error_msg = (
            extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        )
        triage_session = TriageService.get_session_for_professional(
            db,
            actor=session.user,
            session_id=session_id,
            ip_address=get_client_ip(request),
        )
        return render_template(
            request,
            "triage/professional_detail.html",
            {
                "triage_session": triage_session,
                "result": triage_session.result,
                "priorities": TRIAGE_PRIORITIES,
                "priority_badge_map": PRIORITY_BADGE_MAP,
                "chief_complaint_labels": CHIEF_COMPLAINT_LABELS,
                "red_flag_labels": RED_FLAG_LABELS,
                "symptom_labels": SYMPTOM_LABELS,
                "duration_labels": DURATION_LABELS,
                "intensity_labels": INTENSITY_LABELS,
                "error": error_msg,
            },
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url=f"/professional/triages/{session_id}?reviewed=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )
