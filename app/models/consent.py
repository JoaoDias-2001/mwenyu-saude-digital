from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, utc_now

if TYPE_CHECKING:
    from app.models.user import User

CONSENT_TYPES = (
    "DATA_PROCESSING",
    "TELEMEDICINE",
    "EPIDEMIO_ANONYMIZED",
    "OFFLINE_LOCAL_CACHE",
)


class ConsentRecord(Base):
    """Registo imutável (append-only) de consentimentos informados (docs/05 secção 3.16)."""

    __tablename__ = "consent_records"
    __table_args__ = (
        CheckConstraint(
            "consent_type IN ('DATA_PROCESSING', 'TELEMEDICINE', "
            "'EPIDEMIO_ANONYMIZED', 'OFFLINE_LOCAL_CACHE')",
            name="consent_type",
        ),
        Index("idx_consent_user_type", "user_id", "consent_type", "recorded_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    consent_type: Mapped[str] = mapped_column(String(50), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(20), nullable=False)
    granted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )
    source_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)

    user: Mapped[User] = relationship(back_populates="consents")