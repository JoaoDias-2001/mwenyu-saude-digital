from dataclasses import dataclass
from datetime import date, datetime, timedelta
import secrets

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import ensure_utc
from app.models.appointment import (
    Appointment,
    ConsultationMessage,
    ProfessionalAvailability,
)
from app.models.base import utc_now
from app.models.triage import TriageSession
from app.models.user import ProfessionalProfile, User
from app.repositories.appointment_repository import AppointmentRepository
from app.repositories.health_unit_repository import HealthUnitRepository
from app.repositories.user_repository import UserRepository
from app.schemas.appointment import (
    AppointmentCancelInput,
    AppointmentCreateInput,
    AppointmentObservationsInput,
    AppointmentRescheduleInput,
    AvailabilityCreateInput,
    AvailabilityUpdateInput,
    ConsultationMessageCreateInput,
)
from app.services.appointments.timezone_utils import (
    luanda_day_bounds_utc,
    luanda_to_utc,
    to_luanda,
)
from app.services.audit_service import AuditService
from app.services.exceptions import (
    ConflictDomainError,
    NotFoundDomainError,
    PermissionDomainError,
    ValidationDomainError,
)
from app.services.telemedicine.service import TelemedicineService

# Máquina de estados estrita do ciclo de vida da consulta (Fase 2)
ALLOWED_STATUS_TRANSITIONS: dict[str, set[str]] = {
    "REQUESTED": {"CONFIRMED", "CANCELLED", "RESCHEDULED"},
    "CONFIRMED": {"IN_PROGRESS", "CANCELLED", "RESCHEDULED", "NO_SHOW"},
    "IN_PROGRESS": {"COMPLETED", "CANCELLED"},
    "COMPLETED": set(),
    "CANCELLED": set(),
    "RESCHEDULED": set(),
    "NO_SHOW": set(),
}

MESSAGE_WRITABLE_STATUSES = {"REQUESTED", "CONFIRMED", "IN_PROGRESS"}


@dataclass(frozen=True)
class AvailableSlot:
    availability_id: int
    professional_id: int
    health_unit_id: int | None
    starts_at_utc: datetime
    ends_at_utc: datetime
    starts_at_luanda: datetime
    ends_at_luanda: datetime
    duration_minutes: int


def _generate_unique_appointment_code(db: Session) -> str:
    for _ in range(20):
        candidate = f"MW-APT-{secrets.token_hex(3).upper()}"
        if AppointmentRepository.get_appointment_by_code(db, candidate) is None:
            return candidate
    raise ConflictDomainError("Não foi possível gerar código único para a consulta.")


def _require_verified_professional(
    db: Session,
    actor: User,
    *,
    entity_type: str,
    entity_id: int | None = None,
    ip_address: str | None = None,
) -> ProfessionalProfile:
    if (
        actor.is_active
        and actor.role == "PROFESSIONAL"
        and actor.professional_profile is not None
        and actor.professional_profile.is_verified
    ):
        return actor.professional_profile

    AuditService.record_event(
        db,
        action="ACCESS_DENIED",
        entity_type=entity_type,
        entity_id=entity_id,
        outcome="DENIED",
        actor_user_id=actor.id,
        actor_role=actor.role,
        ip_address=ip_address,
        commit=True,
    )
    raise PermissionDomainError(
        "Operação permitida apenas a profissionais de saúde autenticados e verificados."
    )


def _find_matching_availability_for_slot(
    availabilities: list[ProfessionalAvailability],
    slot_start_utc: datetime,
) -> tuple[ProfessionalAvailability, datetime] | None:
    """Verifica se slot_start_utc coincide exactamente com um slot válido de uma disponibilidade."""
    for avail in availabilities:
        avail_start = ensure_utc(avail.starts_at)
        avail_end = ensure_utc(avail.ends_at)
        step = timedelta(minutes=avail.slot_duration_minutes)
        slot_end = slot_start_utc + step

        if slot_start_utc < avail_start or slot_end > avail_end:
            continue

        offset_seconds = int((slot_start_utc - avail_start).total_seconds())
        step_seconds = avail.slot_duration_minutes * 60
        if offset_seconds % step_seconds == 0:
            return avail, slot_end
    return None


