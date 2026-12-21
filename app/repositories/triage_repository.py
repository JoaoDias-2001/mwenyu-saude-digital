from __future__ import annotations

from sqlalchemy import case, desc, func, select, update
from sqlalchemy.orm import Session, joinedload

from app.models.triage import TriageAnswer, TriageResult, TriageRule, TriageSession
from app.models.user import PatientProfile, ProfessionalProfile


class TriageRepository:
    """Acesso a dados parametrizado para TriageRule, TriageSession, TriageAnswer e TriageResult."""

    # --- Regras Versionadas ---

    @staticmethod
    def create_rule(db: Session, rule: TriageRule) -> TriageRule:
        db.add(rule)
        db.flush()
        return rule

    @staticmethod
    def get_rule_by_id(db: Session, rule_id: int) -> TriageRule | None:
        return db.get(TriageRule, rule_id)

    @staticmethod
    def get_rule_by_code_version(db: Session, code: str, version: int) -> TriageRule | None:
        stmt = select(TriageRule).where(
            TriageRule.code == code.strip().upper(),
            TriageRule.version == version,
        )
        return db.scalar(stmt)

    @staticmethod
    def get_latest_version_number(db: Session, code: str) -> int:
        stmt = select(func.max(TriageRule.version)).where(TriageRule.code == code.strip().upper())
        latest = db.scalar(stmt)
        return int(latest or 0)

    @staticmethod
    def deactivate_rule_code(db: Session, code: str) -> int:
        stmt = (
            update(TriageRule)
            .where(TriageRule.code == code.strip().upper(), TriageRule.is_active.is_(True))
            .values(is_active=False)
        )
        result = db.execute(stmt)
        db.flush()
        return int(result.rowcount or 0)

    @staticmethod
    def list_active_rules(db: Session) -> list[TriageRule]:
        stmt = (
            select(TriageRule)
            .where(TriageRule.is_active.is_(True))
            .order_by(TriageRule.code.asc(), TriageRule.version.desc())
        )
        return list(db.scalars(stmt).all())

    @staticmethod
    def list_all_rules(db: Session) -> list[TriageRule]:
        stmt = select(TriageRule).order_by(TriageRule.code.asc(), TriageRule.version.desc())
        return list(db.scalars(stmt).all())

    # --- Sessões, Respostas e Resultados ---

    @staticmethod
    def create_session(db: Session, session_obj: TriageSession) -> TriageSession:
        db.add(session_obj)
        db.flush()
        return session_obj

    @staticmethod
    def create_answers(db: Session, answers: list[TriageAnswer]) -> list[TriageAnswer]:
        db.add_all(answers)
        db.flush()
        return answers

    @staticmethod
    def create_result(db: Session, result_obj: TriageResult) -> TriageResult:
        db.add(result_obj)
        db.flush()
        return result_obj

    @staticmethod
    def get_session_by_id(db: Session, session_id: int) -> TriageSession | None:
        stmt = (
            select(TriageSession)
            .options(
                joinedload(TriageSession.patient).joinedload(PatientProfile.user),
                joinedload(TriageSession.health_unit),
                joinedload(TriageSession.answers),
                joinedload(TriageSession.result).joinedload(TriageResult.matched_rule),
                joinedload(TriageSession.result)
                .joinedload(TriageResult.reviewed_by_professional)
                .joinedload(ProfessionalProfile.user),
            )
            .where(TriageSession.id == session_id)
        )
        return db.scalar(stmt)

    @staticmethod
    def get_session_by_client_operation_id(
        db: Session,
        client_operation_id: str,
    ) -> TriageSession | None:
        stmt = (
            select(TriageSession)
            .options(
                joinedload(TriageSession.answers),
                joinedload(TriageSession.result),
            )
            .where(TriageSession.client_operation_id == client_operation_id)
        )
        return db.scalar(stmt)

    @staticmethod
    def list_sessions_for_patient(
        db: Session,
        patient_id: int,
        *,
        limit: int = 100,
    ) -> list[TriageSession]:
        stmt = (
            select(TriageSession)
            .options(
                joinedload(TriageSession.health_unit),
                joinedload(TriageSession.result)
                .joinedload(TriageResult.reviewed_by_professional)
                .joinedload(ProfessionalProfile.user),
            )
            .where(TriageSession.patient_id == patient_id)
            .order_by(desc(TriageSession.created_at), desc(TriageSession.id))
            .limit(limit)
        )
        return list(db.scalars(stmt).unique().all())

    @staticmethod
    def list_sessions_for_health_unit(
        db: Session,
        health_unit_id: int,
        *,
        only_pending: bool = False,
        priority_filter: str | None = None,
        limit: int = 100,
    ) -> list[TriageSession]:
        """Fila profissional ordenada por pendentes primeiro, prioridade (URGENTE no topo) e data."""
        review_rank = case(
            (TriageSession.status == "COMPLETED", 0),
            (TriageSession.status == "UNCLASSIFIED", 1),
            (TriageSession.status == "REVIEWED", 2),
            else_=3,
        )
        priority_rank = case(
            (TriageResult.priority_level == "URGENTE", 1),
            (TriageResult.priority_level == "ALTA", 2),
            (TriageResult.priority_level == "MEDIA", 3),
            (TriageResult.priority_level == "BAIXA", 4),
            else_=5,
        )

        stmt = (
            select(TriageSession)
            .outerjoin(TriageResult, TriageResult.triage_session_id == TriageSession.id)
            .options(
                joinedload(TriageSession.patient).joinedload(PatientProfile.user),
                joinedload(TriageSession.health_unit),
                joinedload(TriageSession.result)
                .joinedload(TriageResult.reviewed_by_professional)
                .joinedload(ProfessionalProfile.user),
            )
            .where(TriageSession.health_unit_id == health_unit_id)
        )

        if only_pending:
            stmt = stmt.where(TriageSession.status.in_(("COMPLETED", "UNCLASSIFIED")))
        if priority_filter:
            stmt = stmt.where(TriageResult.priority_level == priority_filter)

        stmt = (
            stmt.order_by(
                review_rank.asc(),
                priority_rank.asc(),
                desc(TriageSession.created_at),
                desc(TriageSession.id),
            )
            .limit(limit)
        )
        return list(db.scalars(stmt).unique().all())
