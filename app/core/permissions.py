from datetime import timedelta
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.security import constant_time_compare, ensure_utc, hash_token_sha256
from app.models.base import utc_now
from app.models.session import UserSession
from app.models.user import User
from app.repositories.session_repository import SessionRepository
from app.services.audit_service import AuditService


def get_client_ip(request: Request) -> str | None:
    """Extrai o endereço IP técnico do cliente para auditoria."""
    if request.client and request.client.host:
        return request.client.host[:45]
    return None


def get_optional_session(
    request: Request,
    db: Session = Depends(get_db),
) -> UserSession | None:
    """Valida o cookie de sessão contra a BD (não revogada, dentro do prazo e utilizador activo)."""
    raw_token = request.cookies.get(settings.session_cookie_name)
    if not raw_token:
        return None

    token_hash = hash_token_sha256(raw_token)
    user_session = SessionRepository.get_by_token_hash(db, token_hash)
    if user_session is None or user_session.revoked_at is not None:
        return None

    now = utc_now()
    expires_at = ensure_utc(user_session.expires_at)
    inactivity_limit = ensure_utc(user_session.last_activity_at) + timedelta(
        seconds=settings.session_max_age_seconds
    )

    if now >= expires_at or now >= inactivity_limit:
        SessionRepository.revoke(db, user_session, now)
        db.commit()
        return None

    if user_session.user is None or not user_session.user.is_active:
        SessionRepository.revoke(db, user_session, now)
        db.commit()
        return None

    SessionRepository.touch(db, user_session, now)
    db.commit()
    return user_session


def require_authenticated_web(
    session: UserSession | None = Depends(get_optional_session),
) -> UserSession:
    """Exige sessão autenticada em rotas HTML; redirecciona anónimos para /auth/login."""
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_303_SEE_OTHER,
            headers={"Location": "/auth/login"},
        )
    return session


def require_authenticated_api(
    session: UserSession | None = Depends(get_optional_session),
) -> UserSession:
    """Exige sessão autenticada em rotas /api/v1/*; devolve HTTP 401 a anónimos."""
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autenticação obrigatória.",
        )
    return session


async def _validate_csrf_token(
    request: Request,
    db: Session,
    session: UserSession,
) -> UserSession:
    """Valida token CSRF em cabeçalho (HTMX/API) ou formulário HTML em tempo constante."""
    provided_token = request.headers.get(settings.csrf_header_name)

    if not provided_token:
        content_type = (request.headers.get("content-type") or "").lower()
        if "application/x-www-form-urlencoded" in content_type or "multipart/form-data" in content_type:
            form_data = await request.form()
            raw_field = form_data.get("csrf_token")
            if isinstance(raw_field, str):
                provided_token = raw_field

    if not constant_time_compare(provided_token, session.csrf_token):
        AuditService.record_event(
            db,
            action="CSRF_REJECTED",
            entity_type="UserSession",
            entity_id=session.id,
            outcome="DENIED",
            actor_user_id=session.user_id,
            actor_role=session.user.role,
            metadata={"path": request.url.path, "method": request.method},
            ip_address=get_client_ip(request),
            commit=True,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token CSRF inválido ou ausente.",
        )
    return session


async def require_csrf_web(
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_authenticated_web),
) -> UserSession:
    return await _validate_csrf_token(request, db, session)


async def require_csrf_api(
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_authenticated_api),
) -> UserSession:
    return await _validate_csrf_token(request, db, session)


def require_roles(*allowed_roles: str, api: bool = False):
    """Dependência RBAC; exige verificação administrativa (is_verified) para Profissionais."""
    auth_dependency = require_authenticated_api if api else require_authenticated_web

    def _checker(
        request: Request,
        db: Session = Depends(get_db),
        session: UserSession = Depends(auth_dependency),
    ) -> UserSession:
        user = session.user

        if user.role not in allowed_roles:
            AuditService.record_event(
                db,
                action="ACCESS_DENIED",
                entity_type="Route",
                entity_id=request.url.path,
                outcome="DENIED",
                actor_user_id=user.id,
                actor_role=user.role,
                metadata={"required_roles": list(allowed_roles)},
                ip_address=get_client_ip(request),
                commit=True,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Sem permissão para aceder a este recurso.",
            )

        if user.role == "PROFESSIONAL":
            prof_profile = user.professional_profile
            if prof_profile is None or not prof_profile.is_verified:
                AuditService.record_event(
                    db,
                    action="UNVERIFIED_PROFESSIONAL_BLOCKED",
                    entity_type="ProfessionalProfile",
                    entity_id=prof_profile.id if prof_profile else None,
                    outcome="DENIED",
                    actor_user_id=user.id,
                    actor_role=user.role,
                    metadata={"path": request.url.path},
                    ip_address=get_client_ip(request),
                    commit=True,
                )
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Conta profissional pendente de verificação administrativa.",
                )

        return session

    return _checker


def enforce_patient_access(
    db: Session,
    *,
    actor: User,
    target_patient_id: int,
    ip_address: str | None = None,
    authorized_professional: bool = False,
) -> None:
    """Controlo anti-IDOR: restringe leitura de dados clínicos do paciente (CT-PERM-01/03/04)."""
    if actor.role == "PATIENT":
        if actor.patient_profile is not None and actor.patient_profile.id == target_patient_id:
            return
    elif actor.role == "PROFESSIONAL":
        prof = actor.professional_profile
        if prof is not None and prof.is_verified and authorized_professional:
            return

    AuditService.record_event(
        db,
        action="IDOR_ACCESS_DENIED",
        entity_type="PatientProfile",
        entity_id=target_patient_id,
        outcome="DENIED",
        actor_user_id=actor.id,
        actor_role=actor.role,
        metadata={"target_patient_id": target_patient_id},
        ip_address=ip_address,
        commit=True,
    )
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Acesso negado aos dados deste paciente.",
    )