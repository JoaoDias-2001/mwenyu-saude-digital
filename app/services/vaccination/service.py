from dataclasses import dataclass
from datetime import date, datetime, timedelta
import json
import secrets

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.base import utc_now
from app.models.user import PatientProfile, ProfessionalProfile, User
from app.models.vaccination import (
    VaccinationRecord,
    VaccinationRecordCorrection,
    VaccineCatalog,
)
from app.repositories.health_unit_repository import HealthUnitRepository
from app.repositories.user_repository import UserRepository
from app.repositories.vaccination_repository import VaccinationRepository
from app.schemas.vaccination import (
    PatientDeclaredVaccinationInput,
    VaccinationRecordCorrectionInput,
    VaccinationRecordCreateInput,
)
from app.services.appointments.timezone_utils import to_luanda
from app.services.audit_service import AuditService
from app.services.exceptions import (
    ConflictDomainError,
    NotFoundDomainError,
    PermissionDomainError,
    ValidationDomainError,
)


@dataclass(frozen=True)
class VaccinationWalletSummary:
    patient: PatientProfile
    records: list[VaccinationRecord]
    confirmed_count: int
    corrected_count: int
    declared_count: int
    upcoming_records: list[VaccinationRecord]
    last_updated_at: datetime | None
    has_demo_records: bool
    has_unvalidated_schedule: bool


def _today_luanda() -> date:
    return to_luanda(utc_now()).date()


def _generate_unique_record_code(db: Session) -> str:
    for _ in range(20):
        candidate = f"MW-VAC-{secrets.token_hex(3).upper()}"
        if VaccinationRepository.get_record_by_code(db, candidate) is None:
            return candidate
    raise ConflictDomainError("Não foi possível gerar código único para o registo vacinal.")


def _require_verified_professional(
    db: Session,
    actor: User,
    *,
    entity_type: str,
    entity_id: int | None = None,
    ip_address: str | None = None,
) -> ProfessionalProfile:
    if (
        actor.is_active
        and actor.role == "PROFESSIONAL"
        and actor.professional_profile is not None
        and actor.professional_profile.is_verified
    ):
        return actor.professional_profile

    AuditService.record_event(
        db,
        action="ACCESS_DENIED",
        entity_type=entity_type,
        entity_id=entity_id,
        outcome="DENIED",
        actor_user_id=actor.id,
        actor_role=actor.role,
        ip_address=ip_address,
        commit=True,
    )
    raise PermissionDomainError(
        "Operação permitida apenas a profissionais de saúde autenticados e verificados."
    )


def _compute_next_due_date(
    *,
    vaccine: VaccineCatalog,
    dose_number: int,
    administered_date: date,
    manual_next_due_date: date | None = None,
    manual_justification: str | None = None,
    demo_mode: bool | None = None,
) -> tuple[date | None, str, str | None]:
    """Calcula next_due_date respeitando rigorosamente PV-02 / Fase 8 (nunca inventa datas)."""
    is_demo = settings.demo_academic_mode if demo_mode is None else demo_mode

    if manual_next_due_date is not None:
        return manual_next_due_date, "MANUAL_OVERRIDE", manual_justification

    if (
        vaccine.expected_doses_count is not None
        and vaccine.interval_days_between_doses is not None
        and dose_number < vaccine.expected_doses_count
    ):
        if vaccine.validation_status == "VALIDADO_CLINICAMENTE":
            return (
                administered_date + timedelta(days=vaccine.interval_days_between_doses),
                "VALIDATED_RULE",
                None,
            )
        if is_demo and vaccine.validation_status == "DEMO_ACADEMICO":
            return (
                administered_date + timedelta(days=vaccine.interval_days_between_doses),
                "DEMO_RULE",
                None,
            )

    return None, "NONE", None


def _collect_schedule_informational_warnings(
    *,
    vaccine: VaccineCatalog,
    dose_number: int,
    administered_date: date,
    existing_same_vaccine: list[VaccinationRecord],
) -> list[str]:
    """Gera alertas meramente informativos sem bloquear o registo por regras demonstrativas."""
    warnings: list[str] = []
    if vaccine.expected_doses_count is not None and dose_number > vaccine.expected_doses_count:
        warnings.append(
            f"Aviso informativo: a dose {dose_number} excede as {vaccine.expected_doses_count} doses "
            f"configuradas na entrada {vaccine.code} (v{vaccine.version})."
        )
    if vaccine.interval_days_between_doses is not None and existing_same_vaccine:
        prev_dates = [
            rec.administered_date
            for rec in existing_same_vaccine
            if rec.administered_date <= administered_date
        ]
        if prev_dates:
            latest_prev = max(prev_dates)
            delta_days = (administered_date - latest_prev).days
            if delta_days < vaccine.interval_days_between_doses:
                warnings.append(
                    f"Aviso informativo: intervalo de {delta_days} dias desde a dose anterior "
                    f"(referência configurada: {vaccine.interval_days_between_doses} dias; "
                    f"estado: {vaccine.validation_status})."
                )
    return warnings


