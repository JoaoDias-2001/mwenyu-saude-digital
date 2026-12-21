from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_client_ip, require_csrf_web, require_roles
from app.models.audit import AUDIT_OUTCOMES
from app.models.health_unit import HEALTH_UNIT_TYPES
from app.models.session import UserSession
from app.models.user import USER_ROLES
from app.routers.templates import (
    extract_validation_error,
    is_htmx_request,
    parse_checkbox,
    parse_optional_int,
    render_template,
)
from app.schemas.admin import (
    AuditLogFilterParams,
    HealthUnitCreateInput,
    HealthUnitUpdateInput,
    ProfessionalVerificationInput,
    UserStatusUpdateInput,
)
from app.services.admin_service import AdminService
from app.services.exceptions import (
    ConflictDomainError,
    NotFoundDomainError,
    ValidationDomainError,
)

router = APIRouter(prefix="/admin", tags=["Administração"])


@router.get("/dashboard", response_class=HTMLResponse)
def admin_dashboard(
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("ADMIN")),
) -> HTMLResponse:
    users = AdminService.list_users(db, actor=session.user)
    pending_professionals = AdminService.list_professionals(
        db, actor=session.user, is_verified=False
    )
    units = AdminService.list_health_units(db)
    return render_template(
        request,
        "dashboards/admin.html",
        {
            "total_users": len(users),
            "pending_professionals_count": len(pending_professionals),
            "total_health_units": len(units),
        },
        session=session,
    )


@router.get("/users", response_class=HTMLResponse)
def admin_users_page(
    request: Request,
    role: str | None = None,
    status_filter: str | None = None,
    search: str | None = None,
    updated: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("ADMIN")),
) -> HTMLResponse:
    cleaned_role = role.strip().upper() if role and role.strip() in USER_ROLES else None
    is_active_filter: bool | None = None
    if status_filter == "active":
        is_active_filter = True
    elif status_filter == "inactive":
        is_active_filter = False

    users = AdminService.list_users(
        db,
        actor=session.user,
        role=cleaned_role,
        is_active=is_active_filter,
        search=search,
    )
    notice = "Estado da conta actualizado com sucesso." if updated else None
    template_name = (
        "admin/partials/users_table.html" if is_htmx_request(request) else "admin/users.html"
    )
    return render_template(
        request,
        template_name,
        {
            "users": users,
            "roles": USER_ROLES,
            "selected_role": cleaned_role or "",
            "selected_status": status_filter or "",
            "search": search or "",
            "notice": notice,
            "error": error,
        },
        session=session,
    )


