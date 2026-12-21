from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.models.consent import ConsentRecord


class ConsentRepository:
    """Repositório imutável (append-only) para ConsentRecord."""

    @staticmethod
    def create(db: Session, record: ConsentRecord) -> ConsentRecord:
        db.add(record)
        db.flush()
        return record

    @staticmethod
    def list_for_user(db: Session, user_id: int) -> list[ConsentRecord]:
        stmt = (
            select(ConsentRecord)
            .where(ConsentRecord.user_id == user_id)
            .order_by(desc(ConsentRecord.recorded_at), desc(ConsentRecord.id))
        )
        return list(db.scalars(stmt).all())