class VaccinationService:
    """Serviço de domínio para registo, correcção e consulta da carteira vacinal (CP06)."""

    @staticmethod
    def list_authorized_patients(
        db: Session,
        *,
        actor: User,
        search: str | None = None,
        ip_address: str | None = None,
    ) -> list[PatientProfile]:
        prof = _require_verified_professional(
            db,
            actor,
            entity_type="PatientProfile",
            ip_address=ip_address,
        )
        return VaccinationRepository.list_authorized_patients_for_professional(
            db,
            professional=prof,
            search=search,
        )

    @staticmethod
    def record_professional_dose(
        db: Session,
        *,
        actor: User,
        data: VaccinationRecordCreateInput,
        ip_address: str | None = None,
        today_luanda: date | None = None,
        demo_mode: bool | None = None,
    ) -> tuple[VaccinationRecord, list[str]]:
        """Regista uma dose oficialmente confirmada por Profissional verificado (CT-VAC-02 / CT-VAC-05)."""
        prof = _require_verified_professional(
            db,
            actor,
            entity_type="VaccinationRecord",
            ip_address=ip_address,
        )

        if data.client_operation_id:
            existing_op = VaccinationRepository.get_record_by_client_operation_id(
                db, data.client_operation_id
            )
            if existing_op is not None:
                if existing_op.recorded_by_professional_id != prof.id:
                    raise ConflictDomainError("Identificador de operação já utilizado.")
                return existing_op, []

        patient = UserRepository.get_patient_by_id(db, data.patient_id)
        if patient is None or patient.user is None or not patient.user.is_active:
            raise NotFoundDomainError("Paciente não encontrado ou inactivo.")

        if not VaccinationRepository.has_care_relationship(db, professional=prof, patient=patient):
            AuditService.record_event(
                db,
                action="IDOR_ACCESS_DENIED",
                entity_type="PatientProfile",
                entity_id=patient.id,
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={"operation": "record_vaccination"},
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError(
                "Sem relação assistencial autorizada para registar vacinação neste paciente."
            )

        vaccine = VaccinationRepository.get_vaccine_by_id(db, data.vaccine_id)
        if vaccine is None:
            raise NotFoundDomainError("Vacina não encontrada no catálogo.")
        if not vaccine.is_active:
            raise ValidationDomainError(
                "Não é possível registar novas doses com uma entrada de catálogo desactivada."
            )

        is_demo = settings.demo_academic_mode if demo_mode is None else demo_mode
        if not is_demo and vaccine.validation_status != "VALIDADO_CLINICAMENTE":
            raise ValidationDomainError(
                "No modo operacional, apenas vacinas clinicamente validadas podem ser administradas."
            )

        today = today_luanda or _today_luanda()
        if data.administered_date > today:
            raise ValidationDomainError(
                "A data de administração não pode ser posterior à data actual."
            )
        if data.administered_date < patient.date_of_birth:
            raise ValidationDomainError(
                "A data de administração não pode ser anterior à data de nascimento do paciente."
            )

        unit_id = data.health_unit_id if data.health_unit_id is not None else prof.health_unit_id
        if unit_id is not None:
            unit = HealthUnitRepository.get_by_id(db, unit_id)
            if unit is None or not unit.is_active:
                raise ValidationDomainError("Unidade sanitária inválida ou inactiva.")

        duplicate = VaccinationRepository.find_duplicate_record(
            db,
            patient_id=patient.id,
            vaccine_code=vaccine.code,
            dose_number=data.dose_number,
            administered_date=data.administered_date,
            record_source="PROFESSIONAL_CONFIRMED",
        )
        if duplicate is not None:
            raise ConflictDomainError(
                "Já existe um registo confirmado idêntico para este paciente, vacina, dose e data."
            )

        existing_same = VaccinationRepository.list_records_for_patient(
            db, patient.id, vaccine_code=vaccine.code
        )
        warnings = _collect_schedule_informational_warnings(
            vaccine=vaccine,
            dose_number=data.dose_number,
            administered_date=data.administered_date,
            existing_same_vaccine=existing_same,
        )

        next_due, next_due_source, next_due_just = _compute_next_due_date(
            vaccine=vaccine,
            dose_number=data.dose_number,
            administered_date=data.administered_date,
            manual_next_due_date=data.manual_next_due_date,
            manual_justification=data.next_due_date_justification,
            demo_mode=is_demo,
        )

        record = VaccinationRecord(
            record_code=_generate_unique_record_code(db),
            client_operation_id=data.client_operation_id,
            patient_id=patient.id,
            vaccine_id=vaccine.id,
            vaccine_code_snapshot=vaccine.code,
            vaccine_name_snapshot=vaccine.name,
            vaccine_version_snapshot=vaccine.version,
            vaccine_validation_status_snapshot=vaccine.validation_status,
            dose_number=data.dose_number,
            dose_label=data.dose_label or f"{data.dose_number}.ª Dose",
            administered_date=data.administered_date,
            batch_number=data.batch_number,
            health_unit_id=unit_id,
            recorded_by_professional_id=prof.id,
            record_source="PROFESSIONAL_CONFIRMED",
            verification_status="CONFIRMED",
            next_due_date=next_due,
            next_due_date_source=next_due_source,
            next_due_date_justification=next_due_just,
            notes=data.notes,
            is_demo_academic=(vaccine.validation_status != "VALIDADO_CLINICAMENTE"),
        )

        try:
            VaccinationRepository.create_record(db, record)
            AuditService.record_event(
                db,
                action="VACCINATION_RECORD_CREATED",
                entity_type="VaccinationRecord",
                entity_id=record.id,
                outcome="SUCCESS",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={
                    "record_code": record.record_code,
                    "patient_id": patient.id,
                    "vaccine_code": vaccine.code,
                    "vaccine_version": vaccine.version,
                    "dose_number": record.dose_number,
                    "next_due_date_source": record.next_due_date_source,
                },
                ip_address=ip_address,
            )
            db.commit()
        except Exception:
            db.rollback()
            raise

        db.refresh(record)
        return record, warnings

    @staticmethod
    def record_patient_declaration(
        db: Session,
        *,
        actor: User,
        data: PatientDeclaredVaccinationInput,
        ip_address: str | None = None,
        today_luanda: date | None = None,
    ) -> VaccinationRecord:
        """Permite ao paciente declarar uma dose anterior, estritamente separada das doses confirmadas."""
        if actor.role != "PATIENT" or not actor.is_active or actor.patient_profile is None:
            raise PermissionDomainError("Apenas pacientes autenticados podem registar declarações próprias.")

        patient = actor.patient_profile
        vaccine = VaccinationRepository.get_vaccine_by_id(db, data.vaccine_id)
        if vaccine is None or not vaccine.is_active:
            raise ValidationDomainError("Vacina seleccionada inválida ou inactiva.")

        today = today_luanda or _today_luanda()
        if data.administered_date > today or data.administered_date < patient.date_of_birth:
            raise ValidationDomainError("Data de administração inválida.")

        duplicate = VaccinationRepository.find_duplicate_record(
            db,
            patient_id=patient.id,
            vaccine_code=vaccine.code,
            dose_number=data.dose_number,
            administered_date=data.administered_date,
            record_source="PATIENT_DECLARED",
        )
        if duplicate is not None:
            raise ConflictDomainError("Já declarou esta dose para a mesma vacina e data.")

        record = VaccinationRecord(
            record_code=_generate_unique_record_code(db),
            client_operation_id=data.client_operation_id,
            patient_id=patient.id,
            vaccine_id=vaccine.id,
            vaccine_code_snapshot=vaccine.code,
            vaccine_name_snapshot=vaccine.name,
            vaccine_version_snapshot=vaccine.version,
            vaccine_validation_status_snapshot=vaccine.validation_status,
            dose_number=data.dose_number,
            dose_label=data.dose_label or f"{data.dose_number}.ª Dose (Declarada)",
            administered_date=data.administered_date,
            batch_number=None,
            health_unit_id=None,
            recorded_by_professional_id=None,
            record_source="PATIENT_DECLARED",
            verification_status="DECLARED_UNVERIFIED",
            next_due_date=None,
            next_due_date_source="NONE",
            next_due_date_justification=None,
            notes=data.notes,
            is_demo_academic=(vaccine.validation_status != "VALIDADO_CLINICAMENTE"),
        )
        try:
            VaccinationRepository.create_record(db, record)
            AuditService.record_event(
                db,
                action="VACCINATION_DECLARATION_CREATED",
                entity_type="VaccinationRecord",
                entity_id=record.id,
                outcome="SUCCESS",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={
                    "record_code": record.record_code,
                    "vaccine_code": vaccine.code,
                    "dose_number": record.dose_number,
                },
                ip_address=ip_address,
            )
            db.commit()
        except Exception:
            db.rollback()
            raise

        db.refresh(record)
        return record

    @staticmethod
    def correct_record(
        db: Session,
        *,
        actor: User,
        record_id: int,
        data: VaccinationRecordCorrectionInput,
        ip_address: str | None = None,
        today_luanda: date | None = None,
    ) -> VaccinationRecord:
        """Corrige um registo confirmado preservando histórico imutável de valores anteriores e motivo."""
        prof = _require_verified_professional(
            db,
            actor,
            entity_type="VaccinationRecord",
            entity_id=record_id,
            ip_address=ip_address,
        )

        record = VaccinationRepository.get_record_by_id(db, record_id)
        if record is None:
            raise NotFoundDomainError("Registo vacinal não encontrado.")

        if not VaccinationRepository.has_care_relationship(
            db, professional=prof, patient=record.patient
        ):
            AuditService.record_event(
                db,
                action="IDOR_ACCESS_DENIED",
                entity_type="VaccinationRecord",
                entity_id=record.id,
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError("Sem autorização para corrigir registos deste paciente.")

        if record.record_source != "PROFESSIONAL_CONFIRMED":
            raise ValidationDomainError(
                "Apenas registos confirmados por profissionais podem ser alvo de correcção oficial."
            )

        today = today_luanda or _today_luanda()
        if data.administered_date > today or data.administered_date < record.patient.date_of_birth:
            raise ValidationDomainError("Data de administração inválida.")

        previous_snapshot = {
            "dose_number": record.dose_number,
            "dose_label": record.dose_label,
            "administered_date": record.administered_date.isoformat(),
            "batch_number": record.batch_number,
            "next_due_date": record.next_due_date.isoformat() if record.next_due_date else None,
            "next_due_date_source": record.next_due_date_source,
            "next_due_date_justification": record.next_due_date_justification,
            "notes": record.notes,
        }

        if data.manual_next_due_date is not None:
            new_next_due = data.manual_next_due_date
            new_next_source = "MANUAL_OVERRIDE"
            new_next_just = data.next_due_date_justification
        else:
            new_next_due = record.next_due_date
            new_next_source = record.next_due_date_source
            new_next_just = record.next_due_date_justification

        new_snapshot = {
            "dose_number": data.dose_number,
            "dose_label": data.dose_label or f"{data.dose_number}.ª Dose",
            "administered_date": data.administered_date.isoformat(),
            "batch_number": data.batch_number,
            "next_due_date": new_next_due.isoformat() if new_next_due else None,
            "next_due_date_source": new_next_source,
            "next_due_date_justification": new_next_just,
            "notes": data.notes,
        }

        now = utc_now()
        try:
            correction = VaccinationRecordCorrection(
                vaccination_record_id=record.id,
                corrected_by_professional_id=prof.id,
                previous_values_json=json.dumps(previous_snapshot, ensure_ascii=False),
                new_values_json=json.dumps(new_snapshot, ensure_ascii=False),
                reason=data.reason,
            )
            VaccinationRepository.create_correction(db, correction)

            record.dose_number = data.dose_number
            record.dose_label = data.dose_label or f"{data.dose_number}.ª Dose"
            record.administered_date = data.administered_date
            record.batch_number = data.batch_number
            record.next_due_date = new_next_due
            record.next_due_date_source = new_next_source
            record.next_due_date_justification = new_next_just
            record.notes = data.notes
            record.verification_status = "CORRECTED"
            record.corrected_at = now
            record.corrected_by_professional_id = prof.id
            record.correction_reason = data.reason

            AuditService.record_event(
                db,
                action="VACCINATION_RECORD_CORRECTED",
                entity_type="VaccinationRecord",
                entity_id=record.id,
                outcome="SUCCESS",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={
                    "record_code": record.record_code,
                    "correction_id": correction.id,
                    "patient_id": record.patient_id,
                },
                ip_address=ip_address,
            )
            db.commit()
        except Exception:
            db.rollback()
            raise

        db.refresh(record)
        return record

    @staticmethod
    def build_wallet_summary(patient: PatientProfile, records: list[VaccinationRecord]) -> VaccinationWalletSummary:
        confirmed_count = sum(1 for r in records if r.verification_status == "CONFIRMED")
        corrected_count = sum(1 for r in records if r.verification_status == "CORRECTED")
        declared_count = sum(1 for r in records if r.verification_status == "DECLARED_UNVERIFIED")
        upcoming_records = sorted(
            [r for r in records if r.next_due_date is not None],
            key=lambda r: r.next_due_date,
        )
        timestamps = [r.updated_at for r in records if r.updated_at is not None]
        last_updated = max(timestamps) if timestamps else None
        has_demo = any(r.is_demo_academic for r in records)
        has_unvalidated = any(
            r.vaccine_validation_status_snapshot != "VALIDADO_CLINICAMENTE" for r in records
        )
        return VaccinationWalletSummary(
            patient=patient,
            records=records,
            confirmed_count=confirmed_count,
            corrected_count=corrected_count,
            declared_count=declared_count,
            upcoming_records=upcoming_records,
            last_updated_at=last_updated,
            has_demo_records=has_demo,
            has_unvalidated_schedule=has_unvalidated,
        )

    @classmethod
    def get_patient_wallet(
        cls,
        db: Session,
        *,
        actor: User,
        target_patient_id: int | None = None,
        ip_address: str | None = None,
    ) -> VaccinationWalletSummary:
        """Consulta carteira vacinal com isolamento rigoroso por perfil e relação assistencial."""
        if not actor.is_active:
            raise PermissionDomainError("Conta inactiva.")

        if actor.role == "PATIENT":
            if actor.patient_profile is None:
                raise PermissionDomainError("Perfil de paciente não encontrado.")
            resolved_id = target_patient_id if target_patient_id is not None else actor.patient_profile.id
            if resolved_id != actor.patient_profile.id:
                AuditService.record_event(
                    db,
                    action="IDOR_ACCESS_DENIED",
                    entity_type="VaccinationWallet",
                    entity_id=resolved_id,
                    outcome="DENIED",
                    actor_user_id=actor.id,
                    actor_role=actor.role,
                    ip_address=ip_address,
                    commit=True,
                )
                raise PermissionDomainError("Não tem permissão para consultar a carteira de outro paciente.")
            patient = UserRepository.get_patient_by_id(db, resolved_id)
            if patient is None:
                raise NotFoundDomainError("Paciente não encontrado.")
            records = VaccinationRepository.list_records_for_patient(db, patient.id)
            return cls.build_wallet_summary(patient, records)

        if actor.role == "PROFESSIONAL":
            prof = _require_verified_professional(
                db,
                actor,
                entity_type="VaccinationWallet",
                entity_id=target_patient_id,
                ip_address=ip_address,
            )
            if target_patient_id is None:
                raise ValidationDomainError("Indique o paciente a consultar.")
            patient = UserRepository.get_patient_by_id(db, target_patient_id)
            if patient is None:
                raise NotFoundDomainError("Paciente não encontrado.")
            if not VaccinationRepository.has_care_relationship(
                db, professional=prof, patient=patient
            ):
                AuditService.record_event(
                    db,
                    action="IDOR_ACCESS_DENIED",
                    entity_type="VaccinationWallet",
                    entity_id=patient.id,
                    outcome="DENIED",
                    actor_user_id=actor.id,
                    actor_role=actor.role,
                    ip_address=ip_address,
                    commit=True,
                )
                raise PermissionDomainError(
                    "Sem relação assistencial autorizada para consultar a carteira deste paciente."
                )
            records = VaccinationRepository.list_records_for_patient(db, patient.id)
            AuditService.record_event(
                db,
                action="VACCINATION_WALLET_VIEWED",
                entity_type="PatientProfile",
                entity_id=patient.id,
                outcome="SUCCESS",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={"records_count": len(records)},
                ip_address=ip_address,
                commit=True,
            )
            return cls.build_wallet_summary(patient, records)

        # ADMIN e outros perfis não têm acesso automático ao histórico vacinal individual
        AuditService.record_event(
            db,
            action="ACCESS_DENIED",
            entity_type="VaccinationWallet",
            entity_id=target_patient_id,
            outcome="DENIED",
            actor_user_id=actor.id,
            actor_role=actor.role,
            ip_address=ip_address,
            commit=True,
        )
        raise PermissionDomainError("Sem permissão para aceder ao histórico vacinal individual.")
