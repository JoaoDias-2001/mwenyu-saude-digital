from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, utc_now

if TYPE_CHECKING:
    from app.models.health_unit import HealthUnit
    from app.models.triage import TriageSession
    from app.models.user import PatientProfile, ProfessionalProfile, User

CONSULTATION_TYPES = ("TELECONSULTA", "PRESENCIAL")

APPOINTMENT_STATUSES = (
    "REQUESTED",
    "CONFIRMED",
    "IN_PROGRESS",
    "COMPLETED",
    "CANCELLED",
    "RESCHEDULED",
    "NO_SHOW",
)

ACTIVE_APPOINTMENT_STATUSES = ("REQUESTED", "CONFIRMED", "IN_PROGRESS")

MESSAGE_SENDER_ROLES = ("PATIENT", "PROFESSIONAL")


class ProfessionalAvailability(TimestampMixin, Base):
    """Períodos de disponibilidade configurados por Profissionais verificados (CP05)."""

    __tablename__ = "professional_availabilities"
    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="ends_after_starts"),
        CheckConstraint(
            "slot_duration_minutes >= 15 AND slot_duration_minutes <= 120",
            name="slot_duration_range",
        ),
        Index(
            "idx_availability_prof_window",
            "professional_id",
            "is_active",
            "starts_at",
            "ends_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    professional_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("professional_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    health_unit_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("health_units.id", ondelete="SET NULL"),
        nullable=True,
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    slot_duration_minutes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=30,
        server_default=text("30"),
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)

    professional: Mapped[ProfessionalProfile] = relationship(
        "ProfessionalProfile",
        foreign_keys=[professional_id],
    )
    health_unit: Mapped[HealthUnit | None] = relationship(
        "HealthUnit",
        foreign_keys=[health_unit_id],
    )
    appointments: Mapped[list[Appointment]] = relationship(
        "Appointment",
        back_populates="availability",
        passive_deletes=True,
    )


class Appointment(TimestampMixin, Base):
    """Ciclo de vida de marcações e teleconsultas (CP05 / ADR-006)."""

    __tablename__ = "appointments"
    __table_args__ = (
        CheckConstraint(
            "scheduled_end_at > scheduled_start_at",
            name="scheduled_end_after_start",
        ),
        CheckConstraint(
            "duration_minutes >= 15 AND duration_minutes <= 120",
            name="duration_minutes_range",
        ),
        CheckConstraint(
            "consultation_type IN ('TELECONSULTA', 'PRESENCIAL')",
            name="consultation_type",
        ),
        CheckConstraint(
            "status IN ('REQUESTED', 'CONFIRMED', 'IN_PROGRESS', 'COMPLETED', "
            "'CANCELLED', 'RESCHEDULED', 'NO_SHOW')",
            name="status",
        ),
        Index("idx_appointments_patient_time", "patient_id", "scheduled_start_at"),
        Index(
            "idx_appointments_prof_status_time",
            "professional_id",
            "status",
            "scheduled_start_at",
        ),
        Index(
            "uq_appointments_active_prof_slot",
            "professional_id",
            "scheduled_start_at",
            unique=True,
            sqlite_where=text("status IN ('REQUESTED', 'CONFIRMED', 'IN_PROGRESS')"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    appointment_code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    client_operation_id: Mapped[str | None] = mapped_column(
        String(64),
        unique=True,
        nullable=True,
    )
    patient_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("patient_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    professional_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("professional_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    health_unit_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("health_units.id", ondelete="SET NULL"),
        nullable=True,
    )
    availability_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("professional_availabilities.id", ondelete="SET NULL"),
        nullable=True,
    )
    triage_session_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("triage_sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    rescheduled_from_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("appointments.id", ondelete="SET NULL"),
        nullable=True,
    )
    scheduled_start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    scheduled_end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    consultation_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="TELECONSULTA",
        server_default=text("'TELECONSULTA'"),
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="REQUESTED",
        server_default=text("'REQUESTED'"),
    )
    reason_summary: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Ligação externa de videoconferência (ADR-006 / PV-05)
    video_meeting_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    video_provider: Mapped[str | None] = mapped_column(String(60), nullable=True)
    video_url_updated_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    video_url_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    video_unavailable: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("0"),
    )

    # Acompanhamento operacional e cancelamento
    professional_observations: Mapped[str | None] = mapped_column(Text, nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    cancellation_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)

    patient: Mapped[PatientProfile] = relationship(
        "PatientProfile",
        foreign_keys=[patient_id],
    )
    professional: Mapped[ProfessionalProfile] = relationship(
        "ProfessionalProfile",
        foreign_keys=[professional_id],
    )
    health_unit: Mapped[HealthUnit | None] = relationship(
        "HealthUnit",
        foreign_keys=[health_unit_id],
    )
    availability: Mapped[ProfessionalAvailability | None] = relationship(
        "ProfessionalAvailability",
        back_populates="appointments",
        foreign_keys=[availability_id],
    )
    triage_session: Mapped[TriageSession | None] = relationship(
        "TriageSession",
        foreign_keys=[triage_session_id],
    )
    rescheduled_from: Mapped[Appointment | None] = relationship(
        "Appointment",
        remote_side="Appointment.id",
        foreign_keys=[rescheduled_from_id],
    )
    messages: Mapped[list[ConsultationMessage]] = relationship(
        "ConsultationMessage",
        back_populates="appointment",
        order_by="ConsultationMessage.created_at",
        passive_deletes=True,
    )


class ConsultationMessage(Base):
    """Canal assíncrono interno associado exclusivamente a uma consulta (Aditamento ADR-006)."""

    __tablename__ = "consultation_messages"
    __table_args__ = (
        CheckConstraint(
            "sender_role IN ('PATIENT', 'PROFESSIONAL')",
            name="sender_role",
        ),
        CheckConstraint(
            "length(trim(body)) >= 1 AND length(body) <= 2000",
            name="body_length",
        ),
        Index("idx_consultation_msg_apt_time", "appointment_id", "created_at", "id"),
        Index("idx_consultation_msg_sender", "sender_user_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    appointment_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("appointments.id", ondelete="CASCADE"),
        nullable=False,
    )
    sender_user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    sender_role: Mapped[str] = mapped_column(String(20), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    appointment: Mapped[Appointment] = relationship(
        "Appointment",
        back_populates="messages",
    )
    sender: Mapped[User] = relationship(
        "User",
        foreign_keys=[sender_user_id],
    )