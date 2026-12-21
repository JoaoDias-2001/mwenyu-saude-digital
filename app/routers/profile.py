from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import (
    get_client_ip,
    require_authenticated_web,
    require_csrf_web,
    require_roles,
)
from app.models.consent import CONSENT_TYPES
from app.models.session import UserSession
from app.routers.templates import (
    extract_validation_error,
    is_htmx_request,
    parse_checkbox,
    parse_optional_int,
    render_template,
)
from app.schemas.auth import ChangePasswordInput
from app.schemas.consent import ConsentUpdateInput
from app.schemas.user import ProfileUpdateInput
from app.services.admin_service import AdminService
from app.services.auth_service import AuthService
from app.services.consent_service import ConsentService
from app.services.exceptions import (
    AuthenticationError,
    ConflictDomainError,
    ValidationDomainError,
)
from app.services.user_service import UserService

router = APIRouter(tags=["Perfil e Dashboards"])

CONSENT_LABELS = {
    "DATA_PROCESSING": "Tratamento de dados pessoais e de saúde (essencial)",
    "TELEMEDICINE": "Comunicação e acompanhamento por telemedicina",
    "EPIDEMIO_ANONYMIZED": "Contributo desidentificado para vigilância epidemiológica",
    "OFFLINE_LOCAL_CACHE": "Armazenamento local temporário em modo offline (IndexedDB)",
}


@router.get("/profile", response_class=HTMLResponse)
def profile_page(
    request: Request,
    updated: str | None = None,
    password_updated: str | None = None,
    pending_verification: str | None = None,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_authenticated_web),
) -> HTMLResponse:
    units = AdminService.list_health_units(db, only_active=True)
    notice = None
    if updated:
        notice = "Dados pessoais actualizados com sucesso."
    elif password_updated:
        notice = "Palavra-passe alterada com sucesso. Outras sessões activas foram encerradas."
    return render_template(
        request,
        "profile/index.html",
        {
            "health_units": units,
            "notice": notice,
            "pending_verification": bool(pending_verification),
        },
        session=session,
    )


@router.post("/profile", response_class=HTMLResponse)
def profile_update_submit(
    request: Request,
    full_name: str = Form(...),
    email: str | None = Form(default=None),
    province: str | None = Form(default=None),
    municipality: str | None = Form(default=None),
    commune: str | None = Form(default=None),
    default_health_unit_id: str | None = Form(default=None),
    emergency_contact_name: str | None = Form(default=None),
    emergency_contact_phone: str | None = Form(default=None),
    specialty: str | None = Form(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_csrf_web),
):
    units = AdminService.list_health_units(db, only_active=True)
    try:
        payload = ProfileUpdateInput(
            full_name=full_name,
            email=email,
            province=province,
            municipality=municipality,
            commune=commune,
            default_health_unit_id=parse_optional_int(default_health_unit_id),
            emergency_contact_name=emergency_contact_name,
            emergency_contact_phone=emergency_contact_phone,
            specialty=specialty,
        )
        UserService.update_own_profile(
            db,
            user=session.user,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except ValidationError as exc:
        return render_template(
            request,
            "profile/index.html",
            {"health_units": units, "error": extract_validation_error(exc)},
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    except (ConflictDomainError, ValidationDomainError) as exc:
        return render_template(
            request,
            "profile/index.html",
            {"health_units": units, "error": str(exc)},
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(url="/profile?updated=1", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/profile/password", response_class=HTMLResponse)
def password_change_submit(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_csrf_web),
):
    units = AdminService.list_health_units(db, only_active=True)
    try:
        payload = ChangePasswordInput(
            current_password=current_password,
            new_password=new_password,
        )
        AuthService.change_password(
            db,
            user=session.user,
            current_session=session,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except ValidationError as exc:
        return render_template(
            request,
            "profile/index.html",
            {"health_units": units, "password_error": extract_validation_error(exc)},
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    except AuthenticationError as exc:
        return render_template(
            request,
            "profile/index.html",
            {"health_units": units, "password_error": str(exc)},
            session=session,
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    except ValidationDomainError as exc:
        return render_template(
            request,
            "profile/index.html",
            {"health_units": units, "password_error": str(exc)},
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url="/profile?password_updated=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/profile/consents", response_class=HTMLResponse)
def consents_page(
    request: Request,
    saved: str | None = None,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_authenticated_web),
) -> HTMLResponse:
    history = ConsentService.list_history(db, session.user_id)
    states = ConsentService.get_current_states(db, session.user_id)
    notice = "Decisão de consentimento registada com sucesso." if saved else None
    return render_template(
        request,
        "profile/consents.html",
        {
            "consent_types": CONSENT_TYPES,
            "consent_labels": CONSENT_LABELS,
            "current_states": states,
            "history": history,
            "notice": notice,
        },
        session=session,
    )


@router.post("/profile/consents", response_class=HTMLResponse)
def consents_submit(
    request: Request,
    consent_type: str = Form(...),
    granted: str = Form(...),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_csrf_web),
):
    htmx = is_htmx_request(request)
    try:
        payload = ConsentUpdateInput(
            consent_type=consent_type,
            granted=parse_checkbox(granted),
        )
        ConsentService.record_decision(
            db,
            user=session.user,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except (ValidationError, ValidationDomainError) as exc:
        error_msg = (
            extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        )
        history = ConsentService.list_history(db, session.user_id)
        states = ConsentService.get_current_states(db, session.user_id)
        template_name = (
            "profile/partials/consents_content.html" if htmx else "profile/consents.html"
        )
        return render_template(
            request,
            template_name,
            {
                "consent_types": CONSENT_TYPES,
                "consent_labels": CONSENT_LABELS,
                "current_states": states,
                "history": history,
                "error": error_msg,
            },
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if htmx:
        history = ConsentService.list_history(db, session.user_id)
        states = ConsentService.get_current_states(db, session.user_id)
        return render_template(
            request,
            "profile/partials/consents_content.html",
            {
                "consent_types": CONSENT_TYPES,
                "consent_labels": CONSENT_LABELS,
                "current_states": states,
                "history": history,
                "notice": "Decisão de consentimento registada com sucesso.",
            },
            session=session,
        )

    return RedirectResponse(url="/profile/consents?saved=1", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/patient/dashboard", response_class=HTMLResponse)
def patient_dashboard(
    request: Request,
    session: UserSession = Depends(require_roles("PATIENT")),
) -> HTMLResponse:
    return render_template(request, "dashboards/patient.html", session=session)


@router.get("/professional/dashboard", response_class=HTMLResponse)
def professional_dashboard(
    request: Request,
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
) -> HTMLResponse:
    return render_template(request, "dashboards/professional.html", session=session)
