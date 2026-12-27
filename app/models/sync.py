from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, utc_now

if TYPE_CHECKING:
    from app.models.user import User

SYNC_RECEIPT_STATUSES = ("SYNCED", "CONFLICT", "REJECTED", "NEEDS_REVIEW")


class SyncOperationReceipt(Base):
    """Recibo persistente de idempotência e reconciliação de sincronização offline (CP08).

    Isolado estritamente por user_id (CT-OFF-10) e sem duplicar payloads clínicos
    (armazena apenas payload_hash SHA-256 para detecção de reutilização indevida da chave).
    """

    __tablename__ = "sync_operation_receipts"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="user_idempotency_key"),
        CheckConstraint("schema_version >= 1", name="schema_version_positive"),
        CheckConstraint("length(payload_hash) = 64", name="payload_hash_sha256_len"),
        CheckConstraint(
            "status IN ('SYNCED', 'CONFLICT', 'REJECTED', 'NEEDS_REVIEW')",
            name="status",
        ),
        CheckConstraint("http_status >= 200 AND http_status <= 599", name="http_status_range"),
        Index("idx_sync_receipt_user_processed", "user_id", "processed_at"),
        Index("idx_sync_receipt_user_status", "user_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    operation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_type: Mapped[str] = mapped_column(String(60), nullable=False)
    schema_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    status: Mapped[str] = mapped_column(String(30), nullable=False)
    http_status: Mapped[int] = mapped_column(Integer, nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(60), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    result_code: Mapped[str] = mapped_column(String(60), nullable=False)
    result_message: Mapped[str] = mapped_column(String(255), nullable=False)
    conflict_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Timestamp reportado pelo cliente (meramente informativo; nunca substitui o relógio do servidor)
    client_created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    user: Mapped[User] = relationship("User", foreign_keys=[user_id])
