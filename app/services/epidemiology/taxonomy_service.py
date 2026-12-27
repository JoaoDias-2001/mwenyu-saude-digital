from datetime import date
import secrets

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.base import utc_now
from app.models.epidemiology import EpidemiologyCondition, EpidemiologyOccurrence
from app.models.user import User
from app.repositories.epidemiology.repository import EpidemiologyRepository
from app.repositories.health_unit_repository import HealthUnitRepository
from app.schemas.epidemiology.schemas import (
    EpidemiologyConditionCreateInput,
    EpidemiologyConditionVersionInput,
    EpidemiologyOccurrenceCreateInput,
)
from app.services.appointments.timezone_utils import to_luanda
from app.services.audit_service import AuditService
from app.services.epidemiology.access_service import EpidemiologyAccessService
from app.services.exceptions import (
    ConflictDomainError,
    NotFoundDomainError,
    PermissionDomainError,
    ValidationDomainError,
)


def _generate_occurrence_code(db: Session) -> str:
    for _ in range(20):
        candidate = f"MW-EPI-{secrets.token_hex(3).upper()}"
        if EpidemiologyRepository.get_occurrence_by_code(db, candidate) is None:
            return candidate
    raise ConflictDomainError("Não foi possível gerar código único para a ocorrência epidemiológica.")


