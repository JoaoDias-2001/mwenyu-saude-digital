from sqlalchemy.orm import Session

from app.models.user import User
from app.models.vaccination import VaccineCatalog
from app.repositories.vaccination_repository import VaccinationRepository
from app.schemas.vaccination import VaccineCatalogCreateInput, VaccineCatalogVersionInput
from app.services.audit_service import AuditService
from app.services.exceptions import (
    ConflictDomainError,
    NotFoundDomainError,
    PermissionDomainError,
)


def _require_admin(
    db: Session,
    actor: User,
    *,
    entity_id: int | None = None,
    ip_address: str | None = None,
) -> None:
    if actor.is_active and actor.role == "ADMIN":
        return
    AuditService.record_event(
        db,
        action="ACCESS_DENIED",
        entity_type="VaccineCatalog",
        entity_id=entity_id,
        outcome="DENIED",
        actor_user_id=actor.id,
        actor_role=actor.role,
        ip_address=ip_address,
        commit=True,
    )
    raise PermissionDomainError("Operação restrita a administradores activos.")


class VaccineCatalogService:
    """Gestão estruturada e versionada do catálogo de vacinas (CP06 / PV-02 pendente)."""

    @staticmethod
    def list_catalog(
        db: Session,
        *,
        search: str | None = None,
        only_active: bool = True,
    ) -> list[VaccineCatalog]:
        return VaccinationRepository.list_vaccines(
            db,
            search=search,
            only_active=only_active,
        )

    @staticmethod
    def get_vaccine_with_history(
        db: Session,
        vaccine_id: int,
    ) -> tuple[VaccineCatalog, list[VaccineCatalog]]:
        entry = VaccinationRepository.get_vaccine_by_id(db, vaccine_id)
        if entry is None:
            raise NotFoundDomainError("Entrada de catálogo vacinal não encontrada.")
        versions = VaccinationRepository.list_vaccine_versions(db, entry.code)
        return entry, versions

    @staticmethod
    def create_vaccine(
        db: Session,
        *,
        actor: User,
        data: VaccineCatalogCreateInput,
        ip_address: str | None = None,
    ) -> VaccineCatalog:
        """Cria nova vacina v1 sempre em estado DEMO_ACADEMICO (aprovação clínica não é acto administrativo)."""
        _require_admin(db, actor, ip_address=ip_address)

        existing = VaccinationRepository.get_latest_vaccine_by_code(db, data.code)
        if existing is not None:
            raise ConflictDomainError(
                f"Já existe uma vacina registada com o código {data.code}. Crie uma nova versão em vez de duplicar."
            )

        entry = VaccineCatalog(
            code=data.code,
            version=1,
            name=data.name,
            short_description=data.short_description,
            expected_doses_count=data.expected_doses_count,
            interval_days_between_doses=data.interval_days_between_doses,
            validation_status="DEMO_ACADEMICO",
            is_active=True,
            created_by_user_id=actor.id,
            updated_by_user_id=actor.id,
        )
        VaccinationRepository.create_vaccine(db, entry)

        AuditService.record_event(
            db,
            action="VACCINE_CATALOG_CREATED",
            entity_type="VaccineCatalog",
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
        vaccine_id: int,
        data: VaccineCatalogVersionInput,
        ip_address: str | None = None,
    ) -> VaccineCatalog:
        """Cria nova versão preservando integralmente a versão anterior e sem promover estado clínico."""
        _require_admin(db, actor, entity_id=vaccine_id, ip_address=ip_address)

        current = VaccinationRepository.get_vaccine_by_id(db, vaccine_id)
        if current is None:
            raise NotFoundDomainError("Entrada de catálogo vacinal não encontrada.")

        latest = VaccinationRepository.get_latest_vaccine_by_code(db, current.code)
        next_version = (latest.version if latest else current.version) + 1

        # Desactiva a versão anterior sem apagar nem alterar registos históricos
        current.is_active = False
        current.updated_by_user_id = actor.id

        # A edição administrativa nunca promove DEMO_ACADEMICO para VALIDADO_CLINICAMENTE
        new_entry = VaccineCatalog(
            code=current.code,
            version=next_version,
            name=data.name,
            short_description=data.short_description,
            expected_doses_count=data.expected_doses_count,
            interval_days_between_doses=data.interval_days_between_doses,
            validation_status="DEMO_ACADEMICO",
            is_active=True,
            previous_version_id=current.id,
            created_by_user_id=actor.id,
            updated_by_user_id=actor.id,
        )
        VaccinationRepository.create_vaccine(db, new_entry)

        AuditService.record_event(
            db,
            action="VACCINE_CATALOG_VERSION_CREATED",
            entity_type="VaccineCatalog",
            entity_id=new_entry.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={
                "code": new_entry.code,
                "previous_version_id": current.id,
                "new_version": new_entry.version,
                "validation_status": new_entry.validation_status,
            },
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(new_entry)
        return new_entry

    @staticmethod
    def set_active_status(
        db: Session,
        *,
        actor: User,
        vaccine_id: int,
        is_active: bool,
        ip_address: str | None = None,
    ) -> VaccineCatalog:
        _require_admin(db, actor, entity_id=vaccine_id, ip_address=ip_address)

        entry = VaccinationRepository.get_vaccine_by_id(db, vaccine_id)
        if entry is None:
            raise NotFoundDomainError("Entrada de catálogo vacinal não encontrada.")

        entry.is_active = is_active
        entry.updated_by_user_id = actor.id

        AuditService.record_event(
            db,
            action="VACCINE_CATALOG_STATUS_UPDATED",
            entity_type="VaccineCatalog",
            entity_id=entry.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={"code": entry.code, "version": entry.version, "is_active": is_active},
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(entry)
        return entry
