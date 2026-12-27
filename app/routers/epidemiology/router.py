from __future__ import annotations

from datetime import date, timedelta
import secrets
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response, status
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
from app.models.base import utc_now
from app.models.epidemiology import EPIDEMIO_AGE_GROUPS, EPIDEMIO_SEX_VALUES
from app.models.session import UserSession
from app.repositories.epidemiology.repository import EpidemiologyRepository
from app.routers.templates import (
    extract_validation_error,
    parse_checkbox,
    parse_optional_int,
    render_template,
)
from app.schemas.epidemiology import (
    EpidemiologyAccessGrantInput,
    EpidemiologyConditionCreateInput,
    EpidemiologyConditionVersionInput,
    EpidemiologyFilterInput,
    EpidemiologyOccurrenceCreateInput,
)
from app.services.admin_service import AdminService
from app.services.appointments.timezone_utils import to_luanda
from app.services.epidemiology import (
    EpidemiologyAccessService,
    EpidemiologyAggregationService,
    EpidemiologyExportService,
    EpidemiologyTaxonomyService,
)
from app.services.epidemiology.aggregation_service import (
    AGE_GROUP_LABELS_PT,
    ORIGIN_LABELS_PT,
    PV03_ACADEMIC_NOTICE,
)
from app.services.exceptions import (
    ConflictDomainError,
    DomainError,
    NotFoundDomainError,
    PermissionDomainError,
)

router = APIRouter(tags=["epidemiology"])

SEX_LABELS_PT = {
    "F": "Feminino",
    "M": "Masculino",
    "OUTRO": "Outro",
    "NAO_INFORMADO": "Não informado",
}


def _parse_dashboard_filters(
    *,
    date_from: str | None,
    date_to: str | None,
    province: str | None,
    municipality: str | None,
    commune: str | None,
    condition_code: str | None,
    origin: str | None,
    age_group: str | None,
) -> tuple[EpidemiologyFilterInput | None, str | None, dict[str, str]]:
    today = to_luanda(utc_now()).date()
    default_to = today.isoformat()
    default_from = (today - timedelta(days=29)).isoformat()

    raw_values = {
        "date_from": (date_from or default_from).strip(),
        "date_to": (date_to or default_to).strip(),
        "province": (province or "").strip(),
        "municipality": (municipality or "").strip(),
        "commune": (commune or "").strip(),
        "condition_code": (condition_code or "").strip(),
        "origin": (origin or "").strip(),
        "age_group": (age_group or "").strip(),
    }

    try:
        d_from = date.fromisoformat(raw_values["date_from"])
        d_to = date.fromisoformat(raw_values["date_to"])
    except ValueError:
        return None, "Formato de data inválido. Utilize AAAA-MM-DD.", raw_values

    try:
        flt = EpidemiologyFilterInput(
            date_from=d_from,
            date_to=d_to,
            province=raw_values["province"] or None,
            municipality=raw_values["municipality"] or None,
            commune=raw_values["commune"] or None,
            condition_code=raw_values["condition_code"] or None,
            origin=raw_values["origin"] or None,
            age_group=raw_values["age_group"] or None,
        )
        return flt, None, raw_values
    except ValidationError as exc:
        return None, extract_validation_error(exc), raw_values


# =============================================================================
# PAINEL EPIDEMIOLÓGICO E EXPORTAÇÃO (Fases 6, 7, 8, 9, 10)
# =============================================================================


