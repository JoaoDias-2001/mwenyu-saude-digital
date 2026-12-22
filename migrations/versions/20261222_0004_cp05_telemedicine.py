"""cp05_telemedicine

Revision ID: 20261222_0004
Revises: 20261221_0003
Create Date: 2026-12-22 15:55:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261222_0004"
down_revision: Union[str, None] = "20261221_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "professional_availabilities",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("professional_id", sa.Integer(), nullable=False),
        sa.Column("health_unit_id", sa.Integer(), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "slot_duration_minutes",
            sa.Integer(),
            server_default=sa.text("30"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("notes", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "ends_at > starts_at",
            name="ck_professional_availabilities_ends_after_starts",
        ),
        sa.CheckConstraint(
            "slot_duration_minutes >= 15 AND slot_duration_minutes <= 120",
            name="ck_professional_availabilities_slot_duration_range",
        ),
        sa.ForeignKeyConstraint(
            ["health_unit_id"],
            ["health_units.id"],
            name="fk_professional_availabilities_health_unit_id_health_units",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["professional_id"],
            ["professional_profiles.id"],
            name="fk_professional_availabilities_professional_id_professional_profiles",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_professional_availabilities"),
    )
    op.create_index(
        "idx_availability_prof_window",
        "professional_availabilities",
        ["professional_id", "is_active", "starts_at", "ends_at"],
        unique=False,
    )

    op.create_table(
        "appointments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("appointment_code", sa.String(length=30), nullable=False),
        sa.Column("client_operation_id", sa.String(length=64), nullable=True),
        sa.Column("patient_id", sa.Integer(), nullable=False),
        sa.Column("professional_id", sa.Integer(), nullable=False),
        sa.Column("health_unit_id", sa.Integer(), nullable=True),
        sa.Column("availability_id", sa.Integer(), nullable=True),
        sa.Column("triage_session_id", sa.Integer(), nullable=True),
        sa.Column("rescheduled_from_id", sa.Integer(), nullable=True),
        sa.Column("scheduled_start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scheduled_end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column(
            "consultation_type",
            sa.String(length=20),
            server_default=sa.text("'TELECONSULTA'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'REQUESTED'"),
            nullable=False,
        ),
        sa.Column("reason_summary", sa.String(length=255), nullable=True),
        sa.Column("video_meeting_url", sa.String(length=500), nullable=True),
        sa.Column("video_provider", sa.String(length=60), nullable=True),
        sa.Column("video_url_updated_by_user_id", sa.Integer(), nullable=True),
        sa.Column("video_url_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("video_unavailable", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("professional_observations", sa.Text(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_by_user_id", sa.Integer(), nullable=True),
        sa.Column("cancellation_reason", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "scheduled_end_at > scheduled_start_at",
            name="ck_appointments_scheduled_end_after_start",
        ),
        sa.CheckConstraint(
            "duration_minutes >= 15 AND duration_minutes <= 120",
            name="ck_appointments_duration_minutes_range",
        ),
        sa.CheckConstraint(
            "consultation_type IN ('TELECONSULTA', 'PRESENCIAL')",
            name="ck_appointments_consultation_type",
        ),
        sa.CheckConstraint(
            "status IN ('REQUESTED', 'CONFIRMED', 'IN_PROGRESS', 'COMPLETED', "
            "'CANCELLED', 'RESCHEDULED', 'NO_SHOW')",
            name="ck_appointments_status",
        ),
        sa.ForeignKeyConstraint(
            ["availability_id"],
            ["professional_availabilities.id"],
            name="fk_appointments_availability_id_professional_availabilities",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["cancelled_by_user_id"],
            ["users.id"],
            name="fk_appointments_cancelled_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["health_unit_id"],
            ["health_units.id"],
            name="fk_appointments_health_unit_id_health_units",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patient_profiles.id"],
            name="fk_appointments_patient_id_patient_profiles",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["professional_id"],
            ["professional_profiles.id"],
            name="fk_appointments_professional_id_professional_profiles",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["rescheduled_from_id"],
            ["appointments.id"],
            name="fk_appointments_rescheduled_from_id_appointments",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["triage_session_id"],
            ["triage_sessions.id"],
            name="fk_appointments_triage_session_id_triage_sessions",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["video_url_updated_by_user_id"],
            ["users.id"],
            name="fk_appointments_video_url_updated_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_appointments"),
        sa.UniqueConstraint("appointment_code", name="uq_appointments_appointment_code"),
        sa.UniqueConstraint("client_operation_id", name="uq_appointments_client_operation_id"),
    )
    op.create_index(
        "idx_appointments_patient_time",
        "appointments",
        ["patient_id", "scheduled_start_at"],
        unique=False,
    )
    op.create_index(
        "idx_appointments_prof_status_time",
        "appointments",
        ["professional_id", "status", "scheduled_start_at"],
        unique=False,
    )
    op.create_index(
        "uq_appointments_active_prof_slot",
        "appointments",
        ["professional_id", "scheduled_start_at"],
        unique=True,
        sqlite_where=sa.text("status IN ('REQUESTED', 'CONFIRMED', 'IN_PROGRESS')"),
    )

    op.create_table(
        "consultation_messages",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("appointment_id", sa.Integer(), nullable=False),
        sa.Column("sender_user_id", sa.Integer(), nullable=False),
        sa.Column("sender_role", sa.String(length=20), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "sender_role IN ('PATIENT', 'PROFESSIONAL')",
            name="ck_consultation_messages_sender_role",
        ),
        sa.CheckConstraint(
            "length(trim(body)) >= 1 AND length(body) <= 2000",
            name="ck_consultation_messages_body_length",
        ),
        sa.ForeignKeyConstraint(
            ["appointment_id"],
            ["appointments.id"],
            name="fk_consultation_messages_appointment_id_appointments",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["sender_user_id"],
            ["users.id"],
            name="fk_consultation_messages_sender_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_consultation_messages"),
    )
    op.create_index(
        "idx_consultation_msg_apt_time",
        "consultation_messages",
        ["appointment_id", "created_at", "id"],
        unique=False,
    )
    op.create_index(
        "idx_consultation_msg_sender",
        "consultation_messages",
        ["sender_user_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_consultation_msg_sender", table_name="consultation_messages")
    op.drop_index("idx_consultation_msg_apt_time", table_name="consultation_messages")
    op.drop_table("consultation_messages")

    op.drop_index("uq_appointments_active_prof_slot", table_name="appointments")
    op.drop_index("idx_appointments_prof_status_time", table_name="appointments")
    op.drop_index("idx_appointments_patient_time", table_name="appointments")
    op.drop_table("appointments")

    op.drop_index("idx_availability_prof_window", table_name="professional_availabilities")
    op.drop_table("professional_availabilities")