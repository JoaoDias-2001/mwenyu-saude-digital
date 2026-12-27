from sqlalchemy.orm import Session

from app.models.base import utc_now
from app.models.epidemiology import EpidemiologyAccessGrant
from app.models.user import User
from app.repositories.epidemiology.repository import EpidemiologyRepository
from app.repositories.user_repository import UserRepository
from app.schemas.epidemiology.schemas import EpidemiologyAccessGrantInput
from app.services.audit_service import AuditService
from app.services.exceptions import (
    NotFoundDomainError,
    PermissionDomainError,
    ValidationDomainError,
)


class EpidemiologyAccessService:
    """Gestão e verificação de autorizações explícitas do módulo epidemiológico (Fase 10)."""

    @staticmethod
    def get_active_grant(db: Session, actor: User) -> EpidemiologyAccessGrant | None:
        if not actor.is_active:
            return None
        if actor.role == "PATIENT":
            return None
        if actor.role == "PROFESSIONAL":
            if actor.professional_profile is None or not actor.professional_profile.is_verified:
                return None
        grant = EpidemiologyRepository.get_access_grant_for_user(db, actor.id)
        if grant is None or not grant.is_active:
            return None
        return grant

    @classmethod
    def require_permission(
        cls,
        db: Session,
        *,
        actor: User,
        capability: str,
        ip_address: str | None = None,
    ) -> EpidemiologyAccessGrant:
        """Exige autorização epidemiológica explícita (nem todo Admin/Profissional tem acesso)."""
        grant = cls.get_active_grant(db, actor)
        allowed = False
        if grant is not None:
            if capability == "view_dashboard":
                allowed = bool(grant.can_view_dashboard)
            elif capability == "export_reports":
                allowed = bool(grant.can_view_dashboard and grant.can_export_reports)
            elif capability == "manage_taxonomy":
                allowed = bool(grant.can_manage_taxonomy)

        if not allowed:
            AuditService.record_event(
                db,
                action="EPIDEMIO_ACCESS_DENIED",
                entity_type="EpidemiologyModule",
                entity_id=capability,
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={"required_capability": capability},
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError(
                "Sem autorização epidemiológica explícita para esta operação."
            )
        return grant

    @staticmethod
    def upsert_grant(
        db: Session,
        *,
        admin_actor: User,
        data: EpidemiologyAccessGrantInput,
        ip_address: str | None = None,
    ) -> EpidemiologyAccessGrant:
        """Atribui ou actualiza autorização epidemiológica (apenas ADMIN activo pode gerir grants)."""
        if not admin_actor.is_active or admin_actor.role != "ADMIN":
            AuditService.record_event(
                db,
                action="ACCESS_DENIED",
                entity_type="EpidemiologyAccessGrant",
                outcome="DENIED",
                actor_user_id=admin_actor.id,
                actor_role=admin_actor.role,
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError("Apenas administradores activos podem gerir autorizações epidemiológicas.")

        target = UserRepository.get_by_id(db, data.user_id)
        if target is None or not target.is_active:
            raise NotFoundDomainError("Utilizador alvo não encontrado ou inactivo.")

        if target.role == "PATIENT":
            raise ValidationDomainError(
                "Contas de Paciente não podem receber autorizações de vigilância epidemiológica."
            )
        if target.role == "PROFESSIONAL":
            if target.professional_profile is None or not target.professional_profile.is_verified:
                raise ValidationDomainError(
                    "Apenas profissionais de saúde verificados podem receber autorização epidemiológica."
                )

        now = utc_now()
        grant = EpidemiologyRepository.get_access_grant_for_user(db, target.id)
        if grant is None:
            grant = EpidemiologyAccessGrant(
                user_id=target.id,
                can_view_dashboard=data.can_view_dashboard,
                can_export_reports=data.can_export_reports,
                can_manage_taxonomy=data.can_manage_taxonomy,
                is_active=data.is_active,
                granted_by_user_id=admin_actor.id,
                granted_at=now,
                revoked_at=None if data.is_active else now,
                notes=data.notes,
            )
            db.add(grant)
            db.flush()
        else:
            grant.can_view_dashboard = data.can_view_dashboard
            grant.can_export_reports = data.can_export_reports
            grant.can_manage_taxonomy = data.can_manage_taxonomy
            grant.is_active = data.is_active
            grant.granted_by_user_id = admin_actor.id
            grant.revoked_at = None if data.is_active else now
            grant.notes = data.notes
            db.flush()

        AuditService.record_event(
            db,
            action="EPIDEMIO_ACCESS_GRANTED" if data.is_active else "EPIDEMIO_ACCESS_REVOKED",
            entity_type="EpidemiologyAccessGrant",
            entity_id=grant.id,
            outcome="SUCCESS",
            actor_user_id=admin_actor.id,
            actor_role=admin_actor.role,
            metadata={
                "target_user_id": target.id,
                "target_role": target.role,
                "can_view_dashboard": grant.can_view_dashboard,
                "can_export_reports": grant.can_export_reports,
                "can_manage_taxonomy": grant.can_manage_taxonomy,
                "is_active": grant.is_active,
            },
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(grant)
        return grant
