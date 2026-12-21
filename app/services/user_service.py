from sqlalchemy.orm import Session

from app.models.user import PatientProfile, User
from app.repositories.health_unit_repository import HealthUnitRepository
from app.repositories.user_repository import UserRepository
from app.schemas.user import ProfileUpdateInput
from app.services.audit_service import AuditService
from app.services.exceptions import (
    ConflictDomainError,
    NotFoundDomainError,
    PermissionDomainError,
    ValidationDomainError,
)


class UserService:
    """Gestão de dados pessoais e consulta controlada de perfis."""

    @staticmethod
    def update_own_profile(
        db: Session,
        *,
        user: User,
        data: ProfileUpdateInput,
        ip_address: str | None = None,
    ) -> User:
        if data.email and data.email != user.email:
            existing = UserRepository.get_by_email(db, data.email)
            if existing is not None and existing.id != user.id:
                raise ConflictDomainError("Este endereço de email já está associado a outra conta.")

        user.full_name = data.full_name
        user.email = data.email

        if user.role == "PATIENT" and user.patient_profile is not None:
            profile = user.patient_profile
            if data.province:
                profile.province = data.province
            if data.municipality:
                profile.municipality = data.municipality
            profile.commune = data.commune
            profile.emergency_contact_name = data.emergency_contact_name
            profile.emergency_contact_phone = data.emergency_contact_phone

            if data.default_health_unit_id is not None:
                unit = HealthUnitRepository.get_by_id(db, data.default_health_unit_id)
                if unit is None or not unit.is_active:
                    raise ValidationDomainError("Unidade sanitária de referência inválida ou inactiva.")
                profile.default_health_unit_id = unit.id
            else:
                profile.default_health_unit_id = None

        elif user.role == "PROFESSIONAL" and user.professional_profile is not None:
            if data.specialty:
                user.professional_profile.specialty = data.specialty

        AuditService.record_event(
            db,
            action="PROFILE_UPDATED",
            entity_type="User",
            entity_id=user.id,
            outcome="SUCCESS",
            actor_user_id=user.id,
            actor_role=user.role,
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def get_patient_profile_for_actor(
        db: Session,
        *,
        actor: User,
        target_patient_id: int,
        authorized_professional: bool = False,
        ip_address: str | None = None,
    ) -> PatientProfile:
        """Consulta perfil de paciente aplicando defesa em profundidade anti-IDOR."""
        allowed = False
        if actor.role == "PATIENT":
            allowed = (
                actor.patient_profile is not None
                and actor.patient_profile.id == target_patient_id
            )
        elif actor.role == "PROFESSIONAL":
            allowed = (
                actor.professional_profile is not None
                and actor.professional_profile.is_verified
                and authorized_professional
            )

        if not allowed:
            AuditService.record_event(
                db,
                action="IDOR_ACCESS_DENIED",
                entity_type="PatientProfile",
                entity_id=target_patient_id,
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError("Sem permissão para aceder aos dados deste paciente.")

        profile = UserRepository.get_patient_by_id(db, target_patient_id)
        if profile is None:
            raise NotFoundDomainError("Perfil de paciente não encontrado.")
        return profile