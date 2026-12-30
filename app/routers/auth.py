from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.permissions import get_client_ip, get_optional_session, require_csrf_web
from app.core.rate_limit import (
    check_login_ip_rate_limit,
    clear_login_ip_failures,
    record_login_ip_failure,
)
from app.core.security import clear_session_cookie, set_session_cookie
from app.models.session import UserSession
from app.models.user import SEX_OPTIONS, User
from app.routers.templates import (
    extract_validation_error,
    parse_checkbox,
    parse_optional_int,
    render_template,
)
from app.schemas.auth import LoginInput, PatientRegisterInput, ProfessionalRegisterInput
from app.services.admin_service import AdminService
from app.services.audit_service import AuditService
from app.services.auth_service import AuthService
from app.services.exceptions import (
    AccountLockedError,
    AuthenticationError,
    ConflictDomainError,
    ValidationDomainError,
)

router = APIRouter(prefix="/auth", tags=["Autenticação"])


def _dashboard_url_for_user(user: User) -> str:
    if user.role == "ADMIN":
        return "/admin/dashboard"
    if user.role == "PROFESSIONAL":
        if user.professional_profile and user.professional_profile.is_verified:
            return "/professional/dashboard"
        return "/profile?pending_verification=1"
    return "/patient/dashboard"


@router.get("/register", response_class=HTMLResponse)
def register_patient_page(
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession | None = Depends(get_optional_session),
):
    if session is not None:
        return RedirectResponse(url=_dashboard_url_for_user(session.user), status_code=status.HTTP_303_SEE_OTHER)
    units = AdminService.list_health_units(db, only_active=True)
    return render_template(
        request,
        "auth/register_patient.html",
        {"health_units": units, "sex_options": SEX_OPTIONS, "form_data": {}},
    )


