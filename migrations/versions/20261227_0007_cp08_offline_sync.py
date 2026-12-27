"""cp08_offline_sync

Revision ID: 20261227_0007
Revises: 20261227_0006
Create Date: 2026-12-27 20:45:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261227_0007"
down_revision: Union[str, None] = "20261227_0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "sync_operation_receipts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("operation_id", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("operation_type", sa.String(length=60), nullable=False),
        sa.Column("schema_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=False),
        sa.Column("entity_type", sa.String(length=60), nullable=True),
        sa.Column("entity_id", sa.String(length=64), nullable=True),
        sa.Column("result_code", sa.String(length=60), nullable=False),
        sa.Column("result_message", sa.String(length=255), nullable=False),
        sa.Column("conflict_reason", sa.String(length=255), nullable=True),
        sa.Column("client_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "schema_version >= 1",
            name="ck_sync_operation_receipts_schema_version_positive",
        ),
        sa.CheckConstraint(
            "length(payload_hash) = 64",
            name="ck_sync_operation_receipts_payload_hash_sha256_len",
        ),
        sa.CheckConstraint(
            "status IN ('SYNCED', 'CONFLICT', 'REJECTED', 'NEEDS_REVIEW')",
            name="ck_sync_operation_receipts_status",
        ),
        sa.CheckConstraint(
            "http_status >= 200 AND http_status <= 599",
            name="ck_sync_operation_receipts_http_status_range",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_sync_operation_receipts_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_sync_operation_receipts"),
        sa.UniqueConstraint(
            "user_id",
            "idempotency_key",
            name="uq_sync_operation_receipts_user_idempotency_key",
        ),
    )
    op.create_index(
        "idx_sync_receipt_user_processed",
        "sync_operation_receipts",
        ["user_id", "processed_at"],
        unique=False,
    )
    op.create_index(
        "idx_sync_receipt_user_status",
        "sync_operation_receipts",
        ["user_id", "status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_sync_receipt_user_status", table_name="sync_operation_receipts")
    op.drop_index("idx_sync_receipt_user_processed", table_name="sync_operation_receipts")
    op.drop_table("sync_operation_receipts")
