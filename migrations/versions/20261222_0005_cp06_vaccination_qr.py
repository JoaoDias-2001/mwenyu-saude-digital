"""cp06_vaccination_qr

Revision ID: 20261222_0005
Revises: 20261222_0004
Create Date: 2026-12-22 20:35:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261222_0005"
down_revision: Union[str, None] = "20261222_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "vaccine_catalog",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=30), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("short_description", sa.String(length=500), nullable=True),
        sa.Column("expected_doses_count", sa.Integer(), nullable=True),
        sa.Column("interval_days_between_doses", sa.Integer(), nullable=True),
        sa.Column(
            "validation_status",
            sa.String(length=30),
            server_default=sa.text("'DEMO_ACADEMICO'"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("previous_version_id", sa.Integer(), nullable=True),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("updated_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("version >= 1", name="ck_vaccine_catalog_version_positive"),
        sa.CheckConstraint(
            "expected_doses_count IS NULL OR (expected_doses_count >= 1 AND expected_doses_count <= 10)",
            name="ck_vaccine_catalog_expected_doses_range",
        ),
        sa.CheckConstraint(
            "interval_days_between_doses IS NULL OR "
            "(interval_days_between_doses >= 1 AND interval_days_between_doses <= 3650)",
            name="ck_vaccine_catalog_interval_days_range",
        ),
        sa.CheckConstraint(
            "validation_status IN ('DEMO_ACADEMICO', 'VALIDADO_CLINICAMENTE')",
            name="ck_vaccine_catalog_validation_status",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name="fk_vaccine_catalog_created_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["previous_version_id"],
            ["vaccine_catalog.id"],
            name="fk_vaccine_catalog_previous_version_id_vaccine_catalog",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name="fk_vaccine_catalog_updated_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_vaccine_catalog"),
        sa.UniqueConstraint("code", "version", name="uq_vaccine_catalog_code_version"),
    )
    op.create_index(
        "idx_vaccine_catalog_active_code",
        "vaccine_catalog",
        ["is_active", "code"],
        unique=False,
    )
    op.create_index(
        "idx_vaccine_catalog_name",
        "vaccine_catalog",
        ["name"],
        unique=False,
    )

    op.create_table(
        "vaccination_records",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("record_code", sa.String(length=30), nullable=False),
        sa.Column("client_operation_id", sa.String(length=64), nullable=True),
        sa.Column("patient_id", sa.Integer(), nullable=False),
        sa.Column("vaccine_id", sa.Integer(), nullable=False),
        sa.Column("vaccine_code_snapshot", sa.String(length=30), nullable=False),
        sa.Column("vaccine_name_snapshot", sa.String(length=150), nullable=False),
        sa.Column("vaccine_version_snapshot", sa.Integer(), nullable=False),
        sa.Column("vaccine_validation_status_snapshot", sa.String(length=30), nullable=False),
        sa.Column("dose_number", sa.Integer(), nullable=False),
        sa.Column("dose_label", sa.String(length=60), nullable=True),
        sa.Column("administered_date", sa.Date(), nullable=False),
        sa.Column("batch_number", sa.String(length=60), nullable=True),
        sa.Column("health_unit_id", sa.Integer(), nullable=True),
        sa.Column("recorded_by_professional_id", sa.Integer(), nullable=True),
        sa.Column(
            "record_source",
            sa.String(length=30),
            server_default=sa.text("'PROFESSIONAL_CONFIRMED'"),
            nullable=False,
        ),
        sa.Column(
            "verification_status",
            sa.String(length=30),
            server_default=sa.text("'CONFIRMED'"),
            nullable=False,
        ),
        sa.Column("next_due_date", sa.Date(), nullable=True),
        sa.Column(
            "next_due_date_source",
            sa.String(length=30),
            server_default=sa.text("'NONE'"),
            nullable=False,
        ),
        sa.Column("next_due_date_justification", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.Column("is_demo_academic", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("corrected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("corrected_by_professional_id", sa.Integer(), nullable=True),
        sa.Column("correction_reason", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "dose_number >= 1 AND dose_number <= 20",
            name="ck_vaccination_records_dose_number_range",
        ),
        sa.CheckConstraint(
            "vaccine_version_snapshot >= 1",
            name="ck_vaccination_records_vaccine_version_positive",
        ),
        sa.CheckConstraint(
            "vaccine_validation_status_snapshot IN ('DEMO_ACADEMICO', 'VALIDADO_CLINICAMENTE')",
            name="ck_vaccination_records_vaccine_validation_snapshot",
        ),
        sa.CheckConstraint(
            "record_source IN ('PROFESSIONAL_CONFIRMED', 'PATIENT_DECLARED')",
            name="ck_vaccination_records_record_source",
        ),
        sa.CheckConstraint(
            "verification_status IN ('CONFIRMED', 'CORRECTED', 'DECLARED_UNVERIFIED')",
            name="ck_vaccination_records_verification_status",
        ),
        sa.CheckConstraint(
            "next_due_date_source IN ('NONE', 'VALIDATED_RULE', 'DEMO_RULE', 'MANUAL_OVERRIDE')",
            name="ck_vaccination_records_next_due_date_source",
        ),
        sa.CheckConstraint(
            "(record_source = 'PROFESSIONAL_CONFIRMED' AND recorded_by_professional_id IS NOT NULL "
            "AND verification_status IN ('CONFIRMED', 'CORRECTED')) OR "
            "(record_source = 'PATIENT_DECLARED' AND verification_status = 'DECLARED_UNVERIFIED')",
            name="ck_vaccination_records_source_verification_consistency",
        ),
        sa.ForeignKeyConstraint(
            ["corrected_by_professional_id"],
            ["professional_profiles.id"],
            name="fk_vaccination_records_corrected_by_professional_id_professional_profiles",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["health_unit_id"],
            ["health_units.id"],
            name="fk_vaccination_records_health_unit_id_health_units",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patient_profiles.id"],
            name="fk_vaccination_records_patient_id_patient_profiles",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by_professional_id"],
            ["professional_profiles.id"],
            name="fk_vaccination_records_recorded_by_professional_id_professional_profiles",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["vaccine_id"],
            ["vaccine_catalog.id"],
            name="fk_vaccination_records_vaccine_id_vaccine_catalog",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_vaccination_records"),
        sa.UniqueConstraint("client_operation_id", name="uq_vaccination_records_client_operation_id"),
        sa.UniqueConstraint("record_code", name="uq_vaccination_records_record_code"),
    )
    op.create_index(
        "idx_vac_record_patient_date",
        "vaccination_records",
        ["patient_id", "administered_date"],
        unique=False,
    )
    op.create_index(
        "idx_vac_record_patient_vaccine_dose",
        "vaccination_records",
        ["patient_id", "vaccine_code_snapshot", "dose_number"],
        unique=False,
    )

    op.create_table(
        "vaccination_record_corrections",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("vaccination_record_id", sa.Integer(), nullable=False),
        sa.Column("corrected_by_professional_id", sa.Integer(), nullable=False),
        sa.Column("previous_values_json", sa.Text(), nullable=False),
        sa.Column("new_values_json", sa.Text(), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(trim(reason)) >= 5",
            name="ck_vaccination_record_corrections_reason_min_length",
        ),
        sa.ForeignKeyConstraint(
            ["corrected_by_professional_id"],
            ["professional_profiles.id"],
            name="fk_vaccination_record_corrections_corrected_by_professional_id_professional_profiles",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["vaccination_record_id"],
            ["vaccination_records.id"],
            name="fk_vaccination_record_corrections_vaccination_record_id_vaccination_records",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_vaccination_record_corrections"),
    )
    op.create_index(
        "idx_vac_correction_record_time",
        "vaccination_record_corrections",
        ["vaccination_record_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "qr_access_tokens",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("patient_id", sa.Integer(), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "scope",
            sa.String(length=40),
            server_default=sa.text("'VACCINATION_WALLET'"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by_user_id", sa.Integer(), nullable=True),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "verification_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(token_hash) = 64",
            name="ck_qr_access_tokens_token_hash_sha256_len",
        ),
        sa.CheckConstraint(
            "scope IN ('VACCINATION_WALLET')",
            name="ck_qr_access_tokens_scope",
        ),
        sa.CheckConstraint(
            "verification_count >= 0",
            name="ck_qr_access_tokens_verification_count_non_negative",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name="fk_qr_access_tokens_created_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patient_profiles.id"],
            name="fk_qr_access_tokens_patient_id_patient_profiles",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["revoked_by_user_id"],
            ["users.id"],
            name="fk_qr_access_tokens_revoked_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_qr_access_tokens"),
        sa.UniqueConstraint("token_hash", name="uq_qr_access_tokens_token_hash"),
    )
    op.create_index(
        "idx_qr_token_patient_active",
        "qr_access_tokens",
        ["patient_id", "revoked_at", "expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_qr_token_patient_active", table_name="qr_access_tokens")
    op.drop_table("qr_access_tokens")

    op.drop_index("idx_vac_correction_record_time", table_name="vaccination_record_corrections")
    op.drop_table("vaccination_record_corrections")

    op.drop_index("idx_vac_record_patient_vaccine_dose", table_name="vaccination_records")
    op.drop_index("idx_vac_record_patient_date", table_name="vaccination_records")
    op.drop_table("vaccination_records")

    op.drop_index("idx_vaccine_catalog_name", table_name="vaccine_catalog")
    op.drop_index("idx_vaccine_catalog_active_code", table_name="vaccine_catalog")
    op.drop_table("vaccine_catalog")