"""Modelos ORM SQLAlchemy 2 registados na metadata central."""

from app.models.appointment import (
    Appointment,
    ConsultationMessage,
    ProfessionalAvailability,
)
from app.models.audit import AuditLog
from app.models.base import Base, TimestampMixin
from app.models.consent import ConsentRecord
from app.models.health_unit import HealthUnit
from app.models.session import UserSession
from app.models.triage import TriageAnswer, TriageResult, TriageRule, TriageSession
from app.models.user import PatientProfile, ProfessionalProfile, User

__all__ = [
    "Appointment",
    "AuditLog",
    "Base",
    "ConsentRecord",
    "ConsultationMessage",
    "HealthUnit",
    "PatientProfile",
    "ProfessionalAvailability",
    "ProfessionalProfile",
    "TimestampMixin",
    "TriageAnswer",
    "TriageResult",
    "TriageRule",
    "TriageSession",
    "User",
    "UserSession",
]