@router.get("/epidemiology", response_class=HTMLResponse)
def epidemiology_dashboard_page(
    request: Request,
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    province: str | None = Query(default=None),
    municipality: str | None = Query(default=None),
    commune: str | None = Query(default=None),
    condition_code: str | None = Query(default=None),
    origin: str | None = Query(default=None),
    age_group: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_authenticated_web),
):
    try:
        grant = EpidemiologyAccessService.require_permission(
            db,
            actor=session.user,
            capability="view_dashboard",
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    flt, filter_error, raw_values = _parse_dashboard_filters(
        date_from=date_from,
        date_to=date_to,
        province=province,
        municipality=municipality,
        commune=commune,
        condition_code=condition_code,
        origin=origin,
        age_group=age_group,
    )

    dashboard = None
    api_query_url = ""
    export_query_url = ""
    status_code = 200

    if flt is not None:
        dashboard = EpidemiologyAggregationService.get_dashboard(
            db,
            actor=session.user,
            filters=flt,
            ip_address=get_client_ip(request),
            record_audit=True,
        )
        qs_params = {k: v for k, v in dashboard.applied_filters.items() if v}
        qs = urlencode(qs_params)
        api_query_url = f"/api/v1/epidemiology/dashboard?{qs}"
        export_query_url = f"/epidemiology/export?{qs}"
    else:
        status_code = status.HTTP_400_BAD_REQUEST

    conditions = EpidemiologyTaxonomyService.list_conditions(db, only_active=True)
    provinces = EpidemiologyRepository.list_distinct_provinces(db)

    return render_template(
        request,
        "epidemiology/dashboard.html",
        {
            "dashboard": dashboard,
            "filter_values": raw_values,
            "error_message": filter_error,
            "conditions": conditions,
            "provinces": provinces,
            "origin_labels": ORIGIN_LABELS_PT,
            "age_group_labels": AGE_GROUP_LABELS_PT,
            "age_groups": EPIDEMIO_AGE_GROUPS,
            "pv03_notice": PV03_ACADEMIC_NOTICE,
            "can_export": bool(grant.can_export_reports),
            "can_manage_taxonomy": bool(grant.can_manage_taxonomy),
            "api_query_url": api_query_url,
            "export_query_url": export_query_url,
        },
        session=session,
        status_code=status_code,
    )


@router.get("/epidemiology/export")
def epidemiology_export_csv_web(
    request: Request,
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    province: str | None = Query(default=None),
    municipality: str | None = Query(default=None),
    commune: str | None = Query(default=None),
    condition_code: str | None = Query(default=None),
    origin: str | None = Query(default=None),
    age_group: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_authenticated_web),
):
    flt, filter_error, _ = _parse_dashboard_filters(
        date_from=date_from,
        date_to=date_to,
        province=province,
        municipality=municipality,
        commune=commune,
        condition_code=condition_code,
        origin=origin,
        age_group=age_group,
    )
    if flt is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=filter_error or "Filtros inválidos para exportação.",
        )

    try:
        filename, csv_content = EpidemiologyExportService.export_aggregated_csv(
            db,
            actor=session.user,
            filters=flt,
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return Response(
        content=csv_content.encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store, private",
        },
    )


# =============================================================================
# GESTÃO DE TAXONOMIA EPIDEMIOLÓGICA VERSIONADA (Fase 3)
# =============================================================================


