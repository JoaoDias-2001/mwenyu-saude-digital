"""cp07_epidemiology

Revision ID: 20261227_0006
Revises: 20261222_0005
Create Date: 2026-12-27 19:30:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261227_0006"
down_revision: Union[str, None] = "20261222_0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "epidemiology_conditions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("category", sa.String(length=80), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("triage_complaint_code", sa.String(length=60), nullable=True),
        sa.Column(
            "validation_status",
            sa.String(length=40),
            server_default=sa.text("'DEMO_ACADEMICO'"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("previous_version_id", sa.Integer(), nullable=True),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("updated_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("version >= 1", name="ck_epidemiology_conditions_version_positive"),
        sa.CheckConstraint(
            "validation_status IN ('DEMO_ACADEMICO', 'VALIDADO_EPIDEMIOLOGICAMENTE')",
            name="ck_epidemiology_conditions_validation_status",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name="fk_epidemiology_conditions_created_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["previous_version_id"],
            ["epidemiology_conditions.id"],
            name="fk_epidemiology_conditions_previous_version_id_epidemiology_conditions",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name="fk_epidemiology_conditions_updated_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_epidemiology_conditions"),
        sa.UniqueConstraint("code", "version", name="uq_epidemiology_conditions_code_version"),
    )
    op.create_index(
        "idx_epidemio_cond_active_code",
        "epidemiology_conditions",
        ["is_active", "code"],
        unique=False,
    )
    op.create_index(
        "idx_epidemio_cond_triage_map",
        "epidemiology_conditions",
        ["triage_complaint_code"],
        unique=False,
    )

    op.create_table(
        "epidemiology_occurrences",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("occurrence_code", sa.String(length=30), nullable=False),
        sa.Column("client_operation_id", sa.String(length=64), nullable=True),
        sa.Column("condition_id", sa.Integer(), nullable=False),
        sa.Column("condition_code_snapshot", sa.String(length=40), nullable=False),
        sa.Column("condition_name_snapshot", sa.String(length=150), nullable=False),
        sa.Column("condition_version_snapshot", sa.Integer(), nullable=False),
        sa.Column("condition_validation_status_snapshot", sa.String(length=40), nullable=False),
        sa.Column("classification_origin", sa.String(length=20), nullable=False),
        sa.Column("event_date", sa.Date(), nullable=False),
        sa.Column("province", sa.String(length=80), nullable=False),
        sa.Column("municipality", sa.String(length=80), nullable=False),
        sa.Column("commune", sa.String(length=80), nullable=True),
        sa.Column(
            "age_group",
            sa.String(length=20),
            server_default=sa.text("'NAO_INFORMADO'"),
            nullable=False,
        ),
        sa.Column(
            "sex",
            sa.String(length=15),
            server_default=sa.text("'NAO_INFORMADO'"),
            nullable=False,
        ),
        sa.Column("health_unit_id", sa.Integer(), nullable=True),
        sa.Column("recorded_by_professional_id", sa.Integer(), nullable=False),
        sa.Column("confirmation_basis", sa.String(length=255), nullable=True),
        sa.Column("is_demo_academic", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "classification_origin IN ('SUSPECT', 'CONFIRMED')",
            name="ck_epidemiology_occurrences_classification_origin",
        ),
        sa.CheckConstraint(
            "condition_version_snapshot >= 1",
            name="ck_epidemiology_occurrences_condition_version_positive",
        ),
        sa.CheckConstraint(
            "condition_validation_status_snapshot IN ('DEMO_ACADEMICO', 'VALIDADO_EPIDEMIOLOGICAMENTE')",
            name="ck_epidemiology_occurrences_condition_validation_snapshot",
        ),
        sa.CheckConstraint(
            "age_group IN ('0_4', '5_14', '15_24', '25_44', '45_64', '65_PLUS', 'NAO_INFORMADO')",
            name="ck_epidemiology_occurrences_age_group",
        ),
        sa.CheckConstraint(
            "sex IN ('F', 'M', 'OUTRO', 'NAO_INFORMADO')",
            name="ck_epidemiology_occurrences_sex",
        ),
        sa.CheckConstraint(
            "classification_origin != 'CONFIRMED' OR "
            "(confirmation_basis IS NOT NULL AND length(trim(confirmation_basis)) >= 5)",
            name="ck_epidemiology_occurrences_confirmed_requires_basis",
        ),
        sa.ForeignKeyConstraint(
            ["condition_id"],
            ["epidemiology_conditions.id"],
            name="fk_epidemiology_occurrences_condition_id_epidemiology_conditions",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["health_unit_id"],
            ["health_units.id"],
            name="fk_epidemiology_occurrences_health_unit_id_health_units",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by_professional_id"],
            ["professional_profiles.id"],
            name="fk_epidemiology_occurrences_recorded_by_professional_id_professional_profiles",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_epidemiology_occurrences"),
        sa.UniqueConstraint("client_operation_id", name="uq_epidemiology_occurrences_client_operation_id"),
        sa.UniqueConstraint("occurrence_code", name="uq_epidemiology_occurrences_occurrence_code"),
    )
    op.create_index(
        "idx_epidemio_occ_date_origin",
        "epidemiology_occurrences",
        ["event_date", "classification_origin"],
        unique=False,
    )
    op.create_index(
        "idx_epidemio_occ_geo",
        "epidemiology_occurrences",
        ["province", "municipality", "commune"],
        unique=False,
    )
    op.create_index(
        "idx_epidemio_occ_cond",
        "epidemiology_occurrences",
        ["condition_code_snapshot", "event_date"],
        unique=False,
    )

    op.create_table(
        "epidemiology_access_grants",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("can_view_dashboard", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("can_export_reports", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("can_manage_taxonomy", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("granted_by_user_id", sa.Integer(), nullable=True),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["granted_by_user_id"],
            ["users.id"],
            name="fk_epidemiology_access_grants_granted_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_epidemiology_access_grants_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_epidemiology_access_grants"),
        sa.UniqueConstraint("user_id", name="uq_epidemiology_access_grants_user_id"),
    )
    op.create_index(
        "idx_epidemio_grant_user_active",
        "epidemiology_access_grants",
        ["user_id", "is_active"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_epidemio_grant_user_active", table_name="epidemiology_access_grants")
    op.drop_table("epidemiology_access_grants")

    op.drop_index("idx_epidemio_occ_cond", table_name="epidemiology_occurrences")
    op.drop_index("idx_epidemio_occ_geo", table_name="epidemiology_occurrences")
    op.drop_index("idx_epidemio_occ_date_origin", table_name="epidemiology_occurrences")
    op.drop_table("epidemiology_occurrences")

    op.drop_index("idx_epidemio_cond_triage_map", table_name="epidemiology_conditions")
    op.drop_index("idx_epidemio_cond_active_code", table_name="epidemiology_conditions")
    op.drop_table("epidemiology_conditions")
