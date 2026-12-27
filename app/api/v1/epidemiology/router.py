from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_client_ip, require_authenticated_api
from app.models.base import utc_now
from app.models.session import UserSession
from app.routers.templates import extract_validation_error
from app.schemas.epidemiology import (
    EpidemiologyDashboardResponse,
    EpidemiologyFilterInput,
)
from app.services.appointments.timezone_utils import to_luanda
from app.services.epidemiology import (
    EpidemiologyAggregationService,
    EpidemiologyExportService,
)
from app.services.exceptions import DomainError, PermissionDomainError

router = APIRouter(prefix="/api/v1/epidemiology", tags=["epidemiology-api"])


def _build_filters_from_query(
    *,
    date_from: str | None,
    date_to: str | None,
    province: str | None,
    municipality: str | None,
    commune: str | None,
    condition_code: str | None,
    origin: str | None,
    age_group: str | None,
) -> EpidemiologyFilterInput:
    today = to_luanda(utc_now()).date()
    try:
        parsed_to = date.fromisoformat(date_to.strip()) if date_to and date_to.strip() else today
        parsed_from = (
            date.fromisoformat(date_from.strip())
            if date_from and date_from.strip()
            else parsed_to - timedelta(days=29)
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Formato de data inválido. Utilize AAAA-MM-DD.",
        ) from exc

    try:
        return EpidemiologyFilterInput(
            date_from=parsed_from,
            date_to=parsed_to,
            province=province or None,
            municipality=municipality or None,
            commune=commune or None,
            condition_code=condition_code or None,
            origin=origin or None,
            age_group=age_group or None,
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=extract_validation_error(exc),
        ) from exc


@router.get("/dashboard", response_model=EpidemiologyDashboardResponse)
def get_epidemiology_dashboard_api(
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
    session: UserSession = Depends(require_authenticated_api),
):
    """Devolve indicadores agregados já protegidos por supressão primária e complementar (CT-EPI-05)."""
    filters = _build_filters_from_query(
        date_from=date_from,
        date_to=date_to,
        province=province,
        municipality=municipality,
        commune=commune,
        condition_code=condition_code,
        origin=origin,
        age_group=age_group,
    )
    try:
        return EpidemiologyAggregationService.get_dashboard(
            db,
            actor=session.user,
            filters=filters,
            ip_address=get_client_ip(request),
            record_audit=True,
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DomainError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/export.csv")
def export_epidemiology_csv_api(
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
    session: UserSession = Depends(require_authenticated_api),
):
    """Exporta relatório CSV exclusivamente agregado e protegido (CT-EPI-06)."""
    filters = _build_filters_from_query(
        date_from=date_from,
        date_to=date_to,
        province=province,
        municipality=municipality,
        commune=commune,
        condition_code=condition_code,
        origin=origin,
        age_group=age_group,
    )
    try:
        filename, csv_content = EpidemiologyExportService.export_aggregated_csv(
            db,
            actor=session.user,
            filters=filters,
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
