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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.consent import ConsentRecord
    from app.models.health_unit import HealthUnit
    from app.models.session import UserSession

USER_ROLES = ("PATIENT", "PROFESSIONAL", "ADMIN")
SEX_OPTIONS = ("F", "M", "OUTRO", "NAO_INFORMADO")


class User(TimestampMixin, Base):
    """Conta de autenticação e controlo RBAC transversal (docs/05 secção 3.1)."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('PATIENT', 'PROFESSIONAL', 'ADMIN')", name="role"),
        CheckConstraint("failed_login_attempts >= 0", name="failed_login_attempts_non_negative"),
        Index("idx_user_phone", "phone"),
        Index("idx_user_role_active", "role", "is_active"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    phone: Mapped[str] = mapped_column(String(25), unique=True, nullable=False)
    email: Mapped[str | None] = mapped_column(String(150), unique=True, nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )
    failed_login_attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    patient_profile: Mapped[PatientProfile | None] = relationship(
        back_populates="user",
        uselist=False,
        passive_deletes=True,
    )
    professional_profile: Mapped[ProfessionalProfile | None] = relationship(
        back_populates="user",
        uselist=False,
        foreign_keys="ProfessionalProfile.user_id",
        passive_deletes=True,
    )
    consents: Mapped[list[ConsentRecord]] = relationship(
        back_populates="user",
        passive_deletes=True,
    )
    sessions: Mapped[list[UserSession]] = relationship(
        back_populates="user",
        passive_deletes=True,
    )


class PatientProfile(TimestampMixin, Base):
    """Perfil demográfico e de identificação do Paciente (docs/05 secção 3.3)."""

    __tablename__ = "patient_profiles"
    __table_args__ = (
        CheckConstraint("sex IN ('F', 'M', 'OUTRO', 'NAO_INFORMADO')", name="sex"),
        Index("idx_patient_code", "patient_code"),
        Index("idx_patient_geo", "province", "municipality"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    patient_code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    date_of_birth: Mapped[date] = mapped_column(Date, nullable=False)
    sex: Mapped[str] = mapped_column(String(15), nullable=False)
    province: Mapped[str] = mapped_column(String(80), nullable=False)
    municipality: Mapped[str] = mapped_column(String(80), nullable=False)
    commune: Mapped[str | None] = mapped_column(String(80), nullable=True)
    default_health_unit_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("health_units.id", ondelete="SET NULL"),
        nullable=True,
    )
    emergency_contact_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    emergency_contact_phone: Mapped[str | None] = mapped_column(String(25), nullable=True)

    user: Mapped[User] = relationship(back_populates="patient_profile")
    default_health_unit: Mapped[HealthUnit | None] = relationship(back_populates="patients")


class ProfessionalProfile(TimestampMixin, Base):
    """Perfil clínico e estado de verificação do Profissional de Saúde (docs/05 secção 3.4)."""

    __tablename__ = "professional_profiles"
    __table_args__ = (
        Index("idx_prof_unit_verified", "health_unit_id", "is_verified"),
        Index("idx_prof_specialty", "specialty"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    license_number: Mapped[str] = mapped_column(String(60), unique=True, nullable=False)
    specialty: Mapped[str] = mapped_column(String(100), nullable=False)
    health_unit_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("health_units.id", ondelete="RESTRICT"),
        nullable=False,
    )
    is_verified: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("0"),
    )
    verified_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User] = relationship(
        back_populates="professional_profile",
        foreign_keys=[user_id],
    )
    verified_by: Mapped[User | None] = relationship(foreign_keys=[verified_by_user_id])
    health_unit: Mapped[HealthUnit] = relationship(back_populates="professionals")