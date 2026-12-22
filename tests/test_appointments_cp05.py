from datetime import date, datetime, timedelta, timezone
import re

from app.core.security import hash_password
from app.models import (
    Appointment,
    AuditLog,
    HealthUnit,
    PatientProfile,
    ProfessionalProfile,
    User,
)
from app.models.base import utc_now
from app.schemas.appointment import AvailabilityCreateInput
from app.services.appointments.service import AppointmentService
from app.services.appointments.timezone_utils import to_luanda


def _extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "Token CSRF não encontrado no HTML"
    return match.group(1)


def _login(client, identifier: str, password: str = "SenhaForte#2026") -> str:
    res = client.post(
        "/auth/login",
        data={"identifier": identifier, "password": password},
        follow_redirects=False,
    )
    assert res.status_code == 303, f"Falha no login para {identifier}: {res.status_code}"
    profile_res = client.get("/profile")
    assert profile_res.status_code == 200
    return _extract_csrf(profile_res.text)


def _seed_http_actors(db_session):
    unit = HealthUnit(
        code="HU-HTTP-CP05",
        name="Hospital Municipal Demo Luanda",
        unit_type="HOSPITAL_MUNICIPAL",
        province="Luanda",
        municipality="Kilamba Kiaxi",
    )
    db_session.add(unit)
    db_session.flush()

    pat_a = User(
        full_name="Paciente Alfa",
        phone="+244932000001",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    pat_b = User(
        full_name="Paciente Beta",
        phone="+244932000002",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    prof_a = User(
        full_name="Dra. Verificada Alfa",
        phone="+244932000003",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    prof_b = User(
        full_name="Dr. Verificado Beta",
        phone="+244932000004",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    prof_unv = User(
        full_name="Dr. Sem Verificação",
        phone="+244932000005",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    admin = User(
        full_name="Admin CP05 HTTP",
        phone="+244932000006",
        password_hash=hash_password("SenhaForte#2026"),
        role="ADMIN",
    )
    db_session.add_all([pat_a, pat_b, prof_a, prof_b, prof_unv, admin])
    db_session.flush()

    db_session.add_all(
        [
            PatientProfile(
                user_id=pat_a.id,
                patient_code="MW-PAT-H05A",
                date_of_birth=date(1996, 5, 10),
                sex="F",
                province="Luanda",
                municipality="Kilamba Kiaxi",
                default_health_unit_id=unit.id,
            ),
            PatientProfile(
                user_id=pat_b.id,
                patient_code="MW-PAT-H05B",
                date_of_birth=date(1992, 9, 12),
                sex="M",
                province="Luanda",
                municipality="Kilamba Kiaxi",
                default_health_unit_id=unit.id,
            ),
            ProfessionalProfile(
                user_id=prof_a.id,
                license_number="ORMED-H05-A",
                specialty="Medicina Geral",
                health_unit_id=unit.id,
                is_verified=True,
            ),
            ProfessionalProfile(
                user_id=prof_b.id,
                license_number="ORMED-H05-B",
                specialty="Pediatria",
                health_unit_id=unit.id,
                is_verified=True,
            ),
            ProfessionalProfile(
                user_id=prof_unv.id,
                license_number="ORMED-H05-U",
                specialty="Enfermagem",
                health_unit_id=unit.id,
                is_verified=False,
            ),
        ]
    )
    db_session.commit()
    for user in (pat_a, pat_b, prof_a, prof_b, prof_unv, admin):
        db_session.refresh(user)
    return {
        "unit": unit,
        "pat_a": pat_a,
        "pat_b": pat_b,
        "prof_a": prof_a,
        "prof_b": prof_b,
        "prof_unv": prof_unv,
        "admin": admin,
    }


def _future_luanda_day(days_ahead: int = 3) -> date:
    return (to_luanda(utc_now()) + timedelta(days=days_ahead)).date()


def test_http_availability_booking_double_booking_and_lifecycle(client, db_session):
    """CT-APT-01..06 + CT-TEL-01..05: Fluxo HTTP integral de disponibilidade, consulta, vídeo, cancelamento e reagendamento."""
    actors = _seed_http_actors(db_session)
    target_day = _future_luanda_day(4)

    # 1. Profissional verificado cria disponibilidade via formulário HTTP (CT-APT-04)
    csrf_prof = _login(client, "+244932000003")
    res_av = client.post(
        "/professional/availability/new",
        data={
            "csrf_token": csrf_prof,
            "availability_date": target_day.isoformat(),
            "start_time": "09:00",
            "end_time": "10:30",
            "slot_duration_minutes": "30",
            "health_unit_id": str(actors["unit"].id),
            "notes": "Turno da manhã",
        },
        follow_redirects=False,
    )
    assert res_av.status_code == 303
    assert "no-store" in res_av.headers.get("cache-control", "")

    # 2. Paciente A consulta disponibilidade: vê Prof A (verificada), não vê Dr. Sem Verificação (CT-APT-01)
    csrf_pat_a = _login(client, "+244932000001")
    res_new = client.get(
        f"/appointments/new?professional_id={actors['prof_a'].professional_profile.id}&target_date={target_day.isoformat()}"
    )
    assert res_new.status_code == 200
    assert "no-store" in res_new.headers.get("cache-control", "")
    assert "Dra. Verificada Alfa" in res_new.text
    assert "Dr. Sem Verificação" not in res_new.text
    assert "09:00" in res_new.text

    slots = AppointmentService.get_available_slots(
        db_session,
        professional_id=actors["prof_a"].professional_profile.id,
        target_date_luanda=target_day,
    )
    assert len(slots) == 3
    first_slot_iso = slots[0].starts_at_utc.isoformat()
    second_slot_iso = slots[1].starts_at_utc.isoformat()

    # 3. Paciente A cria marcação; tentativa de manipular status/patient_id no POST é ignorada (CT-APT-02)
    res_book = client.post(
        "/appointments/new",
        data={
            "csrf_token": csrf_pat_a,
            "professional_id": str(actors["prof_a"].professional_profile.id),
            "scheduled_start_at": first_slot_iso,
            "consultation_type": "TELECONSULTA",
            "reason_summary": "Acompanhamento de rotina",
            "status": "COMPLETED",  # parâmetro manipulado deve ser ignorado
            "patient_id": str(actors["pat_b"].patient_profile.id),  # manipulado deve ser ignorado
            "client_operation_id": "http-op-001",
        },
        follow_redirects=False,
    )
    assert res_book.status_code == 303
    apt_id = int(res_book.headers["location"].split("/appointments/")[1].split("?")[0])
    apt = db_session.get(Appointment, apt_id)
    assert apt is not None
    assert apt.status == "REQUESTED"
    assert apt.patient_id == actors["pat_a"].patient_profile.id

    # 4. Paciente B tenta reservar o mesmo horário -> HTTP 409 Conflict (CT-APT-03)
    csrf_pat_b = _login(client, "+244932000002")
    res_dup = client.post(
        "/appointments/new",
        data={
            "csrf_token": csrf_pat_b,
            "professional_id": str(actors["prof_a"].professional_profile.id),
            "scheduled_start_at": first_slot_iso,
            "consultation_type": "TELECONSULTA",
        },
    )
    assert res_dup.status_code == 409

    # 5. Profissional A confirma consulta, valida URL insegura (rejeitada) e segura (aceite) (CT-TEL-01..04)
    csrf_prof = _login(client, "+244932000003")
    res_confirm = client.post(
        f"/professional/appointments/{apt_id}/confirm",
        data={"csrf_token": csrf_prof},
        follow_redirects=False,
    )
    assert res_confirm.status_code == 303

    res_bad_link = client.post(
        f"/professional/appointments/{apt_id}/video-link",
        data={
            "csrf_token": csrf_prof,
            "video_meeting_url": "https://meet.jit.si.evil.example/sala-falsa",
        },
    )
    assert res_bad_link.status_code == 400

    res_good_link = client.post(
        f"/professional/appointments/{apt_id}/video-link",
        data={
            "csrf_token": csrf_prof,
            "video_meeting_url": "https://meet.google.com/abc-defg-hij",
        },
        follow_redirects=False,
    )
    assert res_good_link.status_code == 303

    # 6. Paciente A vê link com target="_blank" e rel="noopener noreferrer" (CT-TEL-04)
    csrf_pat_a = _login(client, "+244932000001")
    res_detail = client.get(f"/appointments/{apt_id}")
    assert res_detail.status_code == 200
    assert "https://meet.google.com/abc-defg-hij" in res_detail.text
    assert 'target="_blank"' in res_detail.text
    assert 'rel="noopener noreferrer"' in res_detail.text

    # 7. Paciente A reagenda para o 2.º slot (CT-APT-06)
    res_resched = client.post(
        f"/appointments/{apt_id}/reschedule",
        data={
            "csrf_token": csrf_pat_a,
            "new_scheduled_start_at": second_slot_iso,
            "reason": "Ajuste de agenda",
        },
        follow_redirects=False,
    )
    assert res_resched.status_code == 303
    new_apt_id = int(res_resched.headers["location"].split("/appointments/")[1].split("?")[0])
    db_session.expire_all()
    assert db_session.get(Appointment, apt_id).status == "RESCHEDULED"
    assert db_session.get(Appointment, new_apt_id).rescheduled_from_id == apt_id

    # 8. Cancelamento sem confirmação -> 400; com confirmação -> 303 e liberta slot (CT-APT-05)
    res_cancel_no_confirm = client.post(
        f"/appointments/{new_apt_id}/cancel",
        data={"csrf_token": csrf_pat_a, "cancellation_reason": "Motivo"},
    )
    assert res_cancel_no_confirm.status_code == 400

    res_cancel_ok = client.post(
        f"/appointments/{new_apt_id}/cancel",
        data={
            "csrf_token": csrf_pat_a,
            "confirm_cancel": "1",
            "cancellation_reason": "Imprevisto pessoal",
        },
        follow_redirects=False,
    )
    assert res_cancel_ok.status_code == 303

    res_after_cancel = client.get(f"/appointments/{new_apt_id}")
    assert "Consulta cancelada" in res_after_cancel.text
    assert "Abrir videoconferência externa" not in res_after_cancel.text


def test_http_async_messages_xss_protection_and_isolation(client, db_session):
    """CT-MSG-01..03 + RBAC/IDOR/CSRF: Mensagens HTMX, anti-XSS e bloqueio a terceiros/Admin/não verificado."""
    actors = _seed_http_actors(db_session)
    target_day = _future_luanda_day(5)

    AppointmentService.create_availability(
        db_session,
        actor=actors["prof_a"],
        data=AvailabilityCreateInput(
            starts_at=datetime.combine(target_day, datetime.min.time().replace(hour=10)),
            ends_at=datetime.combine(target_day, datetime.min.time().replace(hour=11)),
            slot_duration_minutes=30,
        ),
    )
    slots = AppointmentService.get_available_slots(
        db_session,
        professional_id=actors["prof_a"].professional_profile.id,
        target_date_luanda=target_day,
    )
    csrf_pat_a = _login(client, "+244932000001")
    res_book = client.post(
        "/appointments/new",
        data={
            "csrf_token": csrf_pat_a,
            "professional_id": str(actors["prof_a"].professional_profile.id),
            "scheduled_start_at": slots[0].starts_at_utc.isoformat(),
            "consultation_type": "TELECONSULTA",
        },
        follow_redirects=False,
    )
    apt_id = int(res_book.headers["location"].split("/appointments/")[1].split("?")[0])

    # 1. Envio sem CSRF -> 403
    assert client.post(f"/appointments/{apt_id}/messages", data={"body": "Sem CSRF"}).status_code == 403

    # 2. Envio com payload XSS via HTMX -> 200 e conteúdo escapado (CT-MSG-01 & CT-MSG-03)
    xss_payload = '<script>alert("xss")</script> Olá doutora'
    res_msg = client.post(
        f"/appointments/{apt_id}/messages",
        data={"body": xss_payload},
        headers={"X-CSRF-Token": csrf_pat_a, "HX-Request": "true"},
    )
    assert res_msg.status_code == 200
    assert "<script>alert" not in res_msg.text
    assert "&lt;script&gt;alert(&#34;xss&#34;)&lt;/script&gt;" in res_msg.text or "&lt;script&gt;" in res_msg.text

    # 3. Profissional A responde via canal assíncrono
    csrf_prof_a = _login(client, "+244932000003")
    res_reply = client.post(
        f"/professional/appointments/{apt_id}/messages",
        data={"csrf_token": csrf_prof_a, "body": "Mensagem recebida com sucesso."},
        follow_redirects=False,
    )
    assert res_reply.status_code == 303

    # 4. Paciente B bloqueado (IDOR) de ler ou enviar mensagens (CT-MSG-02)
    csrf_pat_b = _login(client, "+244932000002")
    assert client.get(f"/appointments/{apt_id}").status_code == 403
    assert (
        client.post(
            f"/appointments/{apt_id}/messages",
            data={"csrf_token": csrf_pat_b, "body": "Intrusão"},
        ).status_code
        == 403
    )

    # 5. Profissional B bloqueado de aceder à consulta ou alterar link de vídeo de Profissional A
    csrf_prof_b = _login(client, "+244932000004")
    assert client.get(f"/professional/appointments/{apt_id}").status_code == 403
    assert (
        client.post(
            f"/professional/appointments/{apt_id}/video-link",
            data={
                "csrf_token": csrf_prof_b,
                "video_meeting_url": "https://meet.jit.si/sala-intrusao",
            },
        ).status_code
        == 403
    )

    # 6. Profissional não verificado bloqueado de disponibilidade e consultas
    _login(client, "+244932000005")
    assert client.get("/professional/availability").status_code == 403
    assert client.get("/professional/appointments").status_code == 403

    # 7. Administrador não tem acesso individual a consultas/mensagens
    _login(client, "+244932000006")
    assert client.get(f"/appointments/{apt_id}").status_code == 403
    assert client.get(f"/professional/appointments/{apt_id}").status_code == 403

    # 8. Confirmar que o texto das mensagens não foi gravado em AuditLog
    logs = db_session.query(AuditLog).all()
    assert all("Olá doutora" not in (entry.metadata_json or "") for entry in logs)


def test_http_professional_lifecycle_video_unavailable_and_triage_link(client, db_session):
    """Valida ciclo confirm->start->complete, continuidade sem vídeo e associação opcional à triagem."""
    from app.models.triage import TriageSession

    actors = _seed_http_actors(db_session)
    target_day = _future_luanda_day(6)

    AppointmentService.create_availability(
        db_session,
        actor=actors["prof_a"],
        data=AvailabilityCreateInput(
            starts_at=datetime.combine(target_day, datetime.min.time().replace(hour=14)),
            ends_at=datetime.combine(target_day, datetime.min.time().replace(hour=15)),
            slot_duration_minutes=30,
        ),
    )
    slots = AppointmentService.get_available_slots(
        db_session,
        professional_id=actors["prof_a"].professional_profile.id,
        target_date_luanda=target_day,
    )

    triage_a = TriageSession(
        client_operation_id="tri-cp05-test-a",
        patient_id=actors["pat_a"].patient_profile.id,
        health_unit_id=actors["unit"].id,
        chief_complaint="FEBRE_DEMO",
        status="COMPLETED",
    )
    triage_b = TriageSession(
        client_operation_id="tri-cp05-test-b",
        patient_id=actors["pat_b"].patient_profile.id,
        health_unit_id=actors["unit"].id,
        chief_complaint="FEBRE_DEMO",
        status="COMPLETED",
    )
    db_session.add_all([triage_a, triage_b])
    db_session.commit()

    csrf_pat_a = _login(client, "+244932000001")

    # Paciente A não pode associar triagem de Paciente B -> 403
    res_forbidden_triage = client.post(
        "/appointments/new",
        data={
            "csrf_token": csrf_pat_a,
            "professional_id": str(actors["prof_a"].professional_profile.id),
            "scheduled_start_at": slots[0].starts_at_utc.isoformat(),
            "consultation_type": "TELECONSULTA",
            "triage_session_id": str(triage_b.id),
        },
    )
    assert res_forbidden_triage.status_code == 403

    # Associação válida à própria triagem
    res_book = client.post(
        "/appointments/new",
        data={
            "csrf_token": csrf_pat_a,
            "professional_id": str(actors["prof_a"].professional_profile.id),
            "scheduled_start_at": slots[0].starts_at_utc.isoformat(),
            "consultation_type": "TELECONSULTA",
            "triage_session_id": str(triage_a.id),
        },
        follow_redirects=False,
    )
    assert res_book.status_code == 303
    apt_id = int(res_book.headers["location"].split("/appointments/")[1].split("?")[0])

    # Profissional confirma, marca vídeo indisponível, inicia, regista observações e conclui
    csrf_prof = _login(client, "+244932000003")
    assert client.post(
        f"/professional/appointments/{apt_id}/confirm",
        data={"csrf_token": csrf_prof},
        follow_redirects=False,
    ).status_code == 303

    assert client.post(
        f"/professional/appointments/{apt_id}/video-link",
        data={"csrf_token": csrf_prof, "video_unavailable": "1"},
        follow_redirects=False,
    ).status_code == 303

    # Com vídeo indisponível, paciente vê aviso claro e consegue enviar mensagem
    csrf_pat_a = _login(client, "+244932000001")
    detail_unavail = client.get(f"/appointments/{apt_id}")
    assert "Ligação de vídeo indisponível" in detail_unavail.text
    assert "Abrir videoconferência externa" not in detail_unavail.text
    assert client.post(
        f"/appointments/{apt_id}/messages",
        data={"csrf_token": csrf_pat_a, "body": "Sem vídeo, continuo por aqui."},
        follow_redirects=False,
    ).status_code == 303

    csrf_prof = _login(client, "+244932000003")
    assert client.post(
        f"/professional/appointments/{apt_id}/start",
        data={"csrf_token": csrf_prof},
        follow_redirects=False,
    ).status_code == 303
    assert client.post(
        f"/professional/appointments/{apt_id}/observations",
        data={"csrf_token": csrf_prof, "professional_observations": "Acompanhamento concluído por mensagens."},
        follow_redirects=False,
    ).status_code == 303
    assert client.post(
        f"/professional/appointments/{apt_id}/complete",
        data={"csrf_token": csrf_prof},
        follow_redirects=False,
    ).status_code == 303

    db_session.expire_all()
    done = db_session.get(Appointment, apt_id)
    assert done.status == "COMPLETED"
    assert done.triage_session_id == triage_a.id
    assert done.professional_observations == "Acompanhamento concluído por mensagens."


def test_http_embedded_jitsi_iframe_scoped_csp_and_external_fallback(client, db_session):
    """Aditamento ADR-006: Jitsi incorpora em iframe com CSP escopada; Google Meet usa apenas abertura externa; cancelada remove iframe."""
    actors = _seed_http_actors(db_session)
    target_day = _future_luanda_day(7)

    AppointmentService.create_availability(
        db_session,
        actor=actors["prof_a"],
        data=AvailabilityCreateInput(
            starts_at=datetime.combine(target_day, datetime.min.time().replace(hour=16)),
            ends_at=datetime.combine(target_day, datetime.min.time().replace(hour=17)),
            slot_duration_minutes=30,
        ),
    )
    slots = AppointmentService.get_available_slots(
        db_session,
        professional_id=actors["prof_a"].professional_profile.id,
        target_date_luanda=target_day,
    )

    csrf_pat = _login(client, "+244932000001")
    res_book = client.post(
        "/appointments/new",
        data={
            "csrf_token": csrf_pat,
            "professional_id": str(actors["prof_a"].professional_profile.id),
            "scheduled_start_at": slots[0].starts_at_utc.isoformat(),
            "consultation_type": "TELECONSULTA",
        },
        follow_redirects=False,
    )
    apt_id = int(res_book.headers["location"].split("/appointments/")[1].split("?")[0])

    # Confirmar gera Jitsi Meet automaticamente (domínio incorporável)
    csrf_prof = _login(client, "+244932000003")
    assert client.post(
        f"/professional/appointments/{apt_id}/confirm",
        data={"csrf_token": csrf_prof},
        follow_redirects=False,
    ).status_code == 303

    # Profissional vê iframe integrado + CSP escopada com frame-src https://meet.jit.si
    res_prof_room = client.get(f"/professional/appointments/{apt_id}")
    assert res_prof_room.status_code == 200
    assert "<iframe" in res_prof_room.text
    assert 'referrerpolicy="no-referrer"' in res_prof_room.text
    assert 'target="_blank"' in res_prof_room.text
    assert 'rel="noopener noreferrer"' in res_prof_room.text
    assert "frame-src 'self' https://meet.jit.si" in res_prof_room.headers.get("content-security-policy", "")

    # Página fora da sala de consulta (ex.: /profile) mantém CSP sem frame-src
    res_profile = client.get("/profile")
    assert "frame-src" not in res_profile.headers.get("content-security-policy", "")

    # Paciente também vê iframe integrado da sala Jitsi
    _login(client, "+244932000001")
    res_pat_room = client.get(f"/appointments/{apt_id}")
    assert res_pat_room.status_code == 200
    assert "<iframe" in res_pat_room.text
    assert "frame-src 'self' https://meet.jit.si" in res_pat_room.headers.get("content-security-policy", "")

    # Alterar para Google Meet (autorizado mas não incorporável) -> remove iframe e mantém botão externo seguro
    csrf_prof = _login(client, "+244932000003")
    assert client.post(
        f"/professional/appointments/{apt_id}/video-link",
        data={
            "csrf_token": csrf_prof,
            "video_meeting_url": "https://meet.google.com/xyz-abcd-efg",
        },
        follow_redirects=False,
    ).status_code == 303

    _login(client, "+244932000001")
    res_pat_gmeet = client.get(f"/appointments/{apt_id}")
    assert "<iframe" not in res_pat_gmeet.text
    assert "https://meet.google.com/xyz-abcd-efg" in res_pat_gmeet.text
    assert 'target="_blank"' in res_pat_gmeet.text
    assert 'rel="noopener noreferrer"' in res_pat_gmeet.text
