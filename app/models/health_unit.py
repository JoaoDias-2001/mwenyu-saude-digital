from __future__ import annotations

from typing import TYPE_CHECKING
from sqlalchemy import Boolean, CheckConstraint, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.user import PatientProfile, ProfessionalProfile

HEALTH_UNIT_TYPES = (
    "POSTO_SAUDE",
    "CENTRO_SAUDE",
    "HOSPITAL_MUNICIPAL",
    "HOSPITAL_PROVINCIAL",
    "OUTRO",
)


class HealthUnit(TimestampMixin, Base):
    """Catálogo de unidades sanitárias angolanas (docs/05 secção 3.2)."""

    __tablename__ = "health_units"
    __table_args__ = (
        CheckConstraint(
            "unit_type IN ('POSTO_SAUDE', 'CENTRO_SAUDE', 'HOSPITAL_MUNICIPAL', "
            "'HOSPITAL_PROVINCIAL', 'OUTRO')",
            name="unit_type",
        ),
        Index("idx_health_unit_geo", "province", "municipality", "is_active"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    unit_type: Mapped[str] = mapped_column(String(40), nullable=False)
    province: Mapped[str] = mapped_column(String(80), nullable=False)
    municipality: Mapped[str] = mapped_column(String(80), nullable=False)
    commune: Mapped[str | None] = mapped_column(String(80), nullable=True)
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )

    professionals: Mapped[list[ProfessionalProfile]] = relationship(
        back_populates="health_unit",
        passive_deletes=True,
    )
    patients: Mapped[list[PatientProfile]] = relationship(
        back_populates="default_health_unit",
        passive_deletes=True,
    )