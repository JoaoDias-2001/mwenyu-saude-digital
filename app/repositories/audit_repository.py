from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.models.audit import AuditLog


class AuditRepository:
    """Repositório estritamente append-only e somente leitura para AuditLog (RNF-SEG-09)."""

    @staticmethod
    def create(db: Session, entry: AuditLog) -> AuditLog:
        db.add(entry)
        db.flush()
        return entry

    @staticmethod
    def list_logs(
        db: Session,
        *,
        actor_user_id: int | None = None,
        action: str | None = None,
        entity_type: str | None = None,
        outcome: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[AuditLog]:
        stmt = select(AuditLog)
        if actor_user_id is not None:
            stmt = stmt.where(AuditLog.actor_user_id == actor_user_id)
        if action:
            stmt = stmt.where(AuditLog.action == action)
        if entity_type:
            stmt = stmt.where(AuditLog.entity_type == entity_type)
        if outcome:
            stmt = stmt.where(AuditLog.outcome == outcome)

        stmt = stmt.order_by(desc(AuditLog.created_at), desc(AuditLog.id)).limit(limit).offset(offset)
        return list(db.scalars(stmt).all())