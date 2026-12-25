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
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, utc_now

if TYPE_CHECKING:
    from app.models.health_unit import HealthUnit
    from app.models.user import PatientProfile, ProfessionalProfile, User

VACCINE_VALIDATION_STATUSES = ("DEMO_ACADEMICO", "VALIDADO_CLINICAMENTE")
VACCINATION_RECORD_SOURCES = ("PROFESSIONAL_CONFIRMED", "PATIENT_DECLARED")
VACCINATION_VERIFICATION_STATUSES = ("CONFIRMED", "CORRECTED", "DECLARED_UNVERIFIED")
NEXT_DUE_DATE_SOURCES = ("NONE", "VALIDATED_RULE", "DEMO_RULE", "MANUAL_OVERRIDE")
QR_TOKEN_SCOPES = ("VACCINATION_WALLET",)


class VaccineCatalog(TimestampMixin, Base):
    """Catálogo estruturado e versionado de vacinas (CP06 / PV-02 pendente)."""

    __tablename__ = "vaccine_catalog"
    __table_args__ = (
        UniqueConstraint("code", "version", name="code_version"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "expected_doses_count IS NULL OR (expected_doses_count >= 1 AND expected_doses_count <= 10)",
            name="expected_doses_range",
        ),
        CheckConstraint(
            "interval_days_between_doses IS NULL OR "
            "(interval_days_between_doses >= 1 AND interval_days_between_doses <= 3650)",
            name="interval_days_range",
        ),
        CheckConstraint(
            "validation_status IN ('DEMO_ACADEMICO', 'VALIDADO_CLINICAMENTE')",
            name="validation_status",
        ),
        Index("idx_vaccine_catalog_active_code", "is_active", "code"),
        Index("idx_vaccine_catalog_name", "name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(30), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    short_description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    expected_doses_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    interval_days_between_doses: Mapped[int | None] = mapped_column(Integer, nullable=True)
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
    previous_version_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("vaccine_catalog.id", ondelete="SET NULL"),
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

    previous_version: Mapped[VaccineCatalog | None] = relationship(
        "VaccineCatalog",
        remote_side="VaccineCatalog.id",
        foreign_keys=[previous_version_id],
    )
    created_by: Mapped[User | None] = relationship("User", foreign_keys=[created_by_user_id])
    updated_by: Mapped[User | None] = relationship("User", foreign_keys=[updated_by_user_id])
    records: Mapped[list[VaccinationRecord]] = relationship(
        "VaccinationRecord",
        back_populates="vaccine",
        passive_deletes=True,
    )


class VaccinationRecord(TimestampMixin, Base):
    """Registo rastreável de dose vacinal administrada (CP06 / Carteira Vacinal Digital)."""

    __tablename__ = "vaccination_records"
    __table_args__ = (
        CheckConstraint("dose_number >= 1 AND dose_number <= 20", name="dose_number_range"),
        CheckConstraint("vaccine_version_snapshot >= 1", name="vaccine_version_positive"),
        CheckConstraint(
            "vaccine_validation_status_snapshot IN ('DEMO_ACADEMICO', 'VALIDADO_CLINICAMENTE')",
            name="vaccine_validation_snapshot",
        ),
        CheckConstraint(
            "record_source IN ('PROFESSIONAL_CONFIRMED', 'PATIENT_DECLARED')",
            name="record_source",
        ),
        CheckConstraint(
            "verification_status IN ('CONFIRMED', 'CORRECTED', 'DECLARED_UNVERIFIED')",
            name="verification_status",
        ),
        CheckConstraint(
            "next_due_date_source IN ('NONE', 'VALIDATED_RULE', 'DEMO_RULE', 'MANUAL_OVERRIDE')",
            name="next_due_date_source",
        ),
        CheckConstraint(
            "(record_source = 'PROFESSIONAL_CONFIRMED' AND recorded_by_professional_id IS NOT NULL "
            "AND verification_status IN ('CONFIRMED', 'CORRECTED')) OR "
            "(record_source = 'PATIENT_DECLARED' AND verification_status = 'DECLARED_UNVERIFIED')",
            name="source_verification_consistency",
        ),
        Index("idx_vac_record_patient_date", "patient_id", "administered_date"),
        Index(
            "idx_vac_record_patient_vaccine_dose",
            "patient_id",
            "vaccine_code_snapshot",
            "dose_number",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    record_code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    client_operation_id: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)

    patient_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("patient_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    vaccine_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("vaccine_catalog.id", ondelete="RESTRICT"),
        nullable=False,
    )

    # Snapshot imutável da entrada de catálogo usada no momento do registo
    vaccine_code_snapshot: Mapped[str] = mapped_column(String(30), nullable=False)
    vaccine_name_snapshot: Mapped[str] = mapped_column(String(150), nullable=False)
    vaccine_version_snapshot: Mapped[int] = mapped_column(Integer, nullable=False)
    vaccine_validation_status_snapshot: Mapped[str] = mapped_column(String(30), nullable=False)

    dose_number: Mapped[int] = mapped_column(Integer, nullable=False)
    dose_label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    administered_date: Mapped[date] = mapped_column(Date, nullable=False)
    batch_number: Mapped[str | None] = mapped_column(String(60), nullable=True)

    health_unit_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("health_units.id", ondelete="SET NULL"),
        nullable=True,
    )
    recorded_by_professional_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("professional_profiles.id", ondelete="RESTRICT"),
        nullable=True,
    )

    record_source: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="PROFESSIONAL_CONFIRMED",
        server_default=text("'PROFESSIONAL_CONFIRMED'"),
    )
    verification_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="CONFIRMED",
        server_default=text("'CONFIRMED'"),
    )

    next_due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    next_due_date_source: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="NONE",
        server_default=text("'NONE'"),
    )
    next_due_date_justification: Mapped[str | None] = mapped_column(String(255), nullable=True)

    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_demo_academic: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )

    corrected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    corrected_by_professional_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("professional_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
    correction_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)

    patient: Mapped[PatientProfile] = relationship("PatientProfile", foreign_keys=[patient_id])
    vaccine: Mapped[VaccineCatalog] = relationship(
        "VaccineCatalog",
        back_populates="records",
        foreign_keys=[vaccine_id],
    )
    health_unit: Mapped[HealthUnit | None] = relationship(
        "HealthUnit",
        foreign_keys=[health_unit_id],
    )
    recorded_by_professional: Mapped[ProfessionalProfile | None] = relationship(
        "ProfessionalProfile",
        foreign_keys=[recorded_by_professional_id],
    )
    corrected_by_professional: Mapped[ProfessionalProfile | None] = relationship(
        "ProfessionalProfile",
        foreign_keys=[corrected_by_professional_id],
    )
    corrections: Mapped[list[VaccinationRecordCorrection]] = relationship(
        "VaccinationRecordCorrection",
        back_populates="record",
        order_by="VaccinationRecordCorrection.created_at",
        passive_deletes=True,
    )


