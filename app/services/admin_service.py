from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.models.base import utc_now
from app.models.health_unit import HealthUnit
from app.models.user import ProfessionalProfile, User
from app.repositories.health_unit_repository import HealthUnitRepository
from app.repositories.session_repository import SessionRepository
from app.repositories.user_repository import UserRepository
from app.schemas.admin import (
    AuditLogFilterParams,
    HealthUnitCreateInput,
    HealthUnitUpdateInput,
    ProfessionalVerificationInput,
    UserStatusUpdateInput,
)
from app.services.audit_service import AuditService
from app.services.exceptions import (
    ConflictDomainError,
    NotFoundDomainError,
    PermissionDomainError,
    ValidationDomainError,
)


def _require_admin_actor(actor: User) -> None:
    if actor.role != "ADMIN" or not actor.is_active:
        raise PermissionDomainError("Operação restrita a administradores activos.")


class AdminService:
    """Casos de uso administrativos do CP02 (RF-ADM-01, RF-ADM-02, RF-ADM-03, RF-ADM-06)."""

    @staticmethod
    def create_health_unit(
        db: Session,
        *,
        actor: User,
        data: HealthUnitCreateInput,
        ip_address: str | None = None,
    ) -> HealthUnit:
        _require_admin_actor(actor)
        if HealthUnitRepository.get_by_code(db, data.code) is not None:
            raise ConflictDomainError("Já existe uma unidade sanitária com este código.")

        unit = HealthUnit(
            code=data.code,
            name=data.name,
            unit_type=data.unit_type,
            province=data.province,
            municipality=data.municipality,
            commune=data.commune,
            address=data.address,
            contact_phone=data.contact_phone,
            is_active=True,
        )
        HealthUnitRepository.create(db, unit)

        AuditService.record_event(
            db,
            action="HEALTH_UNIT_CREATED",
            entity_type="HealthUnit",
            entity_id=unit.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={"code": unit.code, "province": unit.province},
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(unit)
        return unit

    @staticmethod
    def update_health_unit(
        db: Session,
        *,
        actor: User,
        unit_id: int,
        data: HealthUnitUpdateInput,
        ip_address: str | None = None,
    ) -> HealthUnit:
        _require_admin_actor(actor)
        unit = HealthUnitRepository.get_by_id(db, unit_id)
        if unit is None:
            raise NotFoundDomainError("Unidade sanitária não encontrada.")

        unit.name = data.name
        unit.unit_type = data.unit_type
        unit.province = data.province
        unit.municipality = data.municipality
        unit.commune = data.commune
        unit.address = data.address
        unit.contact_phone = data.contact_phone
        unit.is_active = data.is_active

        AuditService.record_event(
            db,
            action="HEALTH_UNIT_UPDATED",
            entity_type="HealthUnit",
            entity_id=unit.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={"code": unit.code, "is_active": unit.is_active},
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(unit)
        return unit

    @staticmethod
    def list_health_units(db: Session, *, only_active: bool = False) -> list[HealthUnit]:
        return HealthUnitRepository.list_units(db, only_active=only_active)

    @staticmethod
    def list_users(
        db: Session,
        *,
        actor: User,
        role: str | None = None,
        is_active: bool | None = None,
        search: str | None = None,
    ) -> list[User]:
        _require_admin_actor(actor)
        return UserRepository.list_users(db, role=role, is_active=is_active, search=search)

    @staticmethod
    def set_user_active_status(
        db: Session,
        *,
        actor: User,
        target_user_id: int,
        data: UserStatusUpdateInput,
        ip_address: str | None = None,
    ) -> User:
        _require_admin_actor(actor)
        if actor.id == target_user_id and not data.is_active:
            raise ValidationDomainError("O administrador não pode desactivar a própria conta.")

        target = UserRepository.get_by_id(db, target_user_id)
        if target is None:
            raise NotFoundDomainError("Utilizador não encontrado.")

        target.is_active = data.is_active
        revoked_sessions = 0
        if not data.is_active:
            revoked_sessions = SessionRepository.revoke_all_for_user(db, target.id, utc_now())

        AuditService.record_event(
            db,
            action="USER_ACTIVATED" if data.is_active else "USER_SUSPENDED",
            entity_type="User",
            entity_id=target.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={"target_role": target.role, "revoked_sessions": revoked_sessions},
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(target)
        return target

    @staticmethod
    def list_professionals(
        db: Session,
        *,
        actor: User,
        is_verified: bool | None = None,
    ) -> list[ProfessionalProfile]:
        _require_admin_actor(actor)
        return UserRepository.list_professionals(db, is_verified=is_verified)

    @staticmethod
    def set_professional_verification(
        db: Session,
        *,
        actor: User,
        profile_id: int,
        data: ProfessionalVerificationInput,
        ip_address: str | None = None,
    ) -> ProfessionalProfile:
        _require_admin_actor(actor)
        profile = UserRepository.get_professional_by_id(db, profile_id)
        if profile is None:
            raise NotFoundDomainError("Perfil profissional não encontrado.")

        profile.is_verified = data.is_verified
        if data.is_verified:
            profile.verified_by_user_id = actor.id
            profile.verified_at = utc_now()
        else:
            profile.verified_by_user_id = None
            profile.verified_at = None

        AuditService.record_event(
            db,
            action=(
                "PROFESSIONAL_VERIFIED"
                if data.is_verified
                else "PROFESSIONAL_VERIFICATION_REVOKED"
            ),
            entity_type="ProfessionalProfile",
            entity_id=profile.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={"professional_user_id": profile.user_id},
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(profile)
        return profile

    @staticmethod
    def list_audit_logs(
        db: Session,
        *,
        actor: User,
        filters: AuditLogFilterParams,
    ) -> list[AuditLog]:
        _require_admin_actor(actor)
        return AuditService.list_logs(
            db,
            actor_user_id=filters.actor_user_id,
            action=filters.action,
            entity_type=filters.entity_type,
            outcome=filters.outcome,
            limit=filters.limit,
            offset=filters.offset,
        )