@router.get("/epidemiology/taxonomy", response_class=HTMLResponse)
def epidemiology_taxonomy_page(
    request: Request,
    created: str | None = Query(default=None),
    versioned: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_authenticated_web),
):
    try:
        EpidemiologyAccessService.require_permission(
            db,
            actor=session.user,
            capability="manage_taxonomy",
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    conditions = EpidemiologyTaxonomyService.list_conditions(db, only_active=False)
    success_message = None
    if created == "1":
        success_message = "Condição demonstrativa criada na taxonomia (v1 — DEMO_ACADEMICO)."
    elif versioned == "1":
        success_message = "Nova versão publicada na taxonomia preservando a versão anterior."

    return render_template(
        request,
        "epidemiology/taxonomy.html",
        {
            "conditions": conditions,
            "pv03_notice": PV03_ACADEMIC_NOTICE,
            "success_message": success_message,
            "error_message": None,
        },
        session=session,
    )


@router.post("/epidemiology/taxonomy")
def epidemiology_taxonomy_create(
    request: Request,
    code: str = Form(...),
    name: str = Form(...),
    category: str = Form(...),
    description: str = Form(default=""),
    triage_complaint_code: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_authenticated_web),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        payload = EpidemiologyConditionCreateInput(
            code=code,
            name=name,
            category=category,
            description=description or None,
            triage_complaint_code=triage_complaint_code or None,
        )
        EpidemiologyTaxonomyService.create_condition(
            db,
            actor=session.user,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        status_code = status.HTTP_409_CONFLICT if isinstance(exc, ConflictDomainError) else status.HTTP_400_BAD_REQUEST
        conditions = EpidemiologyTaxonomyService.list_conditions(db, only_active=False)
        return render_template(
            request,
            "epidemiology/taxonomy.html",
            {
                "conditions": conditions,
                "pv03_notice": PV03_ACADEMIC_NOTICE,
                "success_message": None,
                "error_message": msg,
            },
            session=session,
            status_code=status_code,
        )

    return RedirectResponse(url="/epidemiology/taxonomy?created=1", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/epidemiology/taxonomy/{condition_id}/version")
def epidemiology_taxonomy_new_version(
    condition_id: int,
    request: Request,
    name: str = Form(...),
    category: str = Form(...),
    description: str = Form(default=""),
    triage_complaint_code: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_authenticated_web),
    _csrf: UserSession = Depends(require_csrf_web),
):
    try:
        payload = EpidemiologyConditionVersionInput(
            name=name,
            category=category,
            description=description or None,
            triage_complaint_code=triage_complaint_code or None,
        )
        EpidemiologyTaxonomyService.create_new_version(
            db,
            actor=session.user,
            condition_id=condition_id,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        conditions = EpidemiologyTaxonomyService.list_conditions(db, only_active=False)
        return render_template(
            request,
            "epidemiology/taxonomy.html",
            {
                "conditions": conditions,
                "pv03_notice": PV03_ACADEMIC_NOTICE,
                "success_message": None,
                "error_message": msg,
            },
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(url="/epidemiology/taxonomy?versioned=1", status_code=status.HTTP_303_SEE_OTHER)


# =============================================================================
# REGISTO PROFISSIONAL DESIDENTIFICADO DE OCORRÊNCIAS (SUSPECT / CONFIRMED)
# =============================================================================


@router.get("/professional/epidemiology/occurrences/new", response_class=HTMLResponse)
def professional_occurrence_new_page(
    request: Request,
    recorded: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
):
    conditions = EpidemiologyTaxonomyService.list_conditions(db, only_active=True)
    units = AdminService.list_health_units(db, only_active=True)
    prof = session.user.professional_profile
    default_unit = prof.health_unit if prof else None
    today_iso = to_luanda(utc_now()).date().isoformat()
    has_dashboard_grant = EpidemiologyAccessService.get_active_grant(db, session.user) is not None

    return render_template(
        request,
        "epidemiology/occurrence_new.html",
        {
            "conditions": conditions,
            "health_units": units,
            "default_health_unit_id": prof.health_unit_id if prof else None,
            "default_province": default_unit.province if default_unit else "Luanda",
            "default_municipality": default_unit.municipality if default_unit else "",
            "age_groups": EPIDEMIO_AGE_GROUPS,
            "age_group_labels": AGE_GROUP_LABELS_PT,
            "sex_values": EPIDEMIO_SEX_VALUES,
            "sex_labels": SEX_LABELS_PT,
            "today_iso": today_iso,
            "client_operation_id": secrets.token_hex(16),
            "pv03_notice": PV03_ACADEMIC_NOTICE,
            "has_dashboard_grant": has_dashboard_grant,
            "success_message": (
                "Ocorrência desidentificada registada com sucesso para agregação epidemiológica."
                if recorded == "1"
                else None
            ),
            "error_message": None,
        },
        session=session,
    )


@router.post("/professional/epidemiology/occurrences/new")
def professional_occurrence_create_submit(
    request: Request,
    condition_id: str = Form(...),
    classification_origin: str = Form(...),
    event_date: str = Form(...),
    province: str = Form(...),
    municipality: str = Form(...),
    commune: str = Form(default=""),
    age_group: str = Form(default="NAO_INFORMADO"),
    sex: str = Form(default="NAO_INFORMADO"),
    health_unit_id: str = Form(default=""),
    confirmation_basis: str = Form(default=""),
    client_operation_id: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("PROFESSIONAL")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    cond_id = parse_optional_int(condition_id)
    unit_id = parse_optional_int(health_unit_id)
    try:
        if not cond_id:
            raise HTTPException(status_code=400, detail="Seleccione uma condição.")
        parsed_date = date.fromisoformat(event_date.strip())
        payload = EpidemiologyOccurrenceCreateInput(
            condition_id=cond_id,
            classification_origin=classification_origin,
            event_date=parsed_date,
            province=province,
            municipality=municipality,
            commune=commune or None,
            age_group=age_group,
            sex=sex,
            health_unit_id=unit_id,
            confirmation_basis=confirmation_basis or None,
            client_operation_id=client_operation_id or None,
        )
        EpidemiologyTaxonomyService.register_occurrence(
            db,
            actor=session.user,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (ValueError, ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        conditions = EpidemiologyTaxonomyService.list_conditions(db, only_active=True)
        units = AdminService.list_health_units(db, only_active=True)
        prof = session.user.professional_profile
        return render_template(
            request,
            "epidemiology/occurrence_new.html",
            {
                "conditions": conditions,
                "health_units": units,
                "default_health_unit_id": unit_id or (prof.health_unit_id if prof else None),
                "default_province": province,
                "default_municipality": municipality,
                "age_groups": EPIDEMIO_AGE_GROUPS,
                "age_group_labels": AGE_GROUP_LABELS_PT,
                "sex_values": EPIDEMIO_SEX_VALUES,
                "sex_labels": SEX_LABELS_PT,
                "today_iso": to_luanda(utc_now()).date().isoformat(),
                "client_operation_id": secrets.token_hex(16),
                "pv03_notice": PV03_ACADEMIC_NOTICE,
                "has_dashboard_grant": EpidemiologyAccessService.get_active_grant(db, session.user) is not None,
                "success_message": None,
                "error_message": msg,
            },
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url="/professional/epidemiology/occurrences/new?recorded=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )


# =============================================================================
# GESTÃO ADMINISTRATIVA DE AUTORIZAÇÕES EPIDEMIOLÓGICAS (Fase 10)
# =============================================================================


@router.get("/admin/epidemiology/grants", response_class=HTMLResponse)
def admin_epidemiology_grants_page(
    request: Request,
    saved: str | None = Query(default=None),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("ADMIN")),
):
    grants = EpidemiologyRepository.list_access_grants(db)
    eligible_users = EpidemiologyRepository.list_eligible_users_for_grants(db)
    return render_template(
        request,
        "admin/epidemiology_grants.html",
        {
            "grants": grants,
            "eligible_users": eligible_users,
            "pv03_notice": PV03_ACADEMIC_NOTICE,
            "success_message": "Autorização epidemiológica actualizada e auditada." if saved == "1" else None,
            "error_message": None,
        },
        session=session,
    )


@router.post("/admin/epidemiology/grants")
def admin_epidemiology_grants_upsert(
    request: Request,
    user_id: str = Form(...),
    can_view_dashboard: str | None = Form(default=None),
    can_export_reports: str | None = Form(default=None),
    can_manage_taxonomy: str | None = Form(default=None),
    is_active: str | None = Form(default=None),
    notes: str = Form(default=""),
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_roles("ADMIN")),
    _csrf: UserSession = Depends(require_csrf_web),
):
    uid = parse_optional_int(user_id)
    try:
        if not uid:
            raise ValueError("Seleccione um utilizador elegível.")
        payload = EpidemiologyAccessGrantInput(
            user_id=uid,
            can_view_dashboard=parse_checkbox(can_view_dashboard),
            can_export_reports=parse_checkbox(can_export_reports),
            can_manage_taxonomy=parse_checkbox(can_manage_taxonomy),
            is_active=parse_checkbox(is_active),
            notes=notes or None,
        )
        EpidemiologyAccessService.upsert_grant(
            db,
            admin_actor=session.user,
            data=payload,
            ip_address=get_client_ip(request),
        )
    except (ValueError, ValidationError, DomainError) as exc:
        msg = extract_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        grants = EpidemiologyRepository.list_access_grants(db)
        eligible_users = EpidemiologyRepository.list_eligible_users_for_grants(db)
        return render_template(
            request,
            "admin/epidemiology_grants.html",
            {
                "grants": grants,
                "eligible_users": eligible_users,
                "pv03_notice": PV03_ACADEMIC_NOTICE,
                "success_message": None,
                "error_message": msg,
            },
            session=session,
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return RedirectResponse(
        url="/admin/epidemiology/grants?saved=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )
