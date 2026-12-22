from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import (
    Appointment,
    ConsultationMessage,
    HealthUnit,
    PatientProfile,
    ProfessionalAvailability,
    ProfessionalProfile,
    User,
)


def _create_base_actors(db_session):
    unit = HealthUnit(
        code="HU-CP05-01",
        name="Centro Saúde Demo Telemedicina",
        unit_type="CENTRO_SAUDE",
        province="Luanda",
        municipality="Kilamba Kiaxi",
    )
    db_session.add(unit)
    db_session.flush()

    patient_user = User(
        full_name="Paciente Demo CP05",
        phone="+244930000001",
        password_hash="$argon2id$demo-placeholder",
        role="PATIENT",
    )
    prof_user = User(
        full_name="Dr. Demo CP05",
        phone="+244930000002",
        password_hash="$argon2id$demo-placeholder",
        role="PROFESSIONAL",
    )
    db_session.add_all([patient_user, prof_user])
    db_session.flush()

    patient = PatientProfile(
        user_id=patient_user.id,
        patient_code="MW-PAT-CP0501",
        date_of_birth=date(1996, 4, 12),
        sex="F",
        province="Luanda",
        municipality="Kilamba Kiaxi",
        default_health_unit_id=unit.id,
    )
    professional = ProfessionalProfile(
        user_id=prof_user.id,
        license_number="ORMED-CP05-001",
        specialty="Medicina Geral",
        health_unit_id=unit.id,
        is_verified=True,
    )
    db_session.add_all([patient, professional])
    db_session.commit()
    return unit, patient_user, prof_user, patient, professional


def test_cp05_domain_graph_and_reschedule_traceability(db_session):
    """Valida criação e relações entre disponibilidade, consulta, reagendamento e mensagens."""
    unit, patient_user, prof_user, patient, professional = _create_base_actors(db_session)

    start_window = datetime(2027, 1, 10, 8, 0, tzinfo=timezone.utc)
    end_window = datetime(2027, 1, 10, 12, 0, tzinfo=timezone.utc)

    availability = ProfessionalAvailability(
        professional_id=professional.id,
        health_unit_id=unit.id,
        starts_at=start_window,
        ends_at=end_window,
        slot_duration_minutes=30,
        is_active=True,
    )
    db_session.add(availability)
    db_session.flush()

    original = Appointment(
        appointment_code="MW-APT-000001",
        patient_id=patient.id,
        professional_id=professional.id,
        health_unit_id=unit.id,
        availability_id=availability.id,
        scheduled_start_at=start_window,
        scheduled_end_at=start_window + timedelta(minutes=30),
        duration_minutes=30,
        consultation_type="TELECONSULTA",
        status="RESCHEDULED",
    )
    db_session.add(original)
    db_session.flush()

    rescheduled = Appointment(
        appointment_code="MW-APT-000002",
        patient_id=patient.id,
        professional_id=professional.id,
        health_unit_id=unit.id,
        availability_id=availability.id,
        rescheduled_from_id=original.id,
        scheduled_start_at=start_window + timedelta(minutes=30),
        scheduled_end_at=start_window + timedelta(minutes=60),
        duration_minutes=30,
        consultation_type="TELECONSULTA",
        status="CONFIRMED",
        video_meeting_url="https://meet.jit.si/mwenyu-demo-room-002",
        video_provider="meet.jit.si",
        video_url_updated_by_user_id=prof_user.id,
    )
    db_session.add(rescheduled)
    db_session.flush()

    msg = ConsultationMessage(
        appointment_id=rescheduled.id,
        sender_user_id=patient_user.id,
        sender_role="PATIENT",
        body="Bom dia doutor, confirmo disponibilidade para a teleconsulta.",
    )
    db_session.add(msg)
    db_session.commit()
    db_session.expire_all()

    loaded = db_session.get(Appointment, rescheduled.id)
    assert loaded is not None
    assert loaded.rescheduled_from_id == original.id
    assert len(loaded.messages) == 1
    assert loaded.messages[0].sender_role == "PATIENT"
    assert db_session.execute(text("PRAGMA integrity_check;")).scalar() == "ok"


def test_partial_unique_index_prevents_double_booking_and_releases_on_cancel(db_session):
    """Confirma prevenção de dupla marcação na BD e libertação automática após cancelamento."""
    unit, _, _, patient, professional = _create_base_actors(db_session)
    slot_start = datetime(2027, 1, 15, 9, 0, tzinfo=timezone.utc)
    slot_end = slot_start + timedelta(minutes=30)

    first = Appointment(
        appointment_code="MW-APT-SLOT01",
        patient_id=patient.id,
        professional_id=professional.id,
        health_unit_id=unit.id,
        scheduled_start_at=slot_start,
        scheduled_end_at=slot_end,
        duration_minutes=30,
        status="REQUESTED",
    )
    db_session.add(first)
    db_session.commit()

    # Segunda marcação activa no mesmo slot deve falhar no índice único parcial do SQLite
    duplicate = Appointment(
        appointment_code="MW-APT-SLOT02",
        patient_id=patient.id,
        professional_id=professional.id,
        health_unit_id=unit.id,
        scheduled_start_at=slot_start,
        scheduled_end_at=slot_end,
        duration_minutes=30,
        status="CONFIRMED",
    )
    db_session.add(duplicate)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # Após cancelar a primeira, o mesmo slot volta a ficar livre para nova marcação
    first_reloaded = db_session.get(Appointment, first.id)
    assert first_reloaded is not None
    first_reloaded.status = "CANCELLED"
    db_session.commit()

    rebooked = Appointment(
        appointment_code="MW-APT-SLOT03",
        patient_id=patient.id,
        professional_id=professional.id,
        health_unit_id=unit.id,
        scheduled_start_at=slot_start,
        scheduled_end_at=slot_end,
        duration_minutes=30,
        status="REQUESTED",
    )
    db_session.add(rebooked)
    db_session.commit()
    assert rebooked.id is not None


def test_cp05_check_constraints_and_delete_policies(db_session):
    """Valida restrições CHECK e políticas ON DELETE RESTRICT/CASCADE das tabelas CP05."""
    unit, patient_user, _, patient, professional = _create_base_actors(db_session)
    base_time = datetime(2027, 2, 1, 10, 0, tzinfo=timezone.utc)

    # 1. Disponibilidade com fim anterior ao início -> rejeitada
    db_session.add(
        ProfessionalAvailability(
            professional_id=professional.id,
            starts_at=base_time,
            ends_at=base_time - timedelta(minutes=10),
            slot_duration_minutes=30,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # 2. Estado de consulta inválido -> rejeitado
    db_session.add(
        Appointment(
            appointment_code="MW-APT-BAD01",
            patient_id=patient.id,
            professional_id=professional.id,
            scheduled_start_at=base_time,
            scheduled_end_at=base_time + timedelta(minutes=30),
            duration_minutes=30,
            status="ESTADO_INVENTADO",
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # 3. Mensagem vazia / só espaços -> rejeitada
    valid_apt = Appointment(
        appointment_code="MW-APT-OK01",
        patient_id=patient.id,
        professional_id=professional.id,
        health_unit_id=unit.id,
        scheduled_start_at=base_time,
        scheduled_end_at=base_time + timedelta(minutes=30),
        duration_minutes=30,
        status="CONFIRMED",
    )
    db_session.add(valid_apt)
    db_session.commit()

    db_session.add(
        ConsultationMessage(
            appointment_id=valid_apt.id,
            sender_user_id=patient_user.id,
            sender_role="PATIENT",
            body="   ",
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # 4. ON DELETE RESTRICT protege PatientProfile com consulta registada
    db_session.delete(patient)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()