class VaccinationRecordCorrection(Base):
    """Histórico imutável (append-only) de correcções a registos vacinais confirmados."""

    __tablename__ = "vaccination_record_corrections"
    __table_args__ = (
        CheckConstraint("length(trim(reason)) >= 5", name="reason_min_length"),
        Index("idx_vac_correction_record_time", "vaccination_record_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    vaccination_record_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("vaccination_records.id", ondelete="RESTRICT"),
        nullable=False,
    )
    corrected_by_professional_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("professional_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    previous_values_json: Mapped[str] = mapped_column(Text, nullable=False)
    new_values_json: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    record: Mapped[VaccinationRecord] = relationship(
        "VaccinationRecord",
        back_populates="corrections",
    )
    corrected_by: Mapped[ProfessionalProfile] = relationship(
        "ProfessionalProfile",
        foreign_keys=[corrected_by_professional_id],
    )


class QRAccessToken(Base):
    """Token opaco de partilha da carteira vacinal (docs/05 secção 3.14 / ADR-008).

    Armazena exclusivamente o hash SHA-256 (64 chars hex) de um token de 256 bits.
    Modo secundário por PIN de terceiros deliberadamente ausente (QR_ALLOW_THIRD_PARTY_PIN=False).
    """

    __tablename__ = "qr_access_tokens"
    __table_args__ = (
        CheckConstraint("length(token_hash) = 64", name="token_hash_sha256_len"),
        CheckConstraint("scope IN ('VACCINATION_WALLET')", name="scope"),
        CheckConstraint("verification_count >= 0", name="verification_count_non_negative"),
        Index("idx_qr_token_patient_active", "patient_id", "revoked_at", "expires_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("patient_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_by_user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    scope: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default="VACCINATION_WALLET",
        server_default=text("'VACCINATION_WALLET'"),
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    verification_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    patient: Mapped[PatientProfile] = relationship("PatientProfile", foreign_keys=[patient_id])
    created_by: Mapped[User] = relationship("User", foreign_keys=[created_by_user_id])
    revoked_by: Mapped[User | None] = relationship("User", foreign_keys=[revoked_by_user_id])