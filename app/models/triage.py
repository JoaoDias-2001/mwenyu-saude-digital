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
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, utc_now

if TYPE_CHECKING:
    from app.models.health_unit import HealthUnit
    from app.models.user import PatientProfile, ProfessionalProfile, User

TRIAGE_RULE_TYPES = ("RED_FLAG", "SYMPTOM_MATRIX", "SCORE_THRESHOLD")
TRIAGE_PRIORITIES = ("URGENTE", "ALTA", "MEDIA", "BAIXA")
TRIAGE_VALIDATION_STATUSES = (
    "DEMO_ACADEMICO",
    "PENDENTE_VALIDACAO",
    "VALIDADO_CLINICAMENTE",
)
# Aditamento documentado CP04: estado seguro 'UNCLASSIFIED' para ausência de regra elegível
# (impede atribuição arbitrária de BAIXA — ver docs/12_MODULO_TRIAGEM_CP04.md)
TRIAGE_SESSION_STATUSES = ("IN_PROGRESS", "COMPLETED", "REVIEWED", "UNCLASSIFIED")
TRIAGE_SYNC_ORIGINS = ("ONLINE", "OFFLINE_SYNC")
TRIAGE_INTENSITY_LEVELS = ("LIGEIRO", "MODERADO", "INTENSO")
TRIAGE_DURATION_CATEGORIES = ("MENOS_24H", "1_A_3_DIAS", "MAIS_3_DIAS")