@router.post("/register", response_class=HTMLResponse)
def register_patient_submit(
    request: Request,
    full_name: str = Form(...),
    phone: str = Form(...),
    email: str | None = Form(default=None),
    password: str = Form(...),
    date_of_birth: str = Form(...),
    sex: str = Form(...),
    province: str = Form(...),
    municipality: str = Form(...),
    commune: str | None = Form(default=None),
    default_health_unit_id: str | None = Form(default=None),
    emergency_contact_name: str | None = Form(default=None),
    emergency_contact_phone: str | None = Form(default=None),
    consent_data_processing: str | None = Form(default=None),
    db: Session = Depends(get_db),
):
    form_data = {
        "full_name": full_name,
        "phone": phone,
        "email": email or "",
        "date_of_birth": date_of_birth,
        "sex": sex,
        "province": province,
        "municipality": municipality,
        "commune": commune or "",
        "default_health_unit_id": default_health_unit_id or "",
        "emergency_contact_name": emergency_contact_name or "",
        "emergency_contact_phone": emergency_contact_phone or "",
        "consent_data_processing": parse_checkbox(consent_data_processing),
    }
    units = AdminService.list_health_units(db, only_active=True)

    try:
        payload = PatientRegisterInput(
            full_name=full_name,
            phone=phone,
            email=email,
            password=password,
            date_of_birth=date_of_birth,
            sex=sex,
            province=province,
            municipality=municipality,
            commune=commune,
            default_health_unit_id=parse_optional_int(default_health_unit_id),
            emergency_contact_name=emergency_contact_name,
            emergency_contact_phone=emergency_contact_phone,
            consent_data_processing=parse_checkbox(consent_data_processing),
        )
        AuthService.register_patient(db, payload, ip_address=get_client_ip(request))
    except ValidationError as exc:
        return render_template(
            request,
            "auth/register_patient.html",
            {
                "health_units": units,
                "sex_options": SEX_OPTIONS,
                "form_data": form_data,
                "error": extract_validation_error(exc),
            },
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    except (ConflictDomainError, ValidationDomainError) as exc:
        return render_template(
            request,
            "auth/register_patient.html",
            {
                "health_units": units,
                "sex_options": SEX_OPTIONS,
                "form_data": form_data,
                "error": str(exc),
            },
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url="/auth/login?registered=patient",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/register/professional", response_class=HTMLResponse)
def register_professional_page(
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession | None = Depends(get_optional_session),
):
    if session is not None:
        return RedirectResponse(url=_dashboard_url_for_user(session.user), status_code=status.HTTP_303_SEE_OTHER)
    units = AdminService.list_health_units(db, only_active=True)
    return render_template(
        request,
        "auth/register_professional.html",
        {"health_units": units, "form_data": {}},
    )


@router.post("/register/professional", response_class=HTMLResponse)
def register_professional_submit(
    request: Request,
    full_name: str = Form(...),
    phone: str = Form(...),
    email: str | None = Form(default=None),
    password: str = Form(...),
    license_number: str = Form(...),
    specialty: str = Form(...),
    health_unit_id: str = Form(...),
    db: Session = Depends(get_db),
):
    form_data = {
        "full_name": full_name,
        "phone": phone,
        "email": email or "",
        "license_number": license_number,
        "specialty": specialty,
        "health_unit_id": health_unit_id,
    }
    units = AdminService.list_health_units(db, only_active=True)

    parsed_unit_id = parse_optional_int(health_unit_id)
    if parsed_unit_id is None:
        return render_template(
            request,
            "auth/register_professional.html",
            {
                "health_units": units,
                "form_data": form_data,
                "error": "Seleccione uma unidade sanitária válida.",
            },
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    try:
        payload = ProfessionalRegisterInput(
            full_name=full_name,
            phone=phone,
            email=email,
            password=password,
            license_number=license_number,
            specialty=specialty,
            health_unit_id=parsed_unit_id,
        )
        AuthService.register_professional(db, payload, ip_address=get_client_ip(request))
    except ValidationError as exc:
        return render_template(
            request,
            "auth/register_professional.html",
            {
                "health_units": units,
                "form_data": form_data,
                "error": extract_validation_error(exc),
            },
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    except (ConflictDomainError, ValidationDomainError) as exc:
        return render_template(
            request,
            "auth/register_professional.html",
            {
                "health_units": units,
                "form_data": form_data,
                "error": str(exc),
            },
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url="/auth/login?registered=professional",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/login", response_class=HTMLResponse)
def login_page(
    request: Request,
    registered: str | None = None,
    logged_out: str | None = None,
    session: UserSession | None = Depends(get_optional_session),
):
    if session is not None:
        return RedirectResponse(url=_dashboard_url_for_user(session.user), status_code=status.HTTP_303_SEE_OTHER)

    notice = None
    if registered == "patient":
        notice = "Conta de paciente criada com sucesso. Pode iniciar sessão."
    elif registered == "professional":
        notice = (
            "Pedido de conta profissional registado. O acesso às funções clínicas "
            "ficará activo após verificação pela administração."
        )
    elif logged_out:
        notice = "Sessão terminada com segurança."

    return render_template(
        request,
        "auth/login.html",
        {"notice": notice, "identifier": ""},
    )


@router.post("/login", response_class=HTMLResponse)
def login_submit(
    request: Request,
    identifier: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    client_ip = get_client_ip(request)
    retry_after = check_login_ip_rate_limit(client_ip)
    if retry_after is not None:
        AuditService.record_event(
            db,
            action="LOGIN_RATE_LIMITED",
            entity_type="Auth",
            outcome="DENIED",
            metadata={"retry_after_seconds": retry_after},
            ip_address=client_ip,
            commit=True,
        )
        resp_429 = render_template(
            request,
            "auth/login.html",
            {
                "error": "Demasiadas tentativas de início de sessão a partir desta ligação. Aguarde antes de tentar novamente.",
                "identifier": identifier,
            },
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )
        resp_429.headers["Retry-After"] = str(retry_after)
        return resp_429

    try:
        payload = LoginInput(identifier=identifier, password=password)
        user, raw_token, _new_session = AuthService.authenticate_user(
            db,
            payload,
            ip_address=client_ip,
            user_agent=request.headers.get("user-agent"),
            previous_raw_token=request.cookies.get(settings.session_cookie_name),
        )
    except ValidationError as exc:
        record_login_ip_failure(client_ip)
        return render_template(
            request,
            "auth/login.html",
            {"error": extract_validation_error(exc), "identifier": identifier},
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    except AccountLockedError as exc:
        record_login_ip_failure(client_ip)
        return render_template(
            request,
            "auth/login.html",
            {"error": str(exc), "identifier": identifier},
            status_code=status.HTTP_423_LOCKED,
        )
    except AuthenticationError as exc:
        record_login_ip_failure(client_ip)
        return render_template(
            request,
            "auth/login.html",
            {"error": str(exc), "identifier": identifier},
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    clear_login_ip_failures(client_ip)
    redirect = RedirectResponse(
        url=_dashboard_url_for_user(user),
        status_code=status.HTTP_303_SEE_OTHER,
    )
    set_session_cookie(redirect, raw_token)
    return redirect


@router.post("/logout")
def logout_submit(
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_csrf_web),
):
    AuthService.logout_session(db, session, ip_address=get_client_ip(request))
    redirect = RedirectResponse(
        url="/auth/login?logged_out=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )
    clear_session_cookie(redirect)
    return redirect
