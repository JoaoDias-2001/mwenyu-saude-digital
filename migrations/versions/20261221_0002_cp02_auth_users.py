"""cp02_auth_users

Revision ID: 20261221_0002
Revises: 20261218_0001
Create Date: 2026-12-21 15:05:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261221_0002"
down_revision: Union[str, None] = "20261218_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "health_units",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=30), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("unit_type", sa.String(length=40), nullable=False),
        sa.Column("province", sa.String(length=80), nullable=False),
        sa.Column("municipality", sa.String(length=80), nullable=False),
        sa.Column("commune", sa.String(length=80), nullable=True),
        sa.Column("address", sa.String(length=255), nullable=True),
        sa.Column("contact_phone", sa.String(length=30), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "unit_type IN ('POSTO_SAUDE', 'CENTRO_SAUDE', 'HOSPITAL_MUNICIPAL', "
            "'HOSPITAL_PROVINCIAL', 'OUTRO')",
            name="ck_health_units_unit_type",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_health_units"),
        sa.UniqueConstraint("code", name="uq_health_units_code"),
    )
    op.create_index(
        "idx_health_unit_geo",
        "health_units",
        ["province", "municipality", "is_active"],
        unique=False,
    )

    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("full_name", sa.String(length=150), nullable=False),
        sa.Column("phone", sa.String(length=25), nullable=False),
        sa.Column("email", sa.String(length=150), nullable=True),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "failed_login_attempts",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('PATIENT', 'PROFESSIONAL', 'ADMIN')", name="ck_users_role"),
        sa.CheckConstraint(
            "failed_login_attempts >= 0",
            name="ck_users_failed_login_attempts_non_negative",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.UniqueConstraint("phone", name="uq_users_phone"),
    )
    op.create_index("idx_user_phone", "users", ["phone"], unique=False)
    op.create_index("idx_user_role_active", "users", ["role", "is_active"], unique=False)

    op.create_table(
        "patient_profiles",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("patient_code", sa.String(length=30), nullable=False),
        sa.Column("date_of_birth", sa.Date(), nullable=False),
        sa.Column("sex", sa.String(length=15), nullable=False),
        sa.Column("province", sa.String(length=80), nullable=False),
        sa.Column("municipality", sa.String(length=80), nullable=False),
        sa.Column("commune", sa.String(length=80), nullable=True),
        sa.Column("default_health_unit_id", sa.Integer(), nullable=True),
        sa.Column("emergency_contact_name", sa.String(length=120), nullable=True),
        sa.Column("emergency_contact_phone", sa.String(length=25), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "sex IN ('F', 'M', 'OUTRO', 'NAO_INFORMADO')",
            name="ck_patient_profiles_sex",
        ),
        sa.ForeignKeyConstraint(
            ["default_health_unit_id"],
            ["health_units.id"],
            name="fk_patient_profiles_default_health_unit_id_health_units",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_patient_profiles_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_patient_profiles"),
        sa.UniqueConstraint("patient_code", name="uq_patient_profiles_patient_code"),
        sa.UniqueConstraint("user_id", name="uq_patient_profiles_user_id"),
    )
    op.create_index("idx_patient_code", "patient_profiles", ["patient_code"], unique=False)
    op.create_index(
        "idx_patient_geo",
        "patient_profiles",
        ["province", "municipality"],
        unique=False,
    )

    op.create_table(
        "professional_profiles",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("license_number", sa.String(length=60), nullable=False),
        sa.Column("specialty", sa.String(length=100), nullable=False),
        sa.Column("health_unit_id", sa.Integer(), nullable=False),
        sa.Column("is_verified", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("verified_by_user_id", sa.Integer(), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["health_unit_id"],
            ["health_units.id"],
            name="fk_professional_profiles_health_unit_id_health_units",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_professional_profiles_user_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["verified_by_user_id"],
            ["users.id"],
            name="fk_professional_profiles_verified_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_professional_profiles"),
        sa.UniqueConstraint("license_number", name="uq_professional_profiles_license_number"),
        sa.UniqueConstraint("user_id", name="uq_professional_profiles_user_id"),
    )
    op.create_index(
        "idx_prof_unit_verified",
        "professional_profiles",
        ["health_unit_id", "is_verified"],
        unique=False,
    )
    op.create_index(
        "idx_prof_specialty",
        "professional_profiles",
        ["specialty"],
        unique=False,
    )

    op.create_table(
        "consent_records",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("consent_type", sa.String(length=50), nullable=False),
        sa.Column("policy_version", sa.String(length=20), nullable=False),
        sa.Column("granted", sa.Boolean(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_ip", sa.String(length=45), nullable=True),
        sa.CheckConstraint(
            "consent_type IN ('DATA_PROCESSING', 'TELEMEDICINE', "
            "'EPIDEMIO_ANONYMIZED', 'OFFLINE_LOCAL_CACHE')",
            name="ck_consent_records_consent_type",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_consent_records_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_consent_records"),
    )
    op.create_index(
        "idx_consent_user_type",
        "consent_records",
        ["user_id", "consent_type", "recorded_at"],
        unique=False,
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("actor_role", sa.String(length=20), nullable=True),
        sa.Column("action", sa.String(length=60), nullable=False),
        sa.Column("entity_type", sa.String(length=50), nullable=False),
        sa.Column("entity_id", sa.String(length=50), nullable=True),
        sa.Column("outcome", sa.String(length=20), nullable=False),
        sa.Column("metadata_json", sa.Text(), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('SUCCESS', 'DENIED', 'ERROR')",
            name="ck_audit_logs_outcome",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name="fk_audit_logs_actor_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_audit_logs"),
    )
    op.create_index(
        "idx_audit_actor_time",
        "audit_logs",
        ["actor_user_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "idx_audit_entity",
        "audit_logs",
        ["entity_type", "entity_id"],
        unique=False,
    )
    op.create_index(
        "idx_audit_action_time",
        "audit_logs",
        ["action", "created_at"],
        unique=False,
    )

    op.create_table(
        "user_sessions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("session_token_hash", sa.String(length=64), nullable=False),
        sa.Column("csrf_token", sa.String(length=64), nullable=False),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(session_token_hash) = 64",
            name="ck_user_sessions_token_hash_sha256_len",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_user_sessions_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_user_sessions"),
        sa.UniqueConstraint("session_token_hash", name="uq_user_sessions_session_token_hash"),
    )
    op.create_index(
        "idx_user_session_active",
        "user_sessions",
        ["user_id", "revoked_at", "expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_user_session_active", table_name="user_sessions")
    op.drop_table("user_sessions")

    op.drop_index("idx_audit_action_time", table_name="audit_logs")
    op.drop_index("idx_audit_entity", table_name="audit_logs")
    op.drop_index("idx_audit_actor_time", table_name="audit_logs")
    op.drop_table("audit_logs")

    op.drop_index("idx_consent_user_type", table_name="consent_records")
    op.drop_table("consent_records")

    op.drop_index("idx_prof_specialty", table_name="professional_profiles")
    op.drop_index("idx_prof_unit_verified", table_name="professional_profiles")
    op.drop_table("professional_profiles")

    op.drop_index("idx_patient_geo", table_name="patient_profiles")
    op.drop_index("idx_patient_code", table_name="patient_profiles")
    op.drop_table("patient_profiles")

    op.drop_index("idx_user_role_active", table_name="users")
    op.drop_index("idx_user_phone", table_name="users")
    op.drop_table("users")

    op.drop_index("idx_health_unit_geo", table_name="health_units")
    op.drop_table("health_units")