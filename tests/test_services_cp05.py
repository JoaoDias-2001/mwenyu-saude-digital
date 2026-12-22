from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import threading

import pytest
from sqlalchemy.orm import sessionmaker

from app.core.database import build_engine
from app.core.security import hash_password
from app.models import (
    Appointment,
    AuditLog,
    HealthUnit,
    PatientProfile,
    ProfessionalProfile,
    User,
)
from app.models.base import Base
from app.schemas.appointment import (
    AppointmentCancelInput,
    AppointmentCreateInput,
    AppointmentRescheduleInput,
    AvailabilityCreateInput,
    AvailabilityUpdateInput,
    ConsultationMessageCreateInput,
    VideoLinkUpdateInput,
)
from app.services.appointments.service import AppointmentService
from app.services.appointments.timezone_utils import format_luanda, to_luanda
from app.services.audit_service import AuditService
from app.services.exceptions import (
    ConflictDomainError,
    PermissionDomainError,
    ValidationDomainError,
)
from app.services.telemedicine.service import TelemedicineService


def _seed_actors(db_session):
    unit = HealthUnit(
        code="HU-SVC-CP05",
        name="Centro Demo CP05",
        unit_type="CENTRO_SAUDE",
        province="Luanda",
        municipality="Belas",
    )
    db_session.add(unit)
    db_session.flush()

    pat_a_u = User(
        full_name="Paciente A Demo",
        phone="+244931000001",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    pat_b_u = User(
        full_name="Paciente B Demo",
        phone="+244931000002",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    prof_a_u = User(
        full_name="Dra. Verificada A",
        phone="+244931000003",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    prof_b_u = User(
        full_name="Dr. Verificado B",
        phone="+244931000004",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    prof_unv_u = User(
        full_name="Dr. Pendente",
        phone="+244931000005",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    admin_u = User(
        full_name="Admin CP05",
        phone="+244931000006",
        password_hash=hash_password("SenhaForte#2026"),
        role="ADMIN",
    )
    db_session.add_all([pat_a_u, pat_b_u, prof_a_u, prof_b_u, prof_unv_u, admin_u])
    db_session.flush()

    pat_a = PatientProfile(
        user_id=pat_a_u.id,
        patient_code="MW-PAT-S05A",
        date_of_birth=date(1995, 3, 10),
        sex="F",
        province="Luanda",
        municipality="Belas",
        default_health_unit_id=unit.id,
    )
    pat_b = PatientProfile(
        user_id=pat_b_u.id,
        patient_code="MW-PAT-S05B",
        date_of_birth=date(1994, 7, 20),
        sex="M",
        province="Luanda",
        municipality="Belas",
        default_health_unit_id=unit.id,
    )
    prof_a = ProfessionalProfile(
        user_id=prof_a_u.id,
        license_number="ORMED-S05-A",
        specialty="Medicina Geral",
        health_unit_id=unit.id,
        is_verified=True,
    )
    prof_b = ProfessionalProfile(
        user_id=prof_b_u.id,
        license_number="ORMED-S05-B",
        specialty="Pediatria",
        health_unit_id=unit.id,
        is_verified=True,
    )
    prof_unv = ProfessionalProfile(
        user_id=prof_unv_u.id,
        license_number="ORMED-S05-U",
        specialty="Enfermagem",
        health_unit_id=unit.id,
        is_verified=False,
    )
    db_session.add_all([pat_a, pat_b, prof_a, prof_b, prof_unv])
    db_session.commit()

    for user in (pat_a_u, pat_b_u, prof_a_u, prof_b_u, prof_unv_u, admin_u):
        db_session.refresh(user)
    return {
        "unit": unit,
        "pat_a": pat_a_u,
        "pat_b": pat_b_u,
        "prof_a": prof_a_u,
        "prof_b": prof_b_u,
        "prof_unv": prof_unv_u,
        "admin": admin_u,
    }


def test_telemedicine_url_validation_accepts_allowed_https():
    """CT-TEL-01: Aceita HTTPS em domínios e subdomínios válidos da lista branca."""
    valid_urls = [
        "https://meet.jit.si/mwenyu-consulta-001",
        "HTTPS://MEET.JIT.SI/Sala-Demo-02",
        "https://meet.google.com/abc-defg-hij",
        "https://teams.microsoft.com/l/meetup-join/demo123",
        "https://us02web.zoom.us/j/123456789",
    ]
    for raw in valid_urls:
        validated = TelemedicineService.validate_video_url(raw)
        assert validated.normalized_url.startswith("https://")
        assert validated.provider_domain == validated.provider_domain.lower()


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://meet.jit.si/mwenyu-inseguro",
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "https://127.0.0.1/mwenyu-ip",
        "https://[::1]/mwenyu-ipv6",
        "https://user:pass@meet.jit.si/mwenyu-cred",
        "https://meet.jit.si:8443/mwenyu-porta",
        "https://bit.ly/atalho-nao-autorizado",
        "https://meet.jit.si.evil.example/sala-falsa",
        "https://fakemeet.jit.si/sala-falsa",
        "https://zoom.us.attacker.com/j/999",
        "https://meet.jit.si/",
        "https://meet.jit.si/sala com espaco",
    ],
)
def test_telemedicine_url_validation_rejects_insecure_and_spoofed_domains(bad_url: str):
    """CT-TEL-02 & CT-TEL-03: Rejeita HTTP, esquemas proibidos, IPs, credenciais, portas e spoofing."""
    with pytest.raises(ValidationDomainError):
        TelemedicineService.validate_video_url(bad_url)


def test_availability_management_overlap_and_isolation(db_session):
    """CT-APT-04: Profissional verificado gere agenda; bloqueia sobreposição, não verificado e IDOR."""
    actors = _seed_actors(db_session)
    fixed_now = datetime(2027, 3, 1, 7, 0, tzinfo=timezone.utc)

    # Profissional não verificado bloqueado
    with pytest.raises(PermissionDomainError):
        AppointmentService.create_availability(
            db_session,
            actor=actors["prof_unv"],
            data=AvailabilityCreateInput(
                starts_at=datetime(2027, 3, 2, 9, 0),
                ends_at=datetime(2027, 3, 2, 11, 0),
                slot_duration_minutes=30,
            ),
            now_utc=fixed_now,
        )

    # Criação válida em hora local Africa/Luanda (09:00-11:00 WAT -> 08:00-10:00 UTC)
    avail = AppointmentService.create_availability(
        db_session,
        actor=actors["prof_a"],
        data=AvailabilityCreateInput(
            starts_at=datetime(2027, 3, 2, 9, 0),
            ends_at=datetime(2027, 3, 2, 11, 0),
            slot_duration_minutes=30,
        ),
        now_utc=fixed_now,
    )
    assert to_luanda(avail.starts_at).hour == 9
    assert format_luanda(avail.starts_at) == "02/03/2027 09:00"

    # Sobreposição rejeitada
    with pytest.raises(ConflictDomainError):
        AppointmentService.create_availability(
            db_session,
            actor=actors["prof_a"],
            data=AvailabilityCreateInput(
                starts_at=datetime(2027, 3, 2, 10, 30),
                ends_at=datetime(2027, 3, 2, 12, 0),
                slot_duration_minutes=30,
            ),
            now_utc=fixed_now,
        )

    # Profissional B não pode editar nem desactivar disponibilidade de Profissional A
    with pytest.raises(PermissionDomainError):
        AppointmentService.update_availability(
            db_session,
            actor=actors["prof_b"],
            availability_id=avail.id,
            data=AvailabilityUpdateInput(
                starts_at=datetime(2027, 3, 2, 9, 0),
                ends_at=datetime(2027, 3, 2, 11, 0),
                slot_duration_minutes=30,
                is_active=True,
            ),
            now_utc=fixed_now,
        )

    with pytest.raises(PermissionDomainError):
        AppointmentService.deactivate_availability(
            db_session,
            actor=actors["prof_b"],
            availability_id=avail.id,
        )


def test_slots_booking_cancel_reschedule_and_state_machine(db_session):
    """CT-APT-01, CT-APT-02, CT-APT-05, CT-APT-06: Slots em Luanda, reserva, cancelamento e reagendamento."""
    actors = _seed_actors(db_session)
    fixed_now = datetime(2027, 3, 1, 7, 0, tzinfo=timezone.utc)

    # Lista de profissionais elegíveis exclui não verificados
    eligible_ids = {p.id for p in AppointmentService.list_eligible_professionals(db_session)}
    assert actors["prof_a"].professional_profile.id in eligible_ids
    assert actors["prof_unv"].professional_profile.id not in eligible_ids

    AppointmentService.create_availability(
        db_session,
        actor=actors["prof_a"],
        data=AvailabilityCreateInput(
            starts_at=datetime(2027, 3, 2, 9, 0),  # 09:00 WAT = 08:00 UTC
            ends_at=datetime(2027, 3, 2, 10, 30),   # 3 slots de 30 min
            slot_duration_minutes=30,
        ),
        now_utc=fixed_now,
    )

    slots = AppointmentService.get_available_slots(
        db_session,
        professional_id=actors["prof_a"].professional_profile.id,
        target_date_luanda=date(2027, 3, 2),
        now_utc=fixed_now,
    )
    assert len(slots) == 3
    assert slots[0].starts_at_luanda.strftime("%H:%M") == "09:00"
    assert slots[0].starts_at_utc.strftime("%H:%M") == "08:00"

    # Criar consulta no 1.º slot (com idempotência)
    apt = AppointmentService.create_appointment(
        db_session,
        actor=actors["pat_a"],
        data=AppointmentCreateInput(
            professional_id=actors["prof_a"].professional_profile.id,
            scheduled_start_at=slots[0].starts_at_utc,
            consultation_type="TELECONSULTA",
            reason_summary="Seguimento geral",
            client_operation_id="op-demo-001",
        ),
        now_utc=fixed_now,
    )
    apt_dup = AppointmentService.create_appointment(
        db_session,
        actor=actors["pat_a"],
        data=AppointmentCreateInput(
            professional_id=actors["prof_a"].professional_profile.id,
            scheduled_start_at=slots[0].starts_at_utc,
            consultation_type="TELECONSULTA",
            client_operation_id="op-demo-001",
        ),
        now_utc=fixed_now,
    )
    assert apt.id == apt_dup.id
    assert len(
        AppointmentService.get_available_slots(
            db_session,
            professional_id=actors["prof_a"].professional_profile.id,
            target_date_luanda=date(2027, 3, 2),
            now_utc=fixed_now,
        )
    ) == 2

    # Cancelar liberta o slot novamente (CT-APT-05)
    AppointmentService.cancel_appointment(
        db_session,
        actor=actors["pat_a"],
        appointment_id=apt.id,
        data=AppointmentCancelInput(cancellation_reason="Imprevisto"),
    )
    assert len(
        AppointmentService.get_available_slots(
            db_session,
            professional_id=actors["prof_a"].professional_profile.id,
            target_date_luanda=date(2027, 3, 2),
            now_utc=fixed_now,
        )
    ) == 3

    # Transição a partir de CANCELLED é bloqueada
    with pytest.raises(ValidationDomainError):
        AppointmentService.confirm_appointment(
            db_session,
            actor=actors["prof_a"],
            appointment_id=apt.id,
        )

    # Nova marcação + Reagendamento com rastreabilidade (CT-APT-06)
    apt2 = AppointmentService.create_appointment(
        db_session,
        actor=actors["pat_a"],
        data=AppointmentCreateInput(
            professional_id=actors["prof_a"].professional_profile.id,
            scheduled_start_at=slots[0].starts_at_utc,
        ),
        now_utc=fixed_now,
    )
    rescheduled = AppointmentService.reschedule_appointment(
        db_session,
        actor=actors["pat_a"],
        appointment_id=apt2.id,
        data=AppointmentRescheduleInput(
            new_scheduled_start_at=slots[1].starts_at_utc,
            reason="Preferência de horário",
        ),
        now_utc=fixed_now,
    )
    assert rescheduled.rescheduled_from_id == apt2.id
    assert db_session.get(Appointment, apt2.id).status == "RESCHEDULED"

    # Ciclo completo: CONFIRMED -> IN_PROGRESS -> COMPLETED (com geração Jitsi automática)
    confirmed = AppointmentService.confirm_appointment(
        db_session,
        actor=actors["prof_a"],
        appointment_id=rescheduled.id,
    )
    assert confirmed.video_meeting_url is not None
    assert confirmed.video_meeting_url.startswith("https://meet.jit.si/")

    AppointmentService.start_appointment(
        db_session,
        actor=actors["prof_a"],
        appointment_id=rescheduled.id,
    )
    completed = AppointmentService.complete_appointment(
        db_session,
        actor=actors["prof_a"],
        appointment_id=rescheduled.id,
        observations="Consulta concluída sem intercorrências.",
    )
    assert completed.status == "COMPLETED"

    # Consulta concluída não pode ser cancelada
    with pytest.raises(ValidationDomainError):
        AppointmentService.cancel_appointment(
            db_session,
            actor=actors["pat_a"],
            appointment_id=completed.id,
            data=AppointmentCancelInput(),
        )


def test_concurrent_double_booking_prevented_in_sqlite(tmp_path: Path):
    """CT-APT-03: Duas transacções concorrentes no mesmo slot produzem exactamente 1 reserva."""
    db_file = tmp_path / "concurrent_booking.db"
    engine = build_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(bind=engine)
    SessionFactory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    fixed_now = datetime(2027, 4, 1, 7, 0, tzinfo=timezone.utc)
    slot_start = datetime(2027, 4, 2, 8, 0, tzinfo=timezone.utc)  # 09:00 WAT

    with SessionFactory() as setup_db:
        actors = _seed_actors(setup_db)
        pat_a_id = actors["pat_a"].id
        pat_b_id = actors["pat_b"].id
        prof_id = actors["prof_a"].professional_profile.id
        AppointmentService.create_availability(
            setup_db,
            actor=actors["prof_a"],
            data=AvailabilityCreateInput(
                starts_at=datetime(2027, 4, 2, 9, 0),
                ends_at=datetime(2027, 4, 2, 10, 0),
                slot_duration_minutes=30,
            ),
            now_utc=fixed_now,
        )

    barrier = threading.Barrier(2)

    def _attempt(user_id: int) -> str:
        with SessionFactory() as thread_db:
            actor = thread_db.get(User, user_id)
            _ = actor.patient_profile  # garantir carregamento antes da barreira
            barrier.wait()
            try:
                AppointmentService.create_appointment(
                    thread_db,
                    actor=actor,
                    data=AppointmentCreateInput(
                        professional_id=prof_id,
                        scheduled_start_at=slot_start,
                    ),
                    now_utc=fixed_now,
                )
                return "BOOKED"
            except ConflictDomainError:
                return "CONFLICT"

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_attempt, pat_a_id)
            f2 = pool.submit(_attempt, pat_b_id)
            outcomes = sorted([f1.result(), f2.result()])

        assert outcomes == ["BOOKED", "CONFLICT"]

        with SessionFactory() as check_db:
            assert check_db.query(Appointment).count() == 1
    finally:
        engine.dispose()


def test_video_link_access_control_and_async_messages_privacy(db_session):
    """CT-TEL-05, CT-MSG-01, CT-MSG-02: Isolamento de vídeo/mensagens e privacidade no AuditLog."""
    actors = _seed_actors(db_session)
    fixed_now = datetime(2027, 5, 1, 7, 0, tzinfo=timezone.utc)

    AppointmentService.create_availability(
        db_session,
        actor=actors["prof_a"],
        data=AvailabilityCreateInput(
            starts_at=datetime(2027, 5, 2, 9, 0),
            ends_at=datetime(2027, 5, 2, 10, 0),
            slot_duration_minutes=30,
        ),
        now_utc=fixed_now,
    )
    apt = AppointmentService.create_appointment(
        db_session,
        actor=actors["pat_a"],
        data=AppointmentCreateInput(
            professional_id=actors["prof_a"].professional_profile.id,
            scheduled_start_at=datetime(2027, 5, 2, 8, 0, tzinfo=timezone.utc),
        ),
        now_utc=fixed_now,
    )
    AppointmentService.confirm_appointment(
        db_session,
        actor=actors["prof_a"],
        appointment_id=apt.id,
    )

    # Paciente, Admin e outro Profissional NÃO podem alterar a ligação de vídeo
    for forbidden_actor in (actors["pat_a"], actors["admin"], actors["prof_b"]):
        with pytest.raises(PermissionDomainError):
            TelemedicineService.update_appointment_video_link(
                db_session,
                actor=forbidden_actor,
                appointment_id=apt.id,
                data=VideoLinkUpdateInput(video_meeting_url="https://meet.jit.si/sala-indevida"),
            )

    # Participantes autorizados vêem o link; terceiros (Paciente B, Admin, Prof B) recebem None
    assert TelemedicineService.get_accessible_video_url(apt, actors["pat_a"]) is not None
    assert TelemedicineService.get_accessible_video_url(apt, actors["prof_a"]) is not None
    assert TelemedicineService.get_accessible_video_url(apt, actors["pat_b"]) is None
    assert TelemedicineService.get_accessible_video_url(apt, actors["admin"]) is None
    assert TelemedicineService.get_accessible_video_url(apt, actors["prof_b"]) is None

    # Marcar vídeo indisponível desactiva link mas mantém canal assíncrono operacional
    TelemedicineService.update_appointment_video_link(
        db_session,
        actor=actors["prof_a"],
        appointment_id=apt.id,
        data=VideoLinkUpdateInput(video_unavailable=True),
    )
    assert TelemedicineService.get_accessible_video_url(apt, actors["pat_a"]) is None

    secret_clinical_text = "Relato confidencial do paciente sobre sintomas"
    AppointmentService.send_message(
        db_session,
        actor=actors["pat_a"],
        appointment_id=apt.id,
        data=ConsultationMessageCreateInput(body=secret_clinical_text),
    )
    AppointmentService.send_message(
        db_session,
        actor=actors["prof_a"],
        appointment_id=apt.id,
        data=ConsultationMessageCreateInput(body="Recebido, continuamos por mensagem."),
    )
    msgs = AppointmentService.list_messages(db_session, actor=actors["pat_a"], appointment_id=apt.id)
    assert len(msgs) == 2

    # Terceiros não podem ler nem enviar mensagens (CT-MSG-02)
    for outsider in (actors["pat_b"], actors["prof_b"], actors["prof_unv"], actors["admin"]):
        with pytest.raises(PermissionDomainError):
            AppointmentService.list_messages(db_session, actor=outsider, appointment_id=apt.id)
        with pytest.raises(PermissionDomainError):
            AppointmentService.send_message(
                db_session,
                actor=outsider,
                appointment_id=apt.id,
                data=ConsultationMessageCreateInput(body="Tentativa indevida"),
            )

    # AuditLog nunca contém o texto da mensagem
    all_logs = db_session.query(AuditLog).all()
    assert all(secret_clinical_text not in (log.metadata_json or "") for log in all_logs)

    # Consulta cancelada nunca disponibiliza link activo
    AppointmentService.cancel_appointment(
        db_session,
        actor=actors["prof_a"],
        appointment_id=apt.id,
        data=AppointmentCancelInput(cancellation_reason="Cancelamento teste"),
    )
    assert TelemedicineService.get_accessible_video_url(apt, actors["pat_a"]) is None


def test_booking_failure_rolls_back_without_partial_reservation(db_session, monkeypatch):
    """Falha intermédia durante a marcação provoca rollback completo sem reservas parciais."""
    actors = _seed_actors(db_session)
    fixed_now = datetime(2027, 6, 1, 7, 0, tzinfo=timezone.utc)

    AppointmentService.create_availability(
        db_session,
        actor=actors["prof_a"],
        data=AvailabilityCreateInput(
            starts_at=datetime(2027, 6, 2, 9, 0),
            ends_at=datetime(2027, 6, 2, 10, 0),
            slot_duration_minutes=30,
        ),
        now_utc=fixed_now,
    )

    def _boom(*_args, **_kwargs):
        raise RuntimeError("Falha simulada na auditoria")

    monkeypatch.setattr(AuditService, "record_event", staticmethod(_boom))

    with pytest.raises(RuntimeError):
        AppointmentService.create_appointment(
            db_session,
            actor=actors["pat_a"],
            data=AppointmentCreateInput(
                professional_id=actors["prof_a"].professional_profile.id,
                scheduled_start_at=datetime(2027, 6, 2, 8, 0, tzinfo=timezone.utc),
            ),
            now_utc=fixed_now,
        )

    assert db_session.query(Appointment).count() == 0