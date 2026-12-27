from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.models.sync import SyncOperationReceipt


class SyncRepository:
    """Repositório isolado por user_id para recibos de sincronização offline (CP08)."""

    @staticmethod
    def get_by_user_and_idempotency_key(
        db: Session,
        *,
        user_id: int,
        idempotency_key: str,
    ) -> SyncOperationReceipt | None:
        stmt = select(SyncOperationReceipt).where(
            SyncOperationReceipt.user_id == user_id,
            SyncOperationReceipt.idempotency_key == idempotency_key,
        )
        return db.scalar(stmt)

    @staticmethod
    def get_by_user_and_operation_id(
        db: Session,
        *,
        user_id: int,
        operation_id: str,
    ) -> SyncOperationReceipt | None:
        stmt = select(SyncOperationReceipt).where(
            SyncOperationReceipt.user_id == user_id,
            SyncOperationReceipt.operation_id == operation_id,
        )
        return db.scalar(stmt)

    @staticmethod
    def create_receipt(db: Session, receipt: SyncOperationReceipt) -> SyncOperationReceipt:
        db.add(receipt)
        db.flush()
        return receipt

    @staticmethod
    def list_recent_for_user(
        db: Session,
        *,
        user_id: int,
        limit: int = 30,
    ) -> list[SyncOperationReceipt]:
        stmt = (
            select(SyncOperationReceipt)
            .where(SyncOperationReceipt.user_id == user_id)
            .order_by(desc(SyncOperationReceipt.processed_at), desc(SyncOperationReceipt.id))
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    @staticmethod
    def count_by_status_for_user(db: Session, *, user_id: int) -> dict[str, int]:
        stmt = (
            select(SyncOperationReceipt.status, func.count(SyncOperationReceipt.id))
            .where(SyncOperationReceipt.user_id == user_id)
            .group_by(SyncOperationReceipt.status)
        )
        counts = {"SYNCED": 0, "CONFLICT": 0, "REJECTED": 0, "NEEDS_REVIEW": 0}
        for st, cnt in db.execute(stmt).all():
            counts[str(st)] = int(cnt)
        return counts

    @staticmethod
    def get_last_synced_at_for_user(db: Session, *, user_id: int):
        stmt = (
            select(func.max(SyncOperationReceipt.processed_at))
            .where(
                SyncOperationReceipt.user_id == user_id,
                SyncOperationReceipt.status == "SYNCED",
            )
        )
        return db.scalar(stmt)
