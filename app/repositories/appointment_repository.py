from datetime import datetime
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session, joinedload

from app.models.appointment import (
    ACTIVE_APPOINTMENT_STATUSES,
    Appointment,
    ConsultationMessage,
    ProfessionalAvailability,
)
from app.models.user import PatientProfile, ProfessionalProfile, User


class AppointmentRepository:
    """Acesso a dados parametrizado para disponibilidades, consultas e mensagens (CP05)."""

    # --- Profissionais elegíveis ---

    @staticmethod
    def list_eligible_professionals(
        db: Session,
        *,
        health_unit_id: int | None = None,
        specialty: str | None = None,
    ) -> list[ProfessionalProfile]:
        stmt = (
            select(ProfessionalProfile)
            .join(ProfessionalProfile.user)
            .options(
                joinedload(ProfessionalProfile.user),
                joinedload(ProfessionalProfile.health_unit),
            )
            .where(
                ProfessionalProfile.is_verified.is_(True),
                User.is_active.is_(True),
                User.role == "PROFESSIONAL",
            )
        )
        if health_unit_id is not None:
            stmt = stmt.where(ProfessionalProfile.health_unit_id == health_unit_id)
        if specialty and specialty.strip():
            stmt = stmt.where(ProfessionalProfile.specialty.ilike(f"%{specialty.strip()}%"))
        stmt = stmt.order_by(asc(ProfessionalProfile.specialty), asc(User.full_name))
        return list(db.scalars(stmt).unique().all())

    # --- Disponibilidades ---

    @staticmethod
    def create_availability(
        db: Session,
        availability: ProfessionalAvailability,
    ) -> ProfessionalAvailability:
        db.add(availability)
        db.flush()
        return availability

    @staticmethod
    def get_availability_by_id(
        db: Session,
        availability_id: int,
    ) -> ProfessionalAvailability | None:
        stmt = (
            select(ProfessionalAvailability)
            .options(
                joinedload(ProfessionalAvailability.professional).joinedload(
                    ProfessionalProfile.user
                ),
                joinedload(ProfessionalAvailability.health_unit),
            )
            .where(ProfessionalAvailability.id == availability_id)
        )
        return db.scalar(stmt)

    @staticmethod
    def list_availabilities_for_professional(
        db: Session,
        professional_id: int,
        *,
        only_active: bool = False,
        from_utc: datetime | None = None,
        to_utc: datetime | None = None,
    ) -> list[ProfessionalAvailability]:
        stmt = (
            select(ProfessionalAvailability)
            .options(joinedload(ProfessionalAvailability.health_unit))
            .where(ProfessionalAvailability.professional_id == professional_id)
        )
        if only_active:
            stmt = stmt.where(ProfessionalAvailability.is_active.is_(True))
        if from_utc is not None:
            stmt = stmt.where(ProfessionalAvailability.ends_at > from_utc)
        if to_utc is not None:
            stmt = stmt.where(ProfessionalAvailability.starts_at < to_utc)
        stmt = stmt.order_by(asc(ProfessionalAvailability.starts_at))
        return list(db.scalars(stmt).all())

    @staticmethod
    def find_overlapping_availabilities(
        db: Session,
        *,
        professional_id: int,
        starts_at: datetime,
        ends_at: datetime,
        exclude_availability_id: int | None = None,
    ) -> list[ProfessionalAvailability]:
        stmt = select(ProfessionalAvailability).where(
            ProfessionalAvailability.professional_id == professional_id,
            ProfessionalAvailability.is_active.is_(True),
            ProfessionalAvailability.starts_at < ends_at,
            ProfessionalAvailability.ends_at > starts_at,
        )
        if exclude_availability_id is not None:
            stmt = stmt.where(ProfessionalAvailability.id != exclude_availability_id)
        return list(db.scalars(stmt).all())

    @staticmethod
    def has_active_appointments_for_availability(
        db: Session,
        availability_id: int,
    ) -> bool:
        stmt = (
            select(Appointment.id)
            .where(
                Appointment.availability_id == availability_id,
                Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
            )
            .limit(1)
        )
        return db.scalar(stmt) is not None

    # --- Consultas ---

    @staticmethod
    def create_appointment(db: Session, appointment: Appointment) -> Appointment:
        db.add(appointment)
        db.flush()
        return appointment

    @staticmethod
    def get_appointment_by_id(db: Session, appointment_id: int) -> Appointment | None:
        stmt = (
            select(Appointment)
            .options(
                joinedload(Appointment.patient).joinedload(PatientProfile.user),
                joinedload(Appointment.professional).joinedload(ProfessionalProfile.user),
                joinedload(Appointment.professional).joinedload(ProfessionalProfile.health_unit),
                joinedload(Appointment.health_unit),
                joinedload(Appointment.rescheduled_from),
                joinedload(Appointment.triage_session),
                joinedload(Appointment.messages).joinedload(ConsultationMessage.sender),
            )
            .where(Appointment.id == appointment_id)
        )
        return db.scalar(stmt)

    @staticmethod
    def get_appointment_by_code(db: Session, appointment_code: str) -> Appointment | None:
        stmt = select(Appointment).where(Appointment.appointment_code == appointment_code)
        return db.scalar(stmt)

    @staticmethod
    def get_appointment_by_client_operation_id(
        db: Session,
        client_operation_id: str,
    ) -> Appointment | None:
        stmt = select(Appointment).where(Appointment.client_operation_id == client_operation_id)
        return db.scalar(stmt)

    @staticmethod
    def find_conflicting_active_appointments(
        db: Session,
        *,
        professional_id: int,
        starts_at: datetime,
        ends_at: datetime,
        exclude_appointment_id: int | None = None,
    ) -> list[Appointment]:
        stmt = select(Appointment).where(
            Appointment.professional_id == professional_id,
            Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
            Appointment.scheduled_start_at < ends_at,
            Appointment.scheduled_end_at > starts_at,
        )
        if exclude_appointment_id is not None:
            stmt = stmt.where(Appointment.id != exclude_appointment_id)
        return list(db.scalars(stmt).all())

    @staticmethod
    def list_appointments_for_patient(
        db: Session,
        patient_id: int,
        *,
        status: str | None = None,
        limit: int = 100,
    ) -> list[Appointment]:
        stmt = (
            select(Appointment)
            .options(
                joinedload(Appointment.professional).joinedload(ProfessionalProfile.user),
                joinedload(Appointment.health_unit),
            )
            .where(Appointment.patient_id == patient_id)
        )
        if status:
            stmt = stmt.where(Appointment.status == status)
        stmt = stmt.order_by(desc(Appointment.scheduled_start_at), desc(Appointment.id)).limit(limit)
        return list(db.scalars(stmt).unique().all())

    @staticmethod
    def list_appointments_for_professional(
        db: Session,
        professional_id: int,
        *,
        status: str | None = None,
        limit: int = 100,
    ) -> list[Appointment]:
        stmt = (
            select(Appointment)
            .options(
                joinedload(Appointment.patient).joinedload(PatientProfile.user),
                joinedload(Appointment.health_unit),
            )
            .where(Appointment.professional_id == professional_id)
        )
        if status:
            stmt = stmt.where(Appointment.status == status)
        stmt = stmt.order_by(asc(Appointment.scheduled_start_at), desc(Appointment.id)).limit(limit)
        return list(db.scalars(stmt).unique().all())

    # --- Mensagens Assíncronas ---

    @staticmethod
    def create_message(db: Session, message: ConsultationMessage) -> ConsultationMessage:
        db.add(message)
        db.flush()
        return message

    @staticmethod
    def list_messages_for_appointment(
        db: Session,
        appointment_id: int,
    ) -> list[ConsultationMessage]:
        stmt = (
            select(ConsultationMessage)
            .options(joinedload(ConsultationMessage.sender))
            .where(ConsultationMessage.appointment_id == appointment_id)
            .order_by(asc(ConsultationMessage.created_at), asc(ConsultationMessage.id))
        )
        return list(db.scalars(stmt).all())