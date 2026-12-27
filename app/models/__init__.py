"""Modelos ORM SQLAlchemy 2 registados na metadata central."""

from app.models.appointment import (
    Appointment,
    ConsultationMessage,
    ProfessionalAvailability,
)
from app.models.audit import AuditLog
from app.models.base import Base, TimestampMixin
from app.models.consent import ConsentRecord
from app.models.epidemiology import (
    EpidemiologyAccessGrant,
    EpidemiologyCondition,
    EpidemiologyOccurrence,
)
from app.models.health_unit import HealthUnit
from app.models.session import UserSession
from app.models.sync import SyncOperationReceipt
from app.models.triage import TriageAnswer, TriageResult, TriageRule, TriageSession
from app.models.user import PatientProfile, ProfessionalProfile, User
from app.models.vaccination import (
    QRAccessToken,
    VaccinationRecord,
    VaccinationRecordCorrection,
    VaccineCatalog,
)

__all__ = [
    "Appointment",
    "AuditLog",
    "Base",
    "ConsentRecord",
    "ConsultationMessage",
    "EpidemiologyAccessGrant",
    "EpidemiologyCondition",
    "EpidemiologyOccurrence",
    "HealthUnit",
    "PatientProfile",
    "ProfessionalAvailability",
    "ProfessionalProfile",
    "QRAccessToken",
    "SyncOperationReceipt",
    "TimestampMixin",
    "TriageAnswer",
    "TriageResult",
    "TriageRule",
    "TriageSession",
    "User",
    "UserSession",
    "VaccinationRecord",
    "VaccinationRecordCorrection",
    "VaccineCatalog",
]
