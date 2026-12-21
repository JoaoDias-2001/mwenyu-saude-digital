"""cp04_triage

Revision ID: 20261221_0003
Revises: 20261221_0002
Create Date: 2026-12-21 18:10:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261221_0003"
down_revision: Union[str, None] = "20261221_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "triage_rules",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=50), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("rule_type", sa.String(length=25), nullable=False),
        sa.Column("condition_json", sa.Text(), nullable=False),
        sa.Column("priority_level", sa.String(length=15), nullable=False),
        sa.Column("guidance_template_pt", sa.Text(), nullable=False),
        sa.Column(
            "validation_status",
            sa.String(length=30),
            server_default=sa.text("'DEMO_ACADEMICO'"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("version >= 1", name="ck_triage_rules_version_min_one"),
        sa.CheckConstraint(
            "rule_type IN ('RED_FLAG', 'SYMPTOM_MATRIX', 'SCORE_THRESHOLD')",
            name="ck_triage_rules_rule_type",
        ),
        sa.CheckConstraint(
            "priority_level IN ('URGENTE', 'ALTA', 'MEDIA', 'BAIXA')",
            name="ck_triage_rules_priority_level",
        ),
        sa.CheckConstraint(
            "validation_status IN ('DEMO_ACADEMICO', 'PENDENTE_VALIDACAO', 'VALIDADO_CLINICAMENTE')",
            name="ck_triage_rules_validation_status",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name="fk_triage_rules_created_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_triage_rules"),
        sa.UniqueConstraint("code", "version", name="uq_triage_rules_code_version"),
    )
    op.create_index(
        "idx_triage_rule_active",
        "triage_rules",
        ["is_active", "rule_type", "priority_level"],
        unique=False,
    )

    op.create_table(
        "triage_sessions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("client_operation_id", sa.String(length=36), nullable=False),
        sa.Column("patient_id", sa.Integer(), nullable=False),
        sa.Column("health_unit_id", sa.Integer(), nullable=True),
        sa.Column("chief_complaint", sa.String(length=120), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'IN_PROGRESS'"),
            nullable=False,
        ),
        sa.Column(
            "sync_origin",
            sa.String(length=15),
            server_default=sa.text("'ONLINE'"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('IN_PROGRESS', 'COMPLETED', 'REVIEWED', 'UNCLASSIFIED')",
            name="ck_triage_sessions_status",
        ),
        sa.CheckConstraint(
            "sync_origin IN ('ONLINE', 'OFFLINE_SYNC')",
            name="ck_triage_sessions_sync_origin",
        ),
        sa.CheckConstraint("version >= 1", name="ck_triage_sessions_version_min_one"),
        sa.ForeignKeyConstraint(
            ["health_unit_id"],
            ["health_units.id"],
            name="fk_triage_sessions_health_unit_id_health_units",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patient_profiles.id"],
            name="fk_triage_sessions_patient_id_patient_profiles",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_triage_sessions"),
        sa.UniqueConstraint(
            "client_operation_id",
            name="uq_triage_sessions_client_operation_id",
        ),
    )
    op.create_index(
        "idx_triage_session_patient_date",
        "triage_sessions",
        ["patient_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "idx_triage_session_unit_status",
        "triage_sessions",
        ["health_unit_id", "status"],
        unique=False,
    )

    op.create_table(
        "triage_answers",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("triage_session_id", sa.Integer(), nullable=False),
        sa.Column("step_number", sa.Integer(), nullable=False),
        sa.Column("question_code", sa.String(length=60), nullable=False),
        sa.Column("answer_value", sa.String(length=255), nullable=False),
        sa.Column("duration_category", sa.String(length=30), nullable=True),
        sa.Column("intensity_level", sa.String(length=20), nullable=True),
        sa.Column("is_red_flag_answer", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("step_number >= 1", name="ck_triage_answers_step_number_min_one"),
        sa.CheckConstraint(
            "intensity_level IS NULL OR intensity_level IN ('LIGEIRO', 'MODERADO', 'INTENSO')",
            name="ck_triage_answers_intensity_level",
        ),
        sa.ForeignKeyConstraint(
            ["triage_session_id"],
            ["triage_sessions.id"],
            name="fk_triage_answers_triage_session_id_triage_sessions",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_triage_answers"),
        sa.UniqueConstraint(
            "triage_session_id",
            "question_code",
            name="uq_triage_answers_session_question",
        ),
    )
    op.create_index(
        "idx_triage_answer_session_step",
        "triage_answers",
        ["triage_session_id", "step_number"],
        unique=False,
    )

    op.create_table(
        "triage_results",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("triage_session_id", sa.Integer(), nullable=False),
        sa.Column("matched_rule_id", sa.Integer(), nullable=True),
        sa.Column("rule_snapshot_version", sa.String(length=80), nullable=False),
        sa.Column("priority_level", sa.String(length=15), nullable=False),
        sa.Column("has_red_flags", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("guidance_text", sa.Text(), nullable=False),
        sa.Column(
            "non_diagnostic_disclaimer_shown",
            sa.Boolean(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column("reviewed_by_professional_id", sa.Integer(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("professional_priority_override", sa.String(length=15), nullable=True),
        sa.Column("professional_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "priority_level IN ('URGENTE', 'ALTA', 'MEDIA', 'BAIXA')",
            name="ck_triage_results_priority_level",
        ),
        sa.CheckConstraint(
            "professional_priority_override IS NULL OR "
            "professional_priority_override IN ('URGENTE', 'ALTA', 'MEDIA', 'BAIXA')",
            name="ck_triage_results_professional_priority_override",
        ),
        sa.ForeignKeyConstraint(
            ["matched_rule_id"],
            ["triage_rules.id"],
            name="fk_triage_results_matched_rule_id_triage_rules",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by_professional_id"],
            ["professional_profiles.id"],
            name="fk_triage_results_reviewed_by_professional_id_professional_profiles",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["triage_session_id"],
            ["triage_sessions.id"],
            name="fk_triage_results_triage_session_id_triage_sessions",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_triage_results"),
        sa.UniqueConstraint(
            "triage_session_id",
            name="uq_triage_results_triage_session_id",
        ),
    )
    op.create_index(
        "idx_triage_result_priority",
        "triage_results",
        ["priority_level", "has_red_flags"],
        unique=False,
    )
    op.create_index(
        "idx_triage_result_reviewer",
        "triage_results",
        ["reviewed_by_professional_id", "reviewed_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_triage_result_reviewer", table_name="triage_results")
    op.drop_index("idx_triage_result_priority", table_name="triage_results")
    op.drop_table("triage_results")

    op.drop_index("idx_triage_answer_session_step", table_name="triage_answers")
    op.drop_table("triage_answers")

    op.drop_index("idx_triage_session_unit_status", table_name="triage_sessions")
    op.drop_index("idx_triage_session_patient_date", table_name="triage_sessions")
    op.drop_table("triage_sessions")

    op.drop_index("idx_triage_rule_active", table_name="triage_rules")
    op.drop_table("triage_rules")
