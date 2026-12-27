from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, utc_now

if TYPE_CHECKING:
    from app.models.health_unit import HealthUnit
    from app.models.user import ProfessionalProfile, User

EPIDEMIO_VALIDATION_STATUSES = ("DEMO_ACADEMICO", "VALIDADO_EPIDEMIOLOGICAMENTE")
EPIDEMIO_ORIGINS = ("TRIAGE", "SUSPECT", "CONFIRMED")
EPIDEMIO_OCCURRENCE_ORIGINS = ("SUSPECT", "CONFIRMED")
# Faixas etárias provisórias (pendentes de validação formal PV-03 em docs/11)
EPIDEMIO_AGE_GROUPS = (
    "0_4",
    "5_14",
    "15_24",
    "25_44",
    "45_64",
    "65_PLUS",
    "NAO_INFORMADO",
)
EPIDEMIO_SEX_VALUES = ("F", "M", "OUTRO", "NAO_INFORMADO")


class EpidemiologyCondition(TimestampMixin, Base):
    """Taxonomia epidemiológica configurável e versionada (CP07 / PV-03 pendente)."""

    __tablename__ = "epidemiology_conditions"
    __table_args__ = (
        UniqueConstraint("code", "version", name="code_version"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "validation_status IN ('DEMO_ACADEMICO', 'VALIDADO_EPIDEMIOLOGICAMENTE')",
            name="validation_status",
        ),
        Index("idx_epidemio_cond_active_code", "is_active", "code"),
        Index("idx_epidemio_cond_triage_map", "triage_complaint_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    triage_complaint_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    validation_status: Mapped[str] = mapped_column(
        String(40),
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
    previous_version_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("epidemiology_conditions.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    previous_version: Mapped[EpidemiologyCondition | None] = relationship(
        "EpidemiologyCondition",
        remote_side="EpidemiologyCondition.id",
        foreign_keys=[previous_version_id],
    )
    created_by: Mapped[User | None] = relationship("User", foreign_keys=[created_by_user_id])
    updated_by: Mapped[User | None] = relationship("User", foreign_keys=[updated_by_user_id])
    occurrences: Mapped[list[EpidemiologyOccurrence]] = relationship(
        "EpidemiologyOccurrence",
        back_populates="condition",
        passive_deletes=True,
    )


class EpidemiologyOccurrence(TimestampMixin, Base):
    """Registo desidentificado de ocorrência epidemiológica (SUSPECT ou CONFIRMED).

    Nunca armazena nome, telefone, endereço ou identificador directo de paciente.
    Registos provenientes de triagem (TRIAGE) permanecem separados em triage_sessions.
    """

    __tablename__ = "epidemiology_occurrences"
    __table_args__ = (
        CheckConstraint(
            "classification_origin IN ('SUSPECT', 'CONFIRMED')",
            name="classification_origin",
        ),
        CheckConstraint(
            "condition_version_snapshot >= 1",
            name="condition_version_positive",
        ),
        CheckConstraint(
            "condition_validation_status_snapshot IN ('DEMO_ACADEMICO', 'VALIDADO_EPIDEMIOLOGICAMENTE')",
            name="condition_validation_snapshot",
        ),
        CheckConstraint(
            "age_group IN ('0_4', '5_14', '15_24', '25_44', '45_64', '65_PLUS', 'NAO_INFORMADO')",
            name="age_group",
        ),
        CheckConstraint(
            "sex IN ('F', 'M', 'OUTRO', 'NAO_INFORMADO')",
            name="sex",
        ),
        CheckConstraint(
            "classification_origin != 'CONFIRMED' OR "
            "(confirmation_basis IS NOT NULL AND length(trim(confirmation_basis)) >= 5)",
            name="confirmed_requires_basis",
        ),
        Index("idx_epidemio_occ_date_origin", "event_date", "classification_origin"),
        Index("idx_epidemio_occ_geo", "province", "municipality", "commune"),
        Index("idx_epidemio_occ_cond", "condition_code_snapshot", "event_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    occurrence_code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    client_operation_id: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)

    condition_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("epidemiology_conditions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    condition_code_snapshot: Mapped[str] = mapped_column(String(40), nullable=False)
    condition_name_snapshot: Mapped[str] = mapped_column(String(150), nullable=False)
    condition_version_snapshot: Mapped[int] = mapped_column(Integer, nullable=False)
    condition_validation_status_snapshot: Mapped[str] = mapped_column(String(40), nullable=False)

    classification_origin: Mapped[str] = mapped_column(String(20), nullable=False)
    event_date: Mapped[date] = mapped_column(Date, nullable=False)

    province: Mapped[str] = mapped_column(String(80), nullable=False)
    municipality: Mapped[str] = mapped_column(String(80), nullable=False)
    commune: Mapped[str | None] = mapped_column(String(80), nullable=True)
    age_group: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="NAO_INFORMADO",
        server_default=text("'NAO_INFORMADO'"),
    )
    sex: Mapped[str] = mapped_column(
        String(15),
        nullable=False,
        default="NAO_INFORMADO",
        server_default=text("'NAO_INFORMADO'"),
    )

    health_unit_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("health_units.id", ondelete="SET NULL"),
        nullable=True,
    )
    recorded_by_professional_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("professional_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    confirmation_basis: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_demo_academic: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )

    condition: Mapped[EpidemiologyCondition] = relationship(
        "EpidemiologyCondition",
        back_populates="occurrences",
        foreign_keys=[condition_id],
    )
    health_unit: Mapped[HealthUnit | None] = relationship(
        "HealthUnit",
        foreign_keys=[health_unit_id],
    )
    recorded_by_professional: Mapped[ProfessionalProfile] = relationship(
        "ProfessionalProfile",
        foreign_keys=[recorded_by_professional_id],
    )


class EpidemiologyAccessGrant(TimestampMixin, Base):
    """Autorização explícita e auditável para acesso ao módulo epidemiológico (Fase 10 / CT-EPI-10).

    Garante que nem todo Administrador nem todo Profissional adquire acesso automático
    ao painel, APIs ou exportações epidemiológicas.
    """

    __tablename__ = "epidemiology_access_grants"
    __table_args__ = (
        Index("idx_epidemio_grant_user_active", "user_id", "is_active"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    can_view_dashboard: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )
    can_export_reports: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("0"),
    )
    can_manage_taxonomy: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("0"),
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )
    granted_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)

    user: Mapped[User] = relationship("User", foreign_keys=[user_id])
    granted_by: Mapped[User | None] = relationship("User", foreign_keys=[granted_by_user_id])
