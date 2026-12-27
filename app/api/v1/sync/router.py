from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.permissions import get_client_ip, require_authenticated_api
from app.models.base import utc_now
from app.models.session import UserSession
from app.schemas.sync import (
    SyncPingResponse,
    SyncPushRequest,
    SyncPushResponse,
    SyncStatusResponse,
)
from app.services.audit_service import AuditService
from app.services.sync import SyncService, check_sync_rate_limit

router = APIRouter(prefix="/api/v1/sync", tags=["sync-api"])


def _verify_api_csrf(
    request: Request,
    db: Session,
    session: UserSession,
) -> None:
    provided = request.headers.get(settings.csrf_header_name, "").strip()
    if not provided or not hmac.compare_digest(provided, session.csrf_token):
        AuditService.record_event(
            db,
            action="CSRF_FAILED",
            entity_type="SyncAPI",
            outcome="DENIED",
            actor_user_id=session.user_id,
            actor_role=session.user.role,
            ip_address=get_client_ip(request),
            commit=True,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token CSRF inválido ou ausente para sincronização.",
        )


@router.get("/ping", response_model=SyncPingResponse)
def sync_connectivity_ping(
    session: UserSession = Depends(require_authenticated_api),
):
    """Confirma conectividade efectiva com o servidor e validade da sessão (Fase 6)."""
    return SyncPingResponse(
        status="ok",
        server_time_utc=utc_now(),
        app_version=settings.app_version,
        demo_academic_mode=settings.demo_academic_mode,
        user_id=session.user_id,
        user_role=session.user.role,
    )


@router.get("/status", response_model=SyncStatusResponse)
def sync_status_endpoint(
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_authenticated_api),
):
    """Devolve o estado de sincronização e recibos recentes isolados ao utilizador autenticado."""
    return SyncService.get_status_for_user(db, actor=session.user)


@router.post("/push", response_model=SyncPushResponse)
def sync_push_endpoint(
    request: Request,
    payload: SyncPushRequest,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_authenticated_api),
):
    """Recebe lote de operações offline com validação de sessão, CSRF, rate-limit, RBAC e idempotência."""
    _verify_api_csrf(request, db, session)

    retry_after = check_sync_rate_limit(session.user_id)
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Limite de pedidos de sincronização atingido. Aguarde antes de tentar novamente.",
            headers={"Retry-After": str(retry_after)},
        )

    return SyncService.process_push_batch(
        db,
        actor=session.user,
        request_data=payload,
        ip_address=get_client_ip(request),
    )