class EpidemiologyTaxonomyService:
    """Gestão versionada da taxonomia epidemiológica e registo desidentificado de ocorrências (Fases 2 e 3)."""

    @staticmethod
    def list_conditions(db: Session, *, only_active: bool = True) -> list[EpidemiologyCondition]:
        return EpidemiologyRepository.list_conditions(db, only_active=only_active)

    @staticmethod
    def create_condition(
        db: Session,
        *,
        actor: User,
        data: EpidemiologyConditionCreateInput,
        ip_address: str | None = None,
    ) -> EpidemiologyCondition:
        """Cria condição v1 sempre em estado DEMO_ACADEMICO (PV-03 pendente)."""
        EpidemiologyAccessService.require_permission(
            db,
            actor=actor,
            capability="manage_taxonomy",
            ip_address=ip_address,
        )
        if EpidemiologyRepository.get_latest_condition_by_code(db, data.code) is not None:
            raise ConflictDomainError(
                f"Já existe uma condição configurada com o código {data.code}. Crie uma nova versão."
            )

        entry = EpidemiologyCondition(
            code=data.code,
            version=1,
            name=data.name,
            category=data.category,
            description=data.description,
            triage_complaint_code=data.triage_complaint_code,
            validation_status="DEMO_ACADEMICO",
            is_active=True,
            created_by_user_id=actor.id,
            updated_by_user_id=actor.id,
        )
        EpidemiologyRepository.create_condition(db, entry)

        AuditService.record_event(
            db,
            action="EPIDEMIO_TAXONOMY_CREATED",
            entity_type="EpidemiologyCondition",
            entity_id=entry.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={
                "code": entry.code,
                "version": entry.version,
                "validation_status": entry.validation_status,
            },
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(entry)
        return entry

    @staticmethod
    def create_new_version(
        db: Session,
        *,
        actor: User,
        condition_id: int,
        data: EpidemiologyConditionVersionInput,
        ip_address: str | None = None,
    ) -> EpidemiologyCondition:
        """Versiona uma condição preservando a versão anterior e sem promover para validação oficial."""
        EpidemiologyAccessService.require_permission(
            db,
            actor=actor,
            capability="manage_taxonomy",
            ip_address=ip_address,
        )
        current = EpidemiologyRepository.get_condition_by_id(db, condition_id)
        if current is None:
            raise NotFoundDomainError("Condição epidemiológica não encontrada.")

        latest = EpidemiologyRepository.get_latest_condition_by_code(db, current.code)
        next_version = (latest.version if latest else current.version) + 1
        current.is_active = False
        current.updated_by_user_id = actor.id

        new_entry = EpidemiologyCondition(
            code=current.code,
            version=next_version,
            name=data.name,
            category=data.category,
            description=data.description,
            triage_complaint_code=data.triage_complaint_code,
            validation_status="DEMO_ACADEMICO",
            is_active=True,
            previous_version_id=current.id,
            created_by_user_id=actor.id,
            updated_by_user_id=actor.id,
        )
        EpidemiologyRepository.create_condition(db, new_entry)

        AuditService.record_event(
            db,
            action="EPIDEMIO_TAXONOMY_VERSIONED",
            entity_type="EpidemiologyCondition",
            entity_id=new_entry.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={
                "code": new_entry.code,
                "previous_version_id": current.id,
                "new_version": new_entry.version,
            },
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(new_entry)
        return new_entry

    @staticmethod
    def register_occurrence(
        db: Session,
        *,
        actor: User,
        data: EpidemiologyOccurrenceCreateInput,
        ip_address: str | None = None,
        today_luanda: date | None = None,
        demo_mode: bool | None = None,
    ) -> EpidemiologyOccurrence:
        """Regista ocorrência desidentificada (SUSPECT ou CONFIRMED) exclusivamente por Profissional verificado."""
        if (
            not actor.is_active
            or actor.role != "PROFESSIONAL"
            or actor.professional_profile is None
            or not actor.professional_profile.is_verified
        ):
            AuditService.record_event(
                db,
                action="ACCESS_DENIED",
                entity_type="EpidemiologyOccurrence",
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError(
                "Apenas profissionais de saúde autenticados e verificados podem registar ocorrências epidemiológicas."
            )

        prof = actor.professional_profile
        if data.client_operation_id:
            existing = EpidemiologyRepository.get_occurrence_by_client_operation_id(
                db, data.client_operation_id
            )
            if existing is not None:
                if existing.recorded_by_professional_id != prof.id:
                    raise ConflictDomainError("Identificador de operação já utilizado.")
                return existing

        condition = EpidemiologyRepository.get_condition_by_id(db, data.condition_id)
        if condition is None:
            raise NotFoundDomainError("Condição epidemiológica não encontrada.")
        if not condition.is_active:
            raise ValidationDomainError("A entrada de taxonomia seleccionada encontra-se inactiva.")

        is_demo = settings.demo_academic_mode if demo_mode is None else demo_mode
        if not is_demo and condition.validation_status != "VALIDADO_EPIDEMIOLOGICAMENTE":
            raise ValidationDomainError(
                "No modo operacional, apenas condições epidemiologicamente validadas podem ser notificadas."
            )

        today = today_luanda or to_luanda(utc_now()).date()
        if data.event_date > today:
            raise ValidationDomainError("A data da ocorrência não pode ser futura.")

        unit_id = data.health_unit_id if data.health_unit_id is not None else prof.health_unit_id
        if unit_id is not None:
            unit = HealthUnitRepository.get_by_id(db, unit_id)
            if unit is None or not unit.is_active:
                raise ValidationDomainError("Unidade sanitária inválida ou inactiva.")

        occ = EpidemiologyOccurrence(
            occurrence_code=_generate_occurrence_code(db),
            client_operation_id=data.client_operation_id,
            condition_id=condition.id,
            condition_code_snapshot=condition.code,
            condition_name_snapshot=condition.name,
            condition_version_snapshot=condition.version,
            condition_validation_status_snapshot=condition.validation_status,
            classification_origin=data.classification_origin,
            event_date=data.event_date,
            province=data.province,
            municipality=data.municipality,
            commune=data.commune,
            age_group=data.age_group,
            sex=data.sex,
            health_unit_id=unit_id,
            recorded_by_professional_id=prof.id,
            confirmation_basis=data.confirmation_basis,
            is_demo_academic=(condition.validation_status != "VALIDADO_EPIDEMIOLOGICAMENTE"),
        )
        try:
            EpidemiologyRepository.create_occurrence(db, occ)
            AuditService.record_event(
                db,
                action="EPIDEMIO_OCCURRENCE_CREATED",
                entity_type="EpidemiologyOccurrence",
                entity_id=occ.id,
                outcome="SUCCESS",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={
                    "occurrence_code": occ.occurrence_code,
                    "condition_code": occ.condition_code_snapshot,
                    "origin": occ.classification_origin,
                    "province": occ.province,
                },
                ip_address=ip_address,
            )
            db.commit()
        except Exception:
            db.rollback()
            raise

        db.refresh(occ)
        return occ
