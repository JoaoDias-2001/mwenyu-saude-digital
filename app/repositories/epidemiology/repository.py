from datetime import date, datetime, time, timezone

from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.models.epidemiology import (
    EpidemiologyAccessGrant,
    EpidemiologyCondition,
    EpidemiologyOccurrence,
)
from app.models.health_unit import HealthUnit
from app.models.triage import TriageResult, TriageSession
from app.models.user import PatientProfile, User
from app.models.vaccination import VaccinationRecord
from app.services.appointments.timezone_utils import luanda_day_bounds_utc


def compute_age_group(dob: date | None, ref_date: date) -> str:
    """Agrupa data de nascimento em faixas etárias provisórias (PV-03 pendente)."""
    if dob is None or dob > ref_date:
        return "NAO_INFORMADO"
    age = ref_date.year - dob.year - ((ref_date.month, ref_date.day) < (dob.month, dob.day))
    if age < 0:
        return "NAO_INFORMADO"
    if age <= 4:
        return "0_4"
    if age <= 14:
        return "5_14"
    if age <= 24:
        return "15_24"
    if age <= 44:
        return "25_44"
    if age <= 64:
        return "45_64"
    return "65_PLUS"


class EpidemiologyRepository:
    """Consultas SQL parametrizadas e agregações de vigilância epidemiológica (CP07)."""

    # --- Grants de Acesso Epidemiológico (RBAC explícito) ---

    @staticmethod
    def get_access_grant_for_user(db: Session, user_id: int) -> EpidemiologyAccessGrant | None:
        stmt = (
            select(EpidemiologyAccessGrant)
            .options(joinedload(EpidemiologyAccessGrant.user))
            .where(EpidemiologyAccessGrant.user_id == user_id)
        )
        return db.scalar(stmt)

    @staticmethod
    def list_access_grants(db: Session) -> list[EpidemiologyAccessGrant]:
        stmt = (
            select(EpidemiologyAccessGrant)
            .options(
                joinedload(EpidemiologyAccessGrant.user),
                joinedload(EpidemiologyAccessGrant.granted_by),
            )
            .order_by(desc(EpidemiologyAccessGrant.is_active), desc(EpidemiologyAccessGrant.updated_at))
        )
        return list(db.scalars(stmt).all())

    @staticmethod
    def list_eligible_users_for_grants(db: Session) -> list[User]:
        """Apenas ADMIN ou PROFESSIONAL verificado podem receber autorização epidemiológica."""
        from app.models.user import ProfessionalProfile

        stmt = (
            select(User)
            .outerjoin(User.professional_profile)
            .options(joinedload(User.professional_profile))
            .where(
                User.is_active.is_(True),
                or_(
                    User.role == "ADMIN",
                    (User.role == "PROFESSIONAL") & (ProfessionalProfile.is_verified.is_(True)),
                ),
            )
            .order_by(asc(User.role), asc(User.full_name))
        )
        return list(db.scalars(stmt).unique().all())

    # --- Taxonomia Epidemiológica ---

    @staticmethod
    def create_condition(db: Session, entry: EpidemiologyCondition) -> EpidemiologyCondition:
        db.add(entry)
        db.flush()
        return entry

    @staticmethod
    def get_condition_by_id(db: Session, condition_id: int) -> EpidemiologyCondition | None:
        stmt = (
            select(EpidemiologyCondition)
            .options(
                joinedload(EpidemiologyCondition.created_by),
                joinedload(EpidemiologyCondition.updated_by),
            )
            .where(EpidemiologyCondition.id == condition_id)
        )
        return db.scalar(stmt)

    @staticmethod
    def get_latest_condition_by_code(db: Session, code: str) -> EpidemiologyCondition | None:
        stmt = (
            select(EpidemiologyCondition)
            .where(EpidemiologyCondition.code == code.strip().upper())
            .order_by(desc(EpidemiologyCondition.version))
            .limit(1)
        )
        return db.scalar(stmt)

    @staticmethod
    def list_conditions(
        db: Session,
        *,
        only_active: bool = True,
    ) -> list[EpidemiologyCondition]:
        stmt = select(EpidemiologyCondition)
        if only_active:
            stmt = stmt.where(EpidemiologyCondition.is_active.is_(True))
        stmt = stmt.order_by(asc(EpidemiologyCondition.code), desc(EpidemiologyCondition.version))
        return list(db.scalars(stmt).all())

    @staticmethod
    def list_condition_versions(db: Session, code: str) -> list[EpidemiologyCondition]:
        stmt = (
            select(EpidemiologyCondition)
            .where(EpidemiologyCondition.code == code.strip().upper())
            .order_by(desc(EpidemiologyCondition.version))
        )
        return list(db.scalars(stmt).all())

    # --- Ocorrências Desidentificadas (SUSPECT / CONFIRMED) ---

    @staticmethod
    def create_occurrence(db: Session, occ: EpidemiologyOccurrence) -> EpidemiologyOccurrence:
        db.add(occ)
        db.flush()
        return occ

    @staticmethod
    def get_occurrence_by_code(db: Session, code: str) -> EpidemiologyOccurrence | None:
        stmt = select(EpidemiologyOccurrence).where(EpidemiologyOccurrence.occurrence_code == code)
        return db.scalar(stmt)

    @staticmethod
    def get_occurrence_by_client_operation_id(
        db: Session,
        client_operation_id: str,
    ) -> EpidemiologyOccurrence | None:
        stmt = select(EpidemiologyOccurrence).where(
            EpidemiologyOccurrence.client_operation_id == client_operation_id
        )
        return db.scalar(stmt)

    @staticmethod
    def list_distinct_provinces(db: Session) -> list[str]:
        provs: set[str] = set()
        for model_col in (
            HealthUnit.province,
            PatientProfile.province,
            EpidemiologyOccurrence.province,
        ):
            rows = db.scalars(select(model_col).distinct()).all()
            provs.update(val for val in rows if val)
        return sorted(provs)

    # --- Consultas Agregadas / Desidentificadas para Epidemiologia ---

    @staticmethod
    def fetch_occurrence_aggregates(
        db: Session,
        *,
        date_from: date,
        date_to: date,
        province: str | None = None,
        municipality: str | None = None,
        commune: str | None = None,
        condition_code: str | None = None,
        origin: str | None = None,
        age_group: str | None = None,
    ) -> list[dict]:
        """Executa GROUP BY directamente no SQLite sobre ocorrências SUSPECT/CONFIRMED."""
        if origin == "TRIAGE":
            return []

        stmt = (
            select(
                EpidemiologyOccurrence.classification_origin,
                EpidemiologyOccurrence.condition_code_snapshot,
                EpidemiologyOccurrence.condition_name_snapshot,
                EpidemiologyOccurrence.condition_validation_status_snapshot,
                EpidemiologyOccurrence.event_date,
                EpidemiologyOccurrence.province,
                EpidemiologyOccurrence.municipality,
                EpidemiologyOccurrence.commune,
                EpidemiologyOccurrence.age_group,
                func.count(EpidemiologyOccurrence.id).label("cnt"),
            )
            .where(
                EpidemiologyOccurrence.event_date >= date_from,
                EpidemiologyOccurrence.event_date <= date_to,
            )
            .group_by(
                EpidemiologyOccurrence.classification_origin,
                EpidemiologyOccurrence.condition_code_snapshot,
                EpidemiologyOccurrence.condition_name_snapshot,
                EpidemiologyOccurrence.condition_validation_status_snapshot,
                EpidemiologyOccurrence.event_date,
                EpidemiologyOccurrence.province,
                EpidemiologyOccurrence.municipality,
                EpidemiologyOccurrence.commune,
                EpidemiologyOccurrence.age_group,
            )
        )
        if province:
            stmt = stmt.where(EpidemiologyOccurrence.province == province)
        if municipality:
            stmt = stmt.where(EpidemiologyOccurrence.municipality == municipality)
        if commune:
            stmt = stmt.where(EpidemiologyOccurrence.commune == commune)
        if condition_code:
            stmt = stmt.where(EpidemiologyOccurrence.condition_code_snapshot == condition_code)
        if origin in ("SUSPECT", "CONFIRMED"):
            stmt = stmt.where(EpidemiologyOccurrence.classification_origin == origin)
        if age_group:
            stmt = stmt.where(EpidemiologyOccurrence.age_group == age_group)

        rows = db.execute(stmt).all()
        return [
            {
                "origin": r.classification_origin,
                "condition_code": r.condition_code_snapshot,
                "condition_name": r.condition_name_snapshot,
                "validation_status": r.condition_validation_status_snapshot,
                "event_date": r.event_date,
                "province": r.province,
                "municipality": r.municipality,
                "commune": r.commune or "Não informada",
                "age_group": r.age_group,
                "count": int(r.cnt),
            }
            for r in rows
        ]

    @staticmethod
    def fetch_triage_minimal_facts(
        db: Session,
        *,
        date_from: date,
        date_to: date,
        province: str | None = None,
        municipality: str | None = None,
        commune: str | None = None,
        origin: str | None = None,
    ) -> list[dict]:
        """Lê apenas atributos desidentificados de triagens elegíveis (origem estritamente TRIAGE)."""
        if origin in ("SUSPECT", "CONFIRMED"):
            return []

        start_utc, _ = luanda_day_bounds_utc(date_from)
        _, end_utc = luanda_day_bounds_utc(date_to)

        stmt = (
            select(
                TriageSession.chief_complaint,
                TriageSession.created_at,
                PatientProfile.date_of_birth,
                PatientProfile.province,
                PatientProfile.municipality,
                PatientProfile.commune,
                TriageResult.rule_snapshot_version,
            )
            .join(PatientProfile, TriageSession.patient_id == PatientProfile.id)
            .outerjoin(TriageResult, TriageResult.triage_session_id == TriageSession.id)
            .where(
                TriageSession.status.in_(("COMPLETED", "REVIEWED")),
                TriageSession.created_at >= start_utc,
                TriageSession.created_at < end_utc,
            )
        )
        if province:
            stmt = stmt.where(PatientProfile.province == province)
        if municipality:
            stmt = stmt.where(PatientProfile.municipality == municipality)
        if commune:
            stmt = stmt.where(PatientProfile.commune == commune)

        rows = db.execute(stmt).all()
        facts = []
        for r in rows:
            ev_dt = r.created_at
            ev_date = ev_dt.date() if isinstance(ev_dt, datetime) else date_from
            facts.append(
                {
                    "chief_complaint": r.chief_complaint,
                    "event_date": ev_date,
                    "age_group": compute_age_group(r.date_of_birth, ev_date),
                    "province": r.province or "Não informada",
                    "municipality": r.municipality or "Não informado",
                    "commune": r.commune or "Não informada",
                    "is_demo_academic": (r.rule_snapshot_version is None or "DEMO_ACADEMICO" in str(r.rule_snapshot_version)),
                }
            )
        return facts

    @staticmethod
    def fetch_vaccination_aggregates(
        db: Session,
        *,
        date_from: date,
        date_to: date,
        province: str | None = None,
        municipality: str | None = None,
        commune: str | None = None,
    ) -> list[dict]:
        """Agrega doses de vacinação no SQLite separando estritamente origem/estado de verificação."""
        stmt = (
            select(
                VaccinationRecord.record_source,
                VaccinationRecord.verification_status,
                VaccinationRecord.vaccine_code_snapshot,
                VaccinationRecord.vaccine_name_snapshot,
                VaccinationRecord.is_demo_academic,
                func.count(VaccinationRecord.id).label("cnt"),
            )
            .join(PatientProfile, VaccinationRecord.patient_id == PatientProfile.id)
            .where(
                VaccinationRecord.administered_date >= date_from,
                VaccinationRecord.administered_date <= date_to,
            )
            .group_by(
                VaccinationRecord.record_source,
                VaccinationRecord.verification_status,
                VaccinationRecord.vaccine_code_snapshot,
                VaccinationRecord.vaccine_name_snapshot,
                VaccinationRecord.is_demo_academic,
            )
        )
        if province:
            stmt = stmt.where(PatientProfile.province == province)
        if municipality:
            stmt = stmt.where(PatientProfile.municipality == municipality)
        if commune:
            stmt = stmt.where(PatientProfile.commune == commune)

        rows = db.execute(stmt).all()
        return [
            {
                "record_source": r.record_source,
                "verification_status": r.verification_status,
                "vaccine_code": r.vaccine_code_snapshot,
                "vaccine_name": r.vaccine_name_snapshot,
                "is_demo_academic": bool(r.is_demo_academic),
                "count": int(r.cnt),
            }
            for r in rows
        ]