class TriageRule(TimestampMixin, Base):
    """Regras determinísticas, configuráveis e versionadas do TriageEngine (docs/05 secção 3.5)."""

    __tablename__ = "triage_rules"
    __table_args__ = (
        CheckConstraint("version >= 1", name="version_min_one"),
        CheckConstraint(
            "rule_type IN ('RED_FLAG', 'SYMPTOM_MATRIX', 'SCORE_THRESHOLD')",
            name="rule_type",
        ),
        CheckConstraint(
            "priority_level IN ('URGENTE', 'ALTA', 'MEDIA', 'BAIXA')",
            name="priority_level",
        ),
        CheckConstraint(
            "validation_status IN ('DEMO_ACADEMICO', 'PENDENTE_VALIDACAO', 'VALIDADO_CLINICAMENTE')",
            name="validation_status",
        ),
        UniqueConstraint("code", "version", name="uq_triage_rules_code_version"),
        Index("idx_triage_rule_active", "is_active", "rule_type", "priority_level"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    rule_type: Mapped[str] = mapped_column(String(25), nullable=False)
    condition_json: Mapped[str] = mapped_column(Text, nullable=False)
    priority_level: Mapped[str] = mapped_column(String(15), nullable=False)
    guidance_template_pt: Mapped[str] = mapped_column(Text, nullable=False)
    validation_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="DEMO_ACADEMICO",
        server_default=text("'DEMO_ACADEMICO'"),
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    created_by: Mapped[User | None] = relationship(foreign_keys=[created_by_user_id])


class TriageSession(TimestampMixin, Base):
    """Sessão individual de triagem de sintomas realizada por um paciente (docs/05 secção 3.6)."""

    __tablename__ = "triage_sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('IN_PROGRESS', 'COMPLETED', 'REVIEWED', 'UNCLASSIFIED')",
            name="status",
        ),
        CheckConstraint(
            "sync_origin IN ('ONLINE', 'OFFLINE_SYNC')",
            name="sync_origin",
        ),
        CheckConstraint("version >= 1", name="version_min_one"),
        Index("idx_triage_session_patient_date", "patient_id", "created_at"),
        Index("idx_triage_session_unit_status", "health_unit_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_operation_id: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)
    patient_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("patient_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    health_unit_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("health_units.id", ondelete="SET NULL"),
        nullable=True,
    )
    chief_complaint: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="IN_PROGRESS",
        server_default=text("'IN_PROGRESS'"),
    )
    sync_origin: Mapped[str] = mapped_column(
        String(15),
        nullable=False,
        default="ONLINE",
        server_default=text("'ONLINE'"),
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )

    patient: Mapped[PatientProfile] = relationship(foreign_keys=[patient_id])
    health_unit: Mapped[HealthUnit | None] = relationship(foreign_keys=[health_unit_id])
    answers: Mapped[list[TriageAnswer]] = relationship(
        back_populates="session",
        order_by="TriageAnswer.step_number, TriageAnswer.id",
        passive_deletes=True,
    )
    result: Mapped[TriageResult | None] = relationship(
        back_populates="session",
        uselist=False,
        passive_deletes=True,
    )


class TriageAnswer(Base):
    """Respostas estruturadas por etapa do questionário de triagem (docs/05 secção 3.7)."""

    __tablename__ = "triage_answers"
    __table_args__ = (
        CheckConstraint("step_number >= 1", name="step_number_min_one"),
        CheckConstraint(
            "intensity_level IS NULL OR intensity_level IN ('LIGEIRO', 'MODERADO', 'INTENSO')",
            name="intensity_level",
        ),
        UniqueConstraint(
            "triage_session_id",
            "question_code",
            name="uq_triage_answers_session_question",
        ),
        Index("idx_triage_answer_session_step", "triage_session_id", "step_number"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    triage_session_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("triage_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    step_number: Mapped[int] = mapped_column(Integer, nullable=False)
    question_code: Mapped[str] = mapped_column(String(60), nullable=False)
    answer_value: Mapped[str] = mapped_column(String(255), nullable=False)
    duration_category: Mapped[str | None] = mapped_column(String(30), nullable=True)
    intensity_level: Mapped[str | None] = mapped_column(String(20), nullable=True)
    is_red_flag_answer: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("0"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    session: Mapped[TriageSession] = relationship(back_populates="answers")


class TriageResult(TimestampMixin, Base):
    """Resultado determinístico imutável com revisão profissional rastreável (docs/05 secção 3.8)."""

    __tablename__ = "triage_results"
    __table_args__ = (
        CheckConstraint(
            "priority_level IN ('URGENTE', 'ALTA', 'MEDIA', 'BAIXA')",
            name="priority_level",
        ),
        CheckConstraint(
            "professional_priority_override IS NULL OR "
            "professional_priority_override IN ('URGENTE', 'ALTA', 'MEDIA', 'BAIXA')",
            name="professional_priority_override",
        ),
        Index("idx_triage_result_priority", "priority_level", "has_red_flags"),
        Index("idx_triage_result_reviewer", "reviewed_by_professional_id", "reviewed_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    triage_session_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("triage_sessions.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    matched_rule_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("triage_rules.id", ondelete="SET NULL"),
        nullable=True,
    )
    rule_snapshot_version: Mapped[str] = mapped_column(String(80), nullable=False)
    priority_level: Mapped[str] = mapped_column(String(15), nullable=False)
    has_red_flags: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("0"),
    )
    guidance_text: Mapped[str] = mapped_column(Text, nullable=False)
    non_diagnostic_disclaimer_shown: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )
    reviewed_by_professional_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("professional_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    professional_priority_override: Mapped[str | None] = mapped_column(String(15), nullable=True)
    professional_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    session: Mapped[TriageSession] = relationship(back_populates="result")
    matched_rule: Mapped[TriageRule | None] = relationship(foreign_keys=[matched_rule_id])
    reviewed_by_professional: Mapped[ProfessionalProfile | None] = relationship(
        foreign_keys=[reviewed_by_professional_id]
    )

    @property
    def effective_priority(self) -> str:
        """Devolve a prioridade efectiva (override profissional se existir; caso contrário automática)."""
        return self.professional_priority_override or self.priority_level

    @property
    def is_demo_academic(self) -> bool:
        """Indica se a regra aplicada pertence ao modo DEMO_ACADEMICO."""
        return "DEMO_ACADEMICO" in (self.rule_snapshot_version or "")