@router.post("/users/{user_id}/status")
def admin_toggle_user_status(
    user_id: int,
    request: Request,
    is_active: str = Form(...),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("ADMIN")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        AdminService.set_user_active_status(
            db,
            actor=session.user,
            target_user_id=user_id,
            data=UserStatusUpdateInput(is_active=parse_checkbox(is_active)),
            ip_address=get_client_ip(request),
        )
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValidationDomainError as exc:
        users = AdminService.list_users(db, actor=session.user)
        return render_template(
            request,
            "admin/users.html",
            {
                "users": users,
                "roles": USER_ROLES,
                "selected_role": "",
                "selected_status": "",
                "search": "",
                "error": str(exc),
            },
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(url="/admin/users?updated=1", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/professionals", response_class=HTMLResponse)
def admin_professionals_page(
    request: Request,
    verified: str | None = None,
    updated: str | None = None,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("ADMIN")),
) -> HTMLResponse:
    verified_filter: bool | None = None
    if verified == "true":
        verified_filter = True
    elif verified == "false":
        verified_filter = False

    professionals = AdminService.list_professionals(
        db, actor=session.user, is_verified=verified_filter
    )
    notice = "Estado de verificação profissional actualizado." if updated else None
    return render_template(
        request,
        "admin/professionals.html",
        {
            "professionals": professionals,
            "selected_verified": verified or "",
            "notice": notice,
        },
        session=session,
    )


@router.post("/professionals/{profile_id}/verify")
def admin_verify_professional(
    profile_id: int,
    request: Request,
    is_verified: str = Form(...),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("ADMIN")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        AdminService.set_professional_verification(
            db,
            actor=session.user,
            profile_id=profile_id,
            data=ProfessionalVerificationInput(is_verified=parse_checkbox(is_verified)),
            ip_address=get_client_ip(request),
        )
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return RedirectResponse(
        url="/admin/professionals?updated=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/health-units", response_class=HTMLResponse)
def admin_health_units_page(
    request: Request,
    created: str | None = None,
    updated: str | None = None,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("ADMIN")),
) -> HTMLResponse:
    units = AdminService.list_health_units(db)
    notice = None
    if created:
        notice = "Unidade sanitária criada com sucesso."
    elif updated:
        notice = "Unidade sanitária actualizada com sucesso."
    return render_template(
        request,
        "admin/health_units.html",
        {
            "units": units,
            "unit_types": HEALTH_UNIT_TYPES,
            "notice": notice,
        },
        session=session,
    )


@router.post("/health-units", response_class=HTMLResponse)
def admin_create_health_unit(
    request: Request,
    code: str = Form(...),
    name: str = Form(...),
    unit_type: str = Form(...),
    province: str = Form(...),
    municipality: str = Form(...),
    commune: str | None = Form(default=None),
    address: str | None = Form(default=None),
    contact_phone: str | None = Form(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("ADMIN")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        payload = HealthUnitCreateInput(
            code=code,
            name=name,
            unit_type=unit_type,
            province=province,
            municipality=municipality,
            commune=commune,
            address=address,
            contact_phone=contact_phone,
        )
        AdminService.create_health_unit(
            db,
            actor=session.user,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except (ValidationError, ConflictDomainError, ValidationDomainError) as exc:
        error_msg = (
            extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        )
        units = AdminService.list_health_units(db)
        return render_template(
            request,
            "admin/health_units.html",
            {"units": units, "unit_types": HEALTH_UNIT_TYPES, "error": error_msg},
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url="/admin/health-units?created=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/health-units/{unit_id}/update", response_class=HTMLResponse)
def admin_update_health_unit(
    unit_id: int,
    request: Request,
    name: str = Form(...),
    unit_type: str = Form(...),
    province: str = Form(...),
    municipality: str = Form(...),
    commune: str | None = Form(default=None),
    address: str | None = Form(default=None),
    contact_phone: str | None = Form(default=None),
    is_active: str | None = Form(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("ADMIN")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        payload = HealthUnitUpdateInput(
            name=name,
            unit_type=unit_type,
            province=province,
            municipality=municipality,
            commune=commune,
            address=address,
            contact_phone=contact_phone,
            is_active=parse_checkbox(is_active),
        )
        AdminService.update_health_unit(
            db,
            actor=session.user,
            unit_id=unit_id,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (ValidationError, ValidationDomainError) as exc:
        error_msg = (
            extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        )
        units = AdminService.list_health_units(db)
        return render_template(
            request,
            "admin/health_units.html",
            {"units": units, "unit_types": HEALTH_UNIT_TYPES, "error": error_msg},
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url="/admin/health-units?updated=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/audit-logs", response_class=HTMLResponse)
def admin_audit_logs_page(
    request: Request,
    actor_user_id: str | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    outcome: str | None = None,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("ADMIN")),
) -> HTMLResponse:
    try:
        filters = AuditLogFilterParams(
            actor_user_id=parse_optional_int(actor_user_id),
            action=action,
            entity_type=entity_type,
            outcome=outcome,
        )
        logs = AdminService.list_audit_logs(db, actor=session.user, filters=filters)
        error = None
    except ValidationError as exc:
        logs = []
        error = extract_validation_error(exc)

    template_name = (
        "admin/partials/audit_table.html"
        if is_htmx_request(request)
        else "admin/audit_logs.html"
    )
    return render_template(
        request,
        template_name,
        {
            "logs": logs,
            "outcomes": AUDIT_OUTCOMES,
            "filters": {
                "actor_user_id": actor_user_id or "",
                "action": action or "",
                "entity_type": entity_type or "",
                "outcome": outcome or "",
            },
            "error": error,
        },
        session=session,
    )
