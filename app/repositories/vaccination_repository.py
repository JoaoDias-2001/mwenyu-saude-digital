from datetime import date, datetime

from sqlalchemy import asc, desc, or_, select, update
from sqlalchemy.orm import Session, joinedload

from app.models.appointment import Appointment
from app.models.user import PatientProfile, ProfessionalProfile
from app.models.vaccination import (
    QRAccessToken,
    VaccinationRecord,
    VaccinationRecordCorrection,
    VaccineCatalog,
)


class VaccinationRepository:
    """Repositório parametrizado para catálogo vacinal, doses, correcções e tokens QR (CP06)."""

    # --- Catálogo de Vacinas ---

    @staticmethod
    def create_vaccine(db: Session, entry: VaccineCatalog) -> VaccineCatalog:
        db.add(entry)
        db.flush()
        return entry

    @staticmethod
    def get_vaccine_by_id(db: Session, vaccine_id: int) -> VaccineCatalog | None:
        stmt = (
            select(VaccineCatalog)
            .options(
                joinedload(VaccineCatalog.created_by),
                joinedload(VaccineCatalog.updated_by),
                joinedload(VaccineCatalog.previous_version),
            )
            .where(VaccineCatalog.id == vaccine_id)
        )
        return db.scalar(stmt)

    @staticmethod
    def get_latest_vaccine_by_code(db: Session, code: str) -> VaccineCatalog | None:
        stmt = (
            select(VaccineCatalog)
            .where(VaccineCatalog.code == code.strip().upper())
            .order_by(desc(VaccineCatalog.version))
            .limit(1)
        )
        return db.scalar(stmt)

    @staticmethod
    def list_vaccine_versions(db: Session, code: str) -> list[VaccineCatalog]:
        stmt = (
            select(VaccineCatalog)
            .options(
                joinedload(VaccineCatalog.created_by),
                joinedload(VaccineCatalog.updated_by),
            )
            .where(VaccineCatalog.code == code.strip().upper())
            .order_by(desc(VaccineCatalog.version))
        )
        return list(db.scalars(stmt).all())

    @staticmethod
    def list_vaccines(
        db: Session,
        *,
        search: str | None = None,
        only_active: bool = True,
        limit: int = 200,
    ) -> list[VaccineCatalog]:
        stmt = select(VaccineCatalog).options(
            joinedload(VaccineCatalog.created_by),
            joinedload(VaccineCatalog.updated_by),
        )
        if only_active:
            stmt = stmt.where(VaccineCatalog.is_active.is_(True))
        if search and search.strip():
            pattern = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    VaccineCatalog.code.ilike(pattern),
                    VaccineCatalog.name.ilike(pattern),
                    VaccineCatalog.short_description.ilike(pattern),
                )
            )
        stmt = (
            stmt.order_by(
                asc(VaccineCatalog.code),
                desc(VaccineCatalog.version),
            )
            .limit(limit)
        )
        return list(db.scalars(stmt).unique().all())

    @staticmethod
    def has_records_for_vaccine(db: Session, vaccine_id: int) -> bool:
        stmt = select(VaccinationRecord.id).where(VaccinationRecord.vaccine_id == vaccine_id).limit(1)
        return db.scalar(stmt) is not None

    # --- Registos de Vacinação ---

    @staticmethod
    def create_record(db: Session, record: VaccinationRecord) -> VaccinationRecord:
        db.add(record)
        db.flush()
        return record

    @staticmethod
    def get_record_by_id(db: Session, record_id: int) -> VaccinationRecord | None:
        stmt = (
            select(VaccinationRecord)
            .options(
                joinedload(VaccinationRecord.patient).joinedload(PatientProfile.user),
                joinedload(VaccinationRecord.vaccine),
                joinedload(VaccinationRecord.health_unit),
                joinedload(VaccinationRecord.recorded_by_professional).joinedload(
                    ProfessionalProfile.user
                ),
                joinedload(VaccinationRecord.corrected_by_professional).joinedload(
                    ProfessionalProfile.user
                ),
                joinedload(VaccinationRecord.corrections).joinedload(
                    VaccinationRecordCorrection.corrected_by
                ).joinedload(ProfessionalProfile.user),
            )
            .where(VaccinationRecord.id == record_id)
        )
        return db.scalar(stmt)

    @staticmethod
    def get_record_by_code(db: Session, record_code: str) -> VaccinationRecord | None:
        stmt = select(VaccinationRecord).where(VaccinationRecord.record_code == record_code)
        return db.scalar(stmt)

    @staticmethod
    def get_record_by_client_operation_id(
        db: Session,
        client_operation_id: str,
    ) -> VaccinationRecord | None:
        stmt = select(VaccinationRecord).where(
            VaccinationRecord.client_operation_id == client_operation_id
        )
        return db.scalar(stmt)

    @staticmethod
    def list_records_for_patient(
        db: Session,
        patient_id: int,
        *,
        vaccine_code: str | None = None,
    ) -> list[VaccinationRecord]:
        stmt = (
            select(VaccinationRecord)
            .options(
                joinedload(VaccinationRecord.vaccine),
                joinedload(VaccinationRecord.health_unit),
                joinedload(VaccinationRecord.recorded_by_professional).joinedload(
                    ProfessionalProfile.user
                ),
                joinedload(VaccinationRecord.corrected_by_professional).joinedload(
                    ProfessionalProfile.user
                ),
                joinedload(VaccinationRecord.corrections),
            )
            .where(VaccinationRecord.patient_id == patient_id)
        )
        if vaccine_code:
            stmt = stmt.where(VaccinationRecord.vaccine_code_snapshot == vaccine_code.strip().upper())
        stmt = stmt.order_by(
            desc(VaccinationRecord.administered_date),
            desc(VaccinationRecord.id),
        )
        return list(db.scalars(stmt).unique().all())

    @staticmethod
    def find_duplicate_record(
        db: Session,
        *,
        patient_id: int,
        vaccine_code: str,
        dose_number: int,
        administered_date: date,
        record_source: str,
        exclude_record_id: int | None = None,
    ) -> VaccinationRecord | None:
        stmt = select(VaccinationRecord).where(
            VaccinationRecord.patient_id == patient_id,
            VaccinationRecord.vaccine_code_snapshot == vaccine_code.strip().upper(),
            VaccinationRecord.dose_number == dose_number,
            VaccinationRecord.administered_date == administered_date,
            VaccinationRecord.record_source == record_source,
        )
        if exclude_record_id is not None:
            stmt = stmt.where(VaccinationRecord.id != exclude_record_id)
        return db.scalar(stmt)

    # --- Correcções Imutáveis (Append-Only) ---

    @staticmethod
    def create_correction(
        db: Session,
        correction: VaccinationRecordCorrection,
    ) -> VaccinationRecordCorrection:
        db.add(correction)
        db.flush()
        return correction

    # --- Relação Assistencial Profissional -> Paciente ---

    @staticmethod
    def has_care_relationship(
        db: Session,
        *,
        professional: ProfessionalProfile,
        patient: PatientProfile,
    ) -> bool:
        """Verifica se existe vínculo assistencial autorizado (mesma unidade, consulta ou vacinação prévia)."""
        if (
            patient.default_health_unit_id is not None
            and patient.default_health_unit_id == professional.health_unit_id
        ):
            return True

        has_appointment = db.scalar(
            select(Appointment.id)
            .where(
                Appointment.professional_id == professional.id,
                Appointment.patient_id == patient.id,
            )
            .limit(1)
        )
        if has_appointment is not None:
            return True

        has_vac_record = db.scalar(
            select(VaccinationRecord.id)
            .where(
                VaccinationRecord.patient_id == patient.id,
                or_(
                    VaccinationRecord.recorded_by_professional_id == professional.id,
                    VaccinationRecord.health_unit_id == professional.health_unit_id,
                ),
            )
            .limit(1)
        )
        return has_vac_record is not None

    @staticmethod
    def list_authorized_patients_for_professional(
        db: Session,
        *,
        professional: ProfessionalProfile,
        search: str | None = None,
        limit: int = 100,
    ) -> list[PatientProfile]:
        from app.models.user import User

        apt_patient_ids = select(Appointment.patient_id).where(
            Appointment.professional_id == professional.id
        )
        vac_patient_ids = select(VaccinationRecord.patient_id).where(
            or_(
                VaccinationRecord.recorded_by_professional_id == professional.id,
                VaccinationRecord.health_unit_id == professional.health_unit_id,
            )
        )

        stmt = (
            select(PatientProfile)
            .join(PatientProfile.user)
            .options(
                joinedload(PatientProfile.user),
                joinedload(PatientProfile.default_health_unit),
            )
            .where(
                User.is_active.is_(True),
                or_(
                    PatientProfile.default_health_unit_id == professional.health_unit_id,
                    PatientProfile.id.in_(apt_patient_ids),
                    PatientProfile.id.in_(vac_patient_ids),
                ),
            )
        )
        if search and search.strip():
            pattern = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    User.full_name.ilike(pattern),
                    PatientProfile.patient_code.ilike(pattern),
                )
            )
        stmt = stmt.order_by(asc(User.full_name)).limit(limit)
        return list(db.scalars(stmt).unique().all())

    # --- QRAccessToken (ADR-008) ---

    @staticmethod
    def create_qr_token(db: Session, token: QRAccessToken) -> QRAccessToken:
        db.add(token)
        db.flush()
        return token

    @staticmethod
    def get_qr_token_by_id(db: Session, token_id: int) -> QRAccessToken | None:
        stmt = (
            select(QRAccessToken)
            .options(
                joinedload(QRAccessToken.patient).joinedload(PatientProfile.user),
            )
            .where(QRAccessToken.id == token_id)
        )
        return db.scalar(stmt)

    @staticmethod
    def get_qr_token_by_hash(db: Session, token_hash: str) -> QRAccessToken | None:
        stmt = (
            select(QRAccessToken)
            .options(
                joinedload(QRAccessToken.patient).joinedload(PatientProfile.user),
            )
            .where(QRAccessToken.token_hash == token_hash)
        )
        return db.scalar(stmt)

    @staticmethod
    def list_qr_tokens_for_patient(
        db: Session,
        patient_id: int,
        *,
        limit: int = 20,
    ) -> list[QRAccessToken]:
        stmt = (
            select(QRAccessToken)
            .where(QRAccessToken.patient_id == patient_id)
            .order_by(desc(QRAccessToken.created_at), desc(QRAccessToken.id))
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    @staticmethod
    def revoke_active_tokens_for_patient(
        db: Session,
        *,
        patient_id: int,
        revoked_by_user_id: int,
        now: datetime,
    ) -> int:
        stmt = (
            update(QRAccessToken)
            .where(
                QRAccessToken.patient_id == patient_id,
                QRAccessToken.revoked_at.is_(None),
            )
            .values(
                revoked_at=now,
                revoked_by_user_id=revoked_by_user_id,
            )
        )
        result = db.execute(stmt)
        db.flush()
        return int(result.rowcount or 0)