class AppointmentService:
    """Motor de agendamento, gestão de disponibilidade e comunicação assíncrona (CP05)."""

    # ------------------------------------------------------------------
    # Disponibilidade do Profissional (Fase 4)
    # ------------------------------------------------------------------

    @staticmethod
    def create_availability(
        db: Session,
        *,
        actor: User,
        data: AvailabilityCreateInput,
        ip_address: str | None = None,
        now_utc: datetime | None = None,
    ) -> ProfessionalAvailability:
        prof = _require_verified_professional(
            db,
            actor,
            entity_type="ProfessionalAvailability",
            ip_address=ip_address,
        )
        now = ensure_utc(now_utc) if now_utc is not None else utc_now()
        starts_utc = luanda_to_utc(data.starts_at)
        ends_utc = luanda_to_utc(data.ends_at)

        if starts_utc < now:
            raise ValidationDomainError(
                "Não é possível criar períodos de disponibilidade no passado."
            )

        unit_id = data.health_unit_id if data.health_unit_id is not None else prof.health_unit_id
        if unit_id is not None:
            unit = HealthUnitRepository.get_by_id(db, unit_id)
            if unit is None or not unit.is_active:
                raise ValidationDomainError("Unidade sanitária inválida ou inactiva.")

        overlapping = AppointmentRepository.find_overlapping_availabilities(
            db,
            professional_id=prof.id,
            starts_at=starts_utc,
            ends_at=ends_utc,
        )
        if overlapping:
            raise ConflictDomainError(
                "O período indicado sobrepõe-se a uma disponibilidade activa já existente."
            )

        availability = ProfessionalAvailability(
            professional_id=prof.id,
            health_unit_id=unit_id,
            starts_at=starts_utc,
            ends_at=ends_utc,
            slot_duration_minutes=data.slot_duration_minutes,
            is_active=True,
            notes=data.notes,
        )
        AppointmentRepository.create_availability(db, availability)

        AuditService.record_event(
            db,
            action="AVAILABILITY_CREATED",
            entity_type="ProfessionalAvailability",
            entity_id=availability.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={
                "starts_at": starts_utc.isoformat(),
                "ends_at": ends_utc.isoformat(),
                "slot_duration_minutes": availability.slot_duration_minutes,
            },
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(availability)
        return availability

    @staticmethod
    def update_availability(
        db: Session,
        *,
        actor: User,
        availability_id: int,
        data: AvailabilityUpdateInput,
        ip_address: str | None = None,
        now_utc: datetime | None = None,
    ) -> ProfessionalAvailability:
        prof = _require_verified_professional(
            db,
            actor,
            entity_type="ProfessionalAvailability",
            entity_id=availability_id,
            ip_address=ip_address,
        )
        availability = AppointmentRepository.get_availability_by_id(db, availability_id)
        if availability is None:
            raise NotFoundDomainError("Período de disponibilidade não encontrado.")

        if availability.professional_id != prof.id:
            AuditService.record_event(
                db,
                action="IDOR_ACCESS_DENIED",
                entity_type="ProfessionalAvailability",
                entity_id=availability.id,
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError(
                "Não tem permissão para alterar a disponibilidade de outro profissional."
            )

        if AppointmentRepository.has_active_appointments_for_availability(db, availability.id):
            raise ConflictDomainError(
                "Não é possível editar um período que já possui consultas activas associadas."
            )

        now = ensure_utc(now_utc) if now_utc is not None else utc_now()
        starts_utc = luanda_to_utc(data.starts_at)
        ends_utc = luanda_to_utc(data.ends_at)
        if starts_utc < now:
            raise ValidationDomainError("O período de disponibilidade não pode iniciar no passado.")

        if data.is_active:
            overlapping = AppointmentRepository.find_overlapping_availabilities(
                db,
                professional_id=prof.id,
                starts_at=starts_utc,
                ends_at=ends_utc,
                exclude_availability_id=availability.id,
            )
            if overlapping:
                raise ConflictDomainError(
                    "O novo intervalo sobrepõe-se a outra disponibilidade activa."
                )

        availability.starts_at = starts_utc
        availability.ends_at = ends_utc
        availability.slot_duration_minutes = data.slot_duration_minutes
        availability.is_active = data.is_active
        availability.notes = data.notes
        if data.health_unit_id is not None:
            unit = HealthUnitRepository.get_by_id(db, data.health_unit_id)
            if unit is None or not unit.is_active:
                raise ValidationDomainError("Unidade sanitária inválida ou inactiva.")
            availability.health_unit_id = unit.id

        AuditService.record_event(
            db,
            action="AVAILABILITY_UPDATED",
            entity_type="ProfessionalAvailability",
            entity_id=availability.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={"is_active": availability.is_active},
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(availability)
        return availability

    @staticmethod
    def deactivate_availability(
        db: Session,
        *,
        actor: User,
        availability_id: int,
        ip_address: str | None = None,
    ) -> ProfessionalAvailability:
        prof = _require_verified_professional(
            db,
            actor,
            entity_type="ProfessionalAvailability",
            entity_id=availability_id,
            ip_address=ip_address,
        )
        availability = AppointmentRepository.get_availability_by_id(db, availability_id)
        if availability is None:
            raise NotFoundDomainError("Período de disponibilidade não encontrado.")

        if availability.professional_id != prof.id:
            AuditService.record_event(
                db,
                action="IDOR_ACCESS_DENIED",
                entity_type="ProfessionalAvailability",
                entity_id=availability.id,
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError(
                "Não tem permissão para desactivar a disponibilidade de outro profissional."
            )

        availability.is_active = False
        AuditService.record_event(
            db,
            action="AVAILABILITY_DEACTIVATED",
            entity_type="ProfessionalAvailability",
            entity_id=availability.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(availability)
        return availability

    @staticmethod
    def list_professional_availabilities(
        db: Session,
        *,
        actor: User,
        ip_address: str | None = None,
    ) -> list[ProfessionalAvailability]:
        prof = _require_verified_professional(
            db,
            actor,
            entity_type="ProfessionalAvailability",
            ip_address=ip_address,
        )
        return AppointmentRepository.list_availabilities_for_professional(db, prof.id)

    # ------------------------------------------------------------------
    # Consulta de Profissionais Elegíveis e Cálculo de Slots (Fase 2/3)
    # ------------------------------------------------------------------

    @staticmethod
    def list_eligible_professionals(
        db: Session,
        *,
        health_unit_id: int | None = None,
        specialty: str | None = None,
    ) -> list[ProfessionalProfile]:
        return AppointmentRepository.list_eligible_professionals(
            db,
            health_unit_id=health_unit_id,
            specialty=specialty,
        )

    @staticmethod
    def get_available_slots(
        db: Session,
        *,
        professional_id: int,
        target_date_luanda: date | None = None,
        now_utc: datetime | None = None,
    ) -> list[AvailableSlot]:
        prof = UserRepository.get_professional_by_id(db, professional_id)
        if prof is None or not prof.is_verified or prof.user is None or not prof.user.is_active:
            return []

        now = ensure_utc(now_utc) if now_utc is not None else utc_now()
        if target_date_luanda is not None:
            window_from, window_to = luanda_day_bounds_utc(target_date_luanda)
        else:
            window_from = now
            window_to = now + timedelta(days=30)

        availabilities = AppointmentRepository.list_availabilities_for_professional(
            db,
            prof.id,
            only_active=True,
            from_utc=window_from,
            to_utc=window_to,
        )
        if not availabilities:
            return []

        occupied = AppointmentRepository.find_conflicting_active_appointments(
            db,
            professional_id=prof.id,
            starts_at=min(ensure_utc(a.starts_at) for a in availabilities),
            ends_at=max(ensure_utc(a.ends_at) for a in availabilities),
        )
        occupied_intervals = [
            (ensure_utc(apt.scheduled_start_at), ensure_utc(apt.scheduled_end_at))
            for apt in occupied
        ]

        slots: list[AvailableSlot] = []
        for avail in availabilities:
            cursor = ensure_utc(avail.starts_at)
            avail_end = ensure_utc(avail.ends_at)
            step = timedelta(minutes=avail.slot_duration_minutes)

            while cursor + step <= avail_end:
                slot_end = cursor + step
                in_requested_day = (
                    target_date_luanda is None
                    or to_luanda(cursor).date() == target_date_luanda
                )
                is_future = cursor > now
                has_conflict = any(
                    cursor < occ_end and slot_end > occ_start
                    for occ_start, occ_end in occupied_intervals
                )

                if in_requested_day and is_future and not has_conflict:
                    slots.append(
                        AvailableSlot(
                            availability_id=avail.id,
                            professional_id=prof.id,
                            health_unit_id=avail.health_unit_id or prof.health_unit_id,
                            starts_at_utc=cursor,
                            ends_at_utc=slot_end,
                            starts_at_luanda=to_luanda(cursor),
                            ends_at_luanda=to_luanda(slot_end),
                            duration_minutes=avail.slot_duration_minutes,
                        )
                    )
                cursor = slot_end

        slots.sort(key=lambda item: item.starts_at_utc)
        return slots

    # ------------------------------------------------------------------
    # Criação de Marcação com Prevenção Transaccional de Dupla Marcação
    # ------------------------------------------------------------------

    @staticmethod
    def create_appointment(
        db: Session,
        *,
        actor: User,
        data: AppointmentCreateInput,
        ip_address: str | None = None,
        now_utc: datetime | None = None,
    ) -> Appointment:
        if actor.role != "PATIENT" or not actor.is_active or actor.patient_profile is None:
            AuditService.record_event(
                db,
                action="ACCESS_DENIED",
                entity_type="Appointment",
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError("Apenas pacientes autenticados podem solicitar consultas.")

        if data.client_operation_id:
            existing = AppointmentRepository.get_appointment_by_client_operation_id(
                db, data.client_operation_id
            )
            if existing is not None:
                if existing.patient_id != actor.patient_profile.id:
                    raise ConflictDomainError("Identificador de operação já utilizado.")
                return existing

        prof = UserRepository.get_professional_by_id(db, data.professional_id)
        if prof is None or not prof.is_verified or prof.user is None or not prof.user.is_active:
            raise ValidationDomainError(
                "O profissional seleccionado não está verificado ou disponível para marcação."
            )

        if data.triage_session_id is not None:
            triage_session = db.get(TriageSession, data.triage_session_id)
            if triage_session is None or triage_session.patient_id != actor.patient_profile.id:
                raise PermissionDomainError(
                    "A triagem indicada não existe ou não pertence ao paciente autenticado."
                )

        now = ensure_utc(now_utc) if now_utc is not None else utc_now()
        slot_start_utc = luanda_to_utc(data.scheduled_start_at)
        if slot_start_utc <= now:
            raise ValidationDomainError("Não é possível agendar uma consulta para uma data passada.")

        availabilities = AppointmentRepository.list_availabilities_for_professional(
            db,
            prof.id,
            only_active=True,
            from_utc=slot_start_utc,
            to_utc=slot_start_utc + timedelta(hours=2),
        )
        matched = _find_matching_availability_for_slot(availabilities, slot_start_utc)
        if matched is None:
            raise ValidationDomainError(
                "O horário seleccionado não corresponde a uma disponibilidade activa do profissional."
            )
        availability, slot_end_utc = matched

        conflicts = AppointmentRepository.find_conflicting_active_appointments(
            db,
            professional_id=prof.id,
            starts_at=slot_start_utc,
            ends_at=slot_end_utc,
        )
        if conflicts:
            raise ConflictDomainError(
                "Este horário já foi reservado. Escolha outro horário disponível."
            )

        appointment = Appointment(
            appointment_code=_generate_unique_appointment_code(db),
            client_operation_id=data.client_operation_id,
            patient_id=actor.patient_profile.id,
            professional_id=prof.id,
            health_unit_id=availability.health_unit_id or prof.health_unit_id,
            availability_id=availability.id,
            triage_session_id=data.triage_session_id,
            scheduled_start_at=slot_start_utc,
            scheduled_end_at=slot_end_utc,
            duration_minutes=availability.slot_duration_minutes,
            consultation_type=data.consultation_type,
            status="REQUESTED",
            reason_summary=data.reason_summary,
        )

        try:
            AppointmentRepository.create_appointment(db, appointment)
            AuditService.record_event(
                db,
                action="APPOINTMENT_CREATED",
                entity_type="Appointment",
                entity_id=appointment.id,
                outcome="SUCCESS",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={
                    "appointment_code": appointment.appointment_code,
                    "professional_id": prof.id,
                    "consultation_type": appointment.consultation_type,
                    "scheduled_start_at": slot_start_utc.isoformat(),
                },
                ip_address=ip_address,
            )
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise ConflictDomainError(
                "Este horário acabou de ser reservado por outro pedido. Escolha outro horário."
            ) from exc
        except Exception:
            db.rollback()
            raise

        db.refresh(appointment)
        return appointment

    # ------------------------------------------------------------------
    # Consulta e Isolamento de Marcações (IDOR / RBAC)
    # ------------------------------------------------------------------

    @staticmethod
    def get_appointment_for_actor(
        db: Session,
        *,
        actor: User,
        appointment_id: int,
        ip_address: str | None = None,
    ) -> Appointment:
        appointment = AppointmentRepository.get_appointment_by_id(db, appointment_id)
        if appointment is None:
            raise NotFoundDomainError("Consulta não encontrada.")

        if not TelemedicineService.is_authorized_participant(appointment, actor):
            AuditService.record_event(
                db,
                action="IDOR_ACCESS_DENIED",
                entity_type="Appointment",
                entity_id=appointment.id,
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError("Sem permissão para aceder aos detalhes desta consulta.")

        return appointment

    @staticmethod
    def list_appointments_for_actor(
        db: Session,
        *,
        actor: User,
        status: str | None = None,
    ) -> list[Appointment]:
        if actor.role == "PATIENT" and actor.patient_profile is not None:
            return AppointmentRepository.list_appointments_for_patient(
                db, actor.patient_profile.id, status=status
            )
        if (
            actor.role == "PROFESSIONAL"
            and actor.professional_profile is not None
            and actor.professional_profile.is_verified
        ):
            return AppointmentRepository.list_appointments_for_professional(
                db, actor.professional_profile.id, status=status
            )
        raise PermissionDomainError("Sem permissão para consultar esta lista de consultas.")

    # ------------------------------------------------------------------
    # Transições de Estado Controladas (Fase 2 / Fase 4)
    # ------------------------------------------------------------------

    @staticmethod
    def _transition_by_professional(
        db: Session,
        *,
        actor: User,
        appointment_id: int,
        target_status: str,
        audit_action: str,
        observations: str | None = None,
        video_url: str | None = None,
        auto_generate_video_link: bool = False,
        ip_address: str | None = None,
    ) -> Appointment:
        prof = _require_verified_professional(
            db,
            actor,
            entity_type="Appointment",
            entity_id=appointment_id,
            ip_address=ip_address,
        )
        appointment = AppointmentRepository.get_appointment_by_id(db, appointment_id)
        if appointment is None:
            raise NotFoundDomainError("Consulta não encontrada.")

        if appointment.professional_id != prof.id:
            AuditService.record_event(
                db,
                action="IDOR_ACCESS_DENIED",
                entity_type="Appointment",
                entity_id=appointment.id,
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError(
                "Não tem permissão para alterar consultas de outro profissional."
            )

        if target_status not in ALLOWED_STATUS_TRANSITIONS.get(appointment.status, set()):
            raise ValidationDomainError(
                f"Transição inválida do estado {appointment.status} para {target_status}."
            )

        now = utc_now()
        previous_status = appointment.status
        appointment.status = target_status

        if target_status == "CONFIRMED":
            appointment.confirmed_at = now
            if video_url:
                validated = TelemedicineService.validate_video_url(video_url)
                appointment.video_meeting_url = validated.normalized_url
                appointment.video_provider = validated.provider_domain
                appointment.video_url_updated_by_user_id = actor.id
                appointment.video_url_updated_at = now
                appointment.video_unavailable = False
            elif (
                auto_generate_video_link
                and appointment.consultation_type == "TELECONSULTA"
                and not appointment.video_meeting_url
                and not appointment.video_unavailable
            ):
                generated = TelemedicineService.generate_default_video_link(
                    appointment.appointment_code
                )
                appointment.video_meeting_url = generated.normalized_url
                appointment.video_provider = generated.provider_domain
                appointment.video_url_updated_by_user_id = actor.id
                appointment.video_url_updated_at = now
        elif target_status == "IN_PROGRESS":
            appointment.started_at = now
        elif target_status == "COMPLETED":
            appointment.completed_at = now
            if observations is not None:
                appointment.professional_observations = observations.strip() or None

        AuditService.record_event(
            db,
            action=audit_action,
            entity_type="Appointment",
            entity_id=appointment.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={
                "appointment_code": appointment.appointment_code,
                "from_status": previous_status,
                "to_status": target_status,
            },
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(appointment)
        return appointment

    @classmethod
    def confirm_appointment(
        cls,
        db: Session,
        *,
        actor: User,
        appointment_id: int,
        video_url: str | None = None,
        auto_generate_video_link: bool = True,
        ip_address: str | None = None,
    ) -> Appointment:
        return cls._transition_by_professional(
            db,
            actor=actor,
            appointment_id=appointment_id,
            target_status="CONFIRMED",
            audit_action="APPOINTMENT_CONFIRMED",
            video_url=video_url,
            auto_generate_video_link=auto_generate_video_link,
            ip_address=ip_address,
        )

    @classmethod
    def start_appointment(
        cls,
        db: Session,
        *,
        actor: User,
        appointment_id: int,
        ip_address: str | None = None,
    ) -> Appointment:
        return cls._transition_by_professional(
            db,
            actor=actor,
            appointment_id=appointment_id,
            target_status="IN_PROGRESS",
            audit_action="APPOINTMENT_STARTED",
            ip_address=ip_address,
        )

    @classmethod
    def complete_appointment(
        cls,
        db: Session,
        *,
        actor: User,
        appointment_id: int,
        observations: str | None = None,
        ip_address: str | None = None,
    ) -> Appointment:
        return cls._transition_by_professional(
            db,
            actor=actor,
            appointment_id=appointment_id,
            target_status="COMPLETED",
            audit_action="APPOINTMENT_COMPLETED",
            observations=observations,
            ip_address=ip_address,
        )

    @classmethod
    def mark_no_show(
        cls,
        db: Session,
        *,
        actor: User,
        appointment_id: int,
        ip_address: str | None = None,
    ) -> Appointment:
        return cls._transition_by_professional(
            db,
            actor=actor,
            appointment_id=appointment_id,
            target_status="NO_SHOW",
            audit_action="APPOINTMENT_NO_SHOW",
            ip_address=ip_address,
        )

    @staticmethod
    def update_professional_observations(
        db: Session,
        *,
        actor: User,
        appointment_id: int,
        data: AppointmentObservationsInput,
        ip_address: str | None = None,
    ) -> Appointment:
        prof = _require_verified_professional(
            db,
            actor,
            entity_type="Appointment",
            entity_id=appointment_id,
            ip_address=ip_address,
        )
        appointment = AppointmentRepository.get_appointment_by_id(db, appointment_id)
        if appointment is None:
            raise NotFoundDomainError("Consulta não encontrada.")
        if appointment.professional_id != prof.id:
            raise PermissionDomainError(
                "Não tem permissão para registar observações em consultas de outro profissional."
            )
        if appointment.status in {"CANCELLED", "RESCHEDULED"}:
            raise ValidationDomainError(
                "Não é possível alterar observações de uma consulta cancelada ou reagendada."
            )

        appointment.professional_observations = data.professional_observations
        AuditService.record_event(
            db,
            action="APPOINTMENT_OBSERVATIONS_UPDATED",
            entity_type="Appointment",
            entity_id=appointment.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={"appointment_code": appointment.appointment_code},
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(appointment)
        return appointment

    # ------------------------------------------------------------------
    # Cancelamento e Reagendamento Rastreável (CT-APT-05 / CT-APT-06)
    # ------------------------------------------------------------------

    @staticmethod
    def cancel_appointment(
        db: Session,
        *,
        actor: User,
        appointment_id: int,
        data: AppointmentCancelInput,
        ip_address: str | None = None,
    ) -> Appointment:
        appointment = AppointmentService.get_appointment_for_actor(
            db,
            actor=actor,
            appointment_id=appointment_id,
            ip_address=ip_address,
        )
        if "CANCELLED" not in ALLOWED_STATUS_TRANSITIONS.get(appointment.status, set()):
            raise ValidationDomainError(
                f"Não é possível cancelar uma consulta no estado {appointment.status}."
            )

        previous_status = appointment.status
        appointment.status = "CANCELLED"
        appointment.cancelled_at = utc_now()
        appointment.cancelled_by_user_id = actor.id
        appointment.cancellation_reason = data.cancellation_reason

        AuditService.record_event(
            db,
            action="APPOINTMENT_CANCELLED",
            entity_type="Appointment",
            entity_id=appointment.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={
                "appointment_code": appointment.appointment_code,
                "from_status": previous_status,
            },
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(appointment)
        return appointment

    @staticmethod
    def reschedule_appointment(
        db: Session,
        *,
        actor: User,
        appointment_id: int,
        data: AppointmentRescheduleInput,
        ip_address: str | None = None,
        now_utc: datetime | None = None,
    ) -> Appointment:
        original = AppointmentService.get_appointment_for_actor(
            db,
            actor=actor,
            appointment_id=appointment_id,
            ip_address=ip_address,
        )
        if "RESCHEDULED" not in ALLOWED_STATUS_TRANSITIONS.get(original.status, set()):
            raise ValidationDomainError(
                f"Não é possível reagendar uma consulta no estado {original.status}."
            )

        now = ensure_utc(now_utc) if now_utc is not None else utc_now()
        new_start_utc = luanda_to_utc(data.new_scheduled_start_at)
        if new_start_utc <= now:
            raise ValidationDomainError("O novo horário da consulta deve estar no futuro.")

        if new_start_utc == ensure_utc(original.scheduled_start_at):
            raise ValidationDomainError("Seleccione um horário diferente do horário actual.")

        availabilities = AppointmentRepository.list_availabilities_for_professional(
            db,
            original.professional_id,
            only_active=True,
            from_utc=new_start_utc,
            to_utc=new_start_utc + timedelta(hours=2),
        )
        matched = _find_matching_availability_for_slot(availabilities, new_start_utc)
        if matched is None:
            raise ValidationDomainError(
                "O novo horário seleccionado não está dentro da disponibilidade activa do profissional."
            )
        new_availability, new_end_utc = matched

        conflicts = AppointmentRepository.find_conflicting_active_appointments(
            db,
            professional_id=original.professional_id,
            starts_at=new_start_utc,
            ends_at=new_end_utc,
            exclude_appointment_id=original.id,
        )
        if conflicts:
            raise ConflictDomainError("O novo horário escolhido já se encontra ocupado.")

        new_status = "CONFIRMED" if actor.role == "PROFESSIONAL" else "REQUESTED"
        new_appointment = Appointment(
            appointment_code=_generate_unique_appointment_code(db),
            patient_id=original.patient_id,
            professional_id=original.professional_id,
            health_unit_id=new_availability.health_unit_id or original.health_unit_id,
            availability_id=new_availability.id,
            triage_session_id=original.triage_session_id,
            rescheduled_from_id=original.id,
            scheduled_start_at=new_start_utc,
            scheduled_end_at=new_end_utc,
            duration_minutes=new_availability.slot_duration_minutes,
            consultation_type=original.consultation_type,
            status=new_status,
            confirmed_at=now if new_status == "CONFIRMED" else None,
            reason_summary=original.reason_summary,
        )

        try:
            original.status = "RESCHEDULED"
            original.cancelled_at = now
            original.cancelled_by_user_id = actor.id
            original.cancellation_reason = data.reason or "Reagendada"
            db.flush()

            AppointmentRepository.create_appointment(db, new_appointment)
            AuditService.record_event(
                db,
                action="APPOINTMENT_RESCHEDULED",
                entity_type="Appointment",
                entity_id=new_appointment.id,
                outcome="SUCCESS",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={
                    "original_appointment_id": original.id,
                    "original_code": original.appointment_code,
                    "new_code": new_appointment.appointment_code,
                    "new_start_at": new_start_utc.isoformat(),
                },
                ip_address=ip_address,
            )
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise ConflictDomainError(
                "O novo horário acabou de ser ocupado. Escolha outro horário disponível."
            ) from exc
        except Exception:
            db.rollback()
            raise

        db.refresh(new_appointment)
        return new_appointment

    # ------------------------------------------------------------------
    # Comunicação Assíncrona Interna (Fase 6 — ADR-006)
    # ------------------------------------------------------------------

    @staticmethod
    def list_messages(
        db: Session,
        *,
        actor: User,
        appointment_id: int,
        ip_address: str | None = None,
    ) -> list[ConsultationMessage]:
        AppointmentService.get_appointment_for_actor(
            db,
            actor=actor,
            appointment_id=appointment_id,
            ip_address=ip_address,
        )
        return AppointmentRepository.list_messages_for_appointment(db, appointment_id)

    @staticmethod
    def send_message(
        db: Session,
        *,
        actor: User,
        appointment_id: int,
        data: ConsultationMessageCreateInput,
        ip_address: str | None = None,
    ) -> ConsultationMessage:
        appointment = AppointmentService.get_appointment_for_actor(
            db,
            actor=actor,
            appointment_id=appointment_id,
            ip_address=ip_address,
        )
        if appointment.status not in MESSAGE_WRITABLE_STATUSES:
            raise ValidationDomainError(
                "O envio de novas mensagens está encerrado para consultas concluídas ou canceladas."
            )

        message = ConsultationMessage(
            appointment_id=appointment.id,
            sender_user_id=actor.id,
            sender_role=actor.role,
            body=data.body,
        )
        AppointmentRepository.create_message(db, message)

        # Nunca registar o conteúdo textual da mensagem em AuditLog
        AuditService.record_event(
            db,
            action="CONSULTATION_MESSAGE_SENT",
            entity_type="ConsultationMessage",
            entity_id=message.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={
                "appointment_id": appointment.id,
                "body_length": len(message.body),
            },
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(message)
        return message