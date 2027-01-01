from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
import re
import sqlite3
import time

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.rate_limit import reset_login_rate_limiter
from app.core.security import hash_password
from app.models import (
    Appointment,
    AuditLog,
    ConsultationMessage,
    HealthUnit,
    PatientProfile,
    ProfessionalProfile,
    User,
    VaccinationRecord,
)
from app.models.base import utc_now
from app.repositories.vaccination_repository import VaccinationRepository
from app.schemas.appointment import AppointmentCreateInput, AvailabilityCreateInput
from app.schemas.epidemiology import EpidemiologyAccessGrantInput
from app.services.appointments.service import AppointmentService
from app.services.appointments.timezone_utils import to_luanda
from app.services.epidemiology import EpidemiologyAccessService
from app.services.sync import reset_sync_rate_limiter
from scripts.backup_db import create_sqlite_backup
from scripts.restore_db import restore_sqlite_backup
from scripts.seed_demo_epidemiology import seed_demo_epidemiology_conditions
from scripts.seed_demo_vaccines import seed_demo_vaccines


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
    assert res.status_code == 303, f"Login falhou para {identifier}: HTTP {res.status_code}"
    prof = client.get("/profile")
    assert prof.status_code == 200
    return _extract_csrf(prof.text)


def _seed_cp10_world(db_session):
    reset_login_rate_limiter()
    reset_sync_rate_limiter()

    unit = HealthUnit(
        code="HU-CP10-01",
        name="Centro de Saúde Demo Validação Luanda",
        unit_type="CENTRO_SAUDE",
        province="Luanda",
        municipality="Kilamba Kiaxi",
        commune="Golfe",
    )
    db_session.add(unit)
    db_session.flush()

    admin = User(
        full_name="Administrador CP10",
        phone="+244980000001",
        password_hash=hash_password("SenhaForte#2026"),
        role="ADMIN",
    )
    prof = User(
        full_name="Dra. Validação Clínica",
        phone="+244980000002",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    pat_a = User(
        full_name="Paciente Validação A",
        phone="+244980000003",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    pat_b = User(
        full_name="Paciente Validação B",
        phone="+244980000004",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    db_session.add_all([admin, prof, pat_a, pat_b])
    db_session.flush()

    db_session.add_all(
        [
            ProfessionalProfile(
                user_id=prof.id,
                license_number="ORMED-CP10-01",
                specialty="Medicina Geral",
                health_unit_id=unit.id,
                is_verified=True,
            ),
            PatientProfile(
                user_id=pat_a.id,
                patient_code="MW-PAT-CP10A",
                date_of_birth=date(1996, 6, 15),
                sex="F",
                province="Luanda",
                municipality="Kilamba Kiaxi",
                commune="Golfe",
                default_health_unit_id=unit.id,
            ),
            PatientProfile(
                user_id=pat_b.id,
                patient_code="MW-PAT-CP10B",
                date_of_birth=date(1991, 9, 20),
                sex="M",
                province="Luanda",
                municipality="Kilamba Kiaxi",
                commune="Golfe",
                default_health_unit_id=unit.id,
            ),
        ]
    )
    db_session.commit()

    seed_demo_vaccines(db_session)
    seed_demo_epidemiology_conditions(db_session)
    for u in (admin, prof, pat_a, pat_b):
        db_session.refresh(u)

    EpidemiologyAccessService.upsert_grant(
        db_session,
        admin_actor=admin,
        data=EpidemiologyAccessGrantInput(
            user_id=admin.id,
            can_view_dashboard=True,
            can_export_reports=True,
            can_manage_taxonomy=True,
            is_active=True,
            notes="Validação CP10",
        ),
    )

    return {"unit": unit, "admin": admin, "prof": prof, "pat_a": pat_a, "pat_b": pat_b}


def test_cp10_e2e_multi_profile_integrated_journey(client, db_session):
    """Fase 2.3: Jornada integrada ponta-a-ponta Paciente + Profissional + Administrador (CP02..CP09)."""
    actors = _seed_cp10_world(db_session)
    target_day = (to_luanda(utc_now()) + timedelta(days=4)).date()
    today_iso = to_luanda(utc_now()).date().isoformat()

    AppointmentService.create_availability(
        db_session,
        actor=actors["prof"],
        data=AvailabilityCreateInput(
            starts_at=datetime.combine(target_day, datetime.min.time().replace(hour=9)),
            ends_at=datetime.combine(target_day, datetime.min.time().replace(hour=11)),
            slot_duration_minutes=30,
        ),
    )
    slots = AppointmentService.get_available_slots(
        db_session,
        professional_id=actors["prof"].professional_profile.id,
        target_date_luanda=target_day,
    )
    assert len(slots) >= 2

    # 1. Paciente A percorre dashboard, carteira, offline e solicita teleconsulta
    csrf_pat = _login(client, "+244980000003")
    assert client.get("/patient/dashboard").status_code == 200
    assert client.get("/vaccination/wallet").status_code == 200
    assert client.get("/offline").status_code == 200

    res_apt = client.post(
        "/appointments/new",
        data={
            "csrf_token": csrf_pat,
            "professional_id": str(actors["prof"].professional_profile.id),
            "scheduled_start_at": slots[0].starts_at_utc.isoformat(),
            "consultation_type": "TELECONSULTA",
            "reason_summary": "Acompanhamento integrado CP10",
        },
        follow_redirects=False,
    )
    assert res_apt.status_code == 303
    apt = db_session.query(Appointment).first()
    assert apt is not None and apt.status == "REQUESTED"

    # 2. Profissional confirma consulta com link Jitsi, envia mensagem e regista dose vacinal oficial
    csrf_prof = _login(client, "+244980000002")
    assert client.get("/professional/dashboard").status_code == 200
    res_confirm = client.post(
        f"/professional/appointments/{apt.id}/confirm",
        data={
            "csrf_token": csrf_prof,
            "video_meeting_url": "https://meet.jit.si/mwenyu-cp10-validacao",
        },
        follow_redirects=False,
    )
    assert res_confirm.status_code == 303

    res_msg = client.post(
        f"/professional/appointments/{apt.id}/messages",
        data={"csrf_token": csrf_prof, "body": "Consulta confirmada. Aguardamos por si."},
        follow_redirects=False,
    )
    assert res_msg.status_code == 303

    vac = VaccinationRepository.get_latest_vaccine_by_code(db_session, "VAC-DEMO-A")
    res_dose = client.post(
        f"/professional/vaccinations/patients/{actors['pat_a'].patient_profile.id}/records",
        data={
            "csrf_token": csrf_prof,
            "vaccine_id": str(vac.id),
            "dose_number": "1",
            "administered_date": today_iso,
            "batch_number": "LOTE-CP10",
        },
        follow_redirects=False,
    )
    assert res_dose.status_code == 303
    assert db_session.query(VaccinationRecord).count() == 1

    # 3. Paciente A gera token QR e Profissional verifica (evento QR_VERIFY obrigatório)
    csrf_pat = _login(client, "+244980000003")
    res_qr_gen = client.post(
        "/vaccination/qr/generate",
        data={"csrf_token": csrf_pat},
    )
    assert res_qr_gen.status_code == 200
    token_match = re.search(r'id="qr_token_fallback"[^>]*value="([^"]+)"', res_qr_gen.text)
    assert token_match is not None, "Token QR de contingência não encontrado no HTML"
    raw_qr_token = token_match.group(1)

    csrf_prof = _login(client, "+244980000002")
    res_qr_ver = client.post(
        "/professional/qr/verify",
        data={"csrf_token": csrf_prof, "token_input": raw_qr_token},
    )
    assert res_qr_ver.status_code == 200
    assert "MW-PAT-CP10A" in res_qr_ver.text

    # 4. Administrador acede a gestão, auditoria e epidemiologia autorizada (sem dados clínicos individuais)
    _login(client, "+244980000001")
    assert client.get("/admin/dashboard").status_code == 200
    assert client.get("/admin/audit-logs").status_code == 200
    assert client.get("/epidemiology").status_code == 200
    assert client.get("/api/v1/epidemiology/dashboard").status_code == 200
    assert client.get(f"/api/v1/patients/{actors['pat_a'].patient_profile.id}/profile").status_code == 403

    actions = {log.action for log in db_session.query(AuditLog).all()}
    assert "QR_VERIFY" in actions
    assert "EPIDEMIO_DASHBOARD_VIEWED" in actions


def test_ct_int_01_02_03_foreign_keys_rollback_and_integrity(db_session, tmp_path: Path):
    """CT-INT-01, CT-INT-02, CT-INT-03: PRAGMA foreign_keys, rollback transaccional completo e integridade pós-restauro."""
    actors = _seed_cp10_world(db_session)

    # CT-INT-01: PRAGMA foreign_keys = ON impede registos órfãos
    fk_enabled = db_session.execute(text("PRAGMA foreign_keys;")).scalar()
    assert fk_enabled == 1

    with pytest.raises(IntegrityError):
        db_session.add(
            ConsultationMessage(
                appointment_id=999999,
                sender_user_id=actors["pat_a"].id,
                body="Mensagem órfã bloqueada por FK",
            )
        )
        db_session.flush()
    db_session.rollback()

    with pytest.raises(IntegrityError):
        db_session.add(
            VaccinationRecord(
                record_code="MW-VAC-ORPHAN",
                patient_id=actors["pat_a"].patient_profile.id,
                vaccine_id=999999,
                vaccine_code_snapshot="INEXISTENTE",
                vaccine_name_snapshot="Inexistente",
                vaccine_version_snapshot=1,
                vaccine_validation_status_snapshot="DEMO_ACADEMICO",
                dose_number=1,
                administered_date=date(2026, 12, 20),
                record_source="PATIENT_DECLARED",
                verification_status="DECLARED_UNVERIFIED",
                is_demo_academic=True,
            )
        )
        db_session.flush()
    db_session.rollback()

    # CT-INT-02: Falha intermédia numa transacção composta executa rollback integral
    initial_units = db_session.query(HealthUnit).count()
    try:
        db_session.add(
            HealthUnit(
                code="HU-ROLLBACK-01",
                name="Unidade Temporária Rollback",
                unit_type="CENTRO_SAUDE",
                province="Luanda",
                municipality="Belas",
            )
        )
        db_session.flush()
        db_session.add(
            ConsultationMessage(
                appointment_id=888888,
                sender_user_id=actors["pat_a"].id,
                body="Falha intermédia",
            )
        )
        db_session.flush()
        db_session.commit()
    except IntegrityError:
        db_session.rollback()

    assert db_session.query(HealthUnit).count() == initial_units
    assert db_session.query(HealthUnit).filter_by(code="HU-ROLLBACK-01").first() is None

    # CT-INT-03: Escritas concorrentes em WAL + backup consistente + restauro isolado -> PRAGMA integrity_check == ok
    wal_db = tmp_path / "concurrent_wal.db"
    conn = sqlite3.connect(str(wal_db))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("CREATE TABLE sync_events (id INTEGER PRIMARY KEY AUTOINCREMENT, worker INT NOT NULL, val TEXT NOT NULL);")
    conn.commit()
    conn.close()

    def _write_worker(worker_id: int) -> None:
        wconn = sqlite3.connect(str(wal_db), timeout=10.0)
        try:
            wconn.execute("PRAGMA busy_timeout=5000;")
            for idx in range(10):
                wconn.execute(
                    "INSERT INTO sync_events (worker, val) VALUES (?, ?);",
                    (worker_id, f"w{worker_id}-item{idx}"),
                )
            wconn.commit()
        finally:
            wconn.close()

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(_write_worker, range(4)))

    backup_dir = tmp_path / "backups"
    meta = create_sqlite_backup(source_db_path=wal_db, backup_dir=backup_dir, retain_count=3)
    restored = tmp_path / "restored_cp10.db"
    res = restore_sqlite_backup(
        backup_file=backup_dir / meta["backup_file"],
        target_db_path=restored,
        verify_checksum=True,
    )
    assert res["integrity_check"] == "ok"
    assert res["foreign_key_violations"] == 0

    check_conn = sqlite3.connect(str(restored))
    try:
        total_rows = check_conn.execute("SELECT COUNT(*) FROM sync_events;").fetchone()[0]
        assert total_rows == 40
    finally:
        check_conn.close()


def test_sim_net_01_to_06_network_and_sync_contracts(client, db_session):
    """SIM-NET-01 a SIM-NET-06: Payloads reduzidos, múltiplas operações ordenadas, ALREADY_SYNCED e conflito 409."""
    actors = _seed_cp10_world(db_session)
    target_day = (to_luanda(utc_now()) + timedelta(days=6)).date()
    today_iso = to_luanda(utc_now()).date().isoformat()
    vac = VaccinationRepository.get_latest_vaccine_by_code(db_session, "VAC-DEMO-A")

    AppointmentService.create_availability(
        db_session,
        actor=actors["prof"],
        data=AvailabilityCreateInput(
            starts_at=datetime.combine(target_day, datetime.min.time().replace(hour=10)),
            ends_at=datetime.combine(target_day, datetime.min.time().replace(hour=12)),
            slot_duration_minutes=30,
        ),
    )
    slots = AppointmentService.get_available_slots(
        db_session,
        professional_id=actors["prof"].professional_profile.id,
        target_date_luanda=target_day,
    )
    slot_1_iso = slots[1].starts_at_utc.isoformat()
    slot_2_iso = slots[2].starts_at_utc.isoformat()

    # SIM-NET-01: Páginas críticas leves (< 100 KB) e zero CDNs externos
    csrf_a = _login(client, "+244980000003")
    for path in ("/patient/dashboard", "/triage/new", "/vaccination/wallet", "/offline"):
        t0 = time.perf_counter()
        resp = client.get(path)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        assert resp.status_code == 200
        assert len(resp.content) < 100_000, f"Payload excessivo em {path}: {len(resp.content)} bytes"
        assert "cdn.jsdelivr.net" not in resp.text and "unpkg.com" not in resp.text
        assert elapsed_ms < 5000

    # Consulta confirmada base para SIM-NET-04 (1 declaração + 2 mensagens = 3 ops offline ordenadas)
    apt_for_msgs = AppointmentService.create_appointment(
        db_session,
        actor=actors["pat_a"],
        data=AppointmentCreateInput(
            professional_id=actors["prof"].professional_profile.id,
            scheduled_start_at=slots[0].starts_at_utc,
            consultation_type="TELECONSULTA",
            reason_summary="Base SIM-NET-04",
        ),
    )
    AppointmentService.confirm_appointment(
        db_session,
        actor=actors["prof"],
        appointment_id=apt_for_msgs.id,
        video_url="https://meet.jit.si/mwenyu-simnet04",
    )

    # SIM-NET-04: 3 operações acumuladas offline sincronizadas por ordem e dependências
    batch_3_ops = {
        "operations": [
            {
                "operation_id": "op-sim04-1",
                "idempotency_key": "idem-sim04-1",
                "operation_type": "VACCINATION_PATIENT_DECLARATION",
                "schema_version": 1,
                "payload": {
                    "vaccine_id": vac.id,
                    "dose_number": 1,
                    "administered_date": today_iso,
                },
            },
            {
                "operation_id": "op-sim04-2",
                "idempotency_key": "idem-sim04-2",
                "operation_type": "CONSULTATION_MESSAGE_SEND",
                "schema_version": 1,
                "depends_on": ["op-sim04-1"],
                "payload": {
                    "appointment_id": apt_for_msgs.id,
                    "body": "Mensagem offline 1 em ordem.",
                },
            },
            {
                "operation_id": "op-sim04-3",
                "idempotency_key": "idem-sim04-3",
                "operation_type": "CONSULTATION_MESSAGE_SEND",
                "schema_version": 1,
                "depends_on": ["op-sim04-2"],
                "payload": {
                    "appointment_id": apt_for_msgs.id,
                    "body": "Mensagem offline 2 em ordem.",
                },
            },
        ]
    }
    res_sim04 = client.post(
        "/api/v1/sync/push",
        json=batch_3_ops,
        headers={"X-CSRF-Token": csrf_a},
    )
    assert res_sim04.status_code == 200
    assert res_sim04.json()["synced_count"] == 3
    msgs = (
        db_session.query(ConsultationMessage)
        .filter_by(appointment_id=apt_for_msgs.id)
        .order_by(ConsultationMessage.id.asc())
        .all()
    )
    assert [m.body for m in msgs] == ["Mensagem offline 1 em ordem.", "Mensagem offline 2 em ordem."]

    # SIM-NET-05: Reenvio do mesmo lote -> resposta idempotente ALREADY_SYNCED e zero duplicação
    res_sim05 = client.post(
        "/api/v1/sync/push",
        json=batch_3_ops,
        headers={"X-CSRF-Token": csrf_a},
    )
    assert res_sim05.status_code == 200
    for item in res_sim05.json()["results"]:
        assert item["status"] == "SYNCED"
        assert item["replayed"] is True
        assert item["result_code"] == "ALREADY_SYNCED"
    assert db_session.query(ConsultationMessage).filter_by(appointment_id=apt_for_msgs.id).count() == 2

    # SIM-NET-06: Paciente B reserva slot_1 online; Paciente A sincroniza pedido offline para slot_1 -> conflito 409
    csrf_b = _login(client, "+244980000004")
    res_b = client.post(
        "/appointments/new",
        data={
            "csrf_token": csrf_b,
            "professional_id": str(actors["prof"].professional_profile.id),
            "scheduled_start_at": slot_1_iso,
            "consultation_type": "TELECONSULTA",
            "reason_summary": "Reserva online Paciente B",
        },
        follow_redirects=False,
    )
    assert res_b.status_code == 303

    csrf_a = _login(client, "+244980000003")
    res_conflict = client.post(
        "/api/v1/sync/push",
        json={
            "operations": [
                {
                    "operation_id": "op-sim06-conflict",
                    "idempotency_key": "idem-sim06-conflict",
                    "operation_type": "APPOINTMENT_REQUEST",
                    "schema_version": 1,
                    "payload": {
                        "professional_id": actors["prof"].professional_profile.id,
                        "scheduled_start_at": slot_1_iso,
                        "consultation_type": "TELECONSULTA",
                        "reason_summary": "Pedido offline Paciente A",
                    },
                }
            ]
        },
        headers={"X-CSRF-Token": csrf_a},
    )
    assert res_conflict.status_code == 200
    c_item = res_conflict.json()["results"][0]
    assert c_item["status"] == "CONFLICT"
    assert c_item["http_status"] == 409
    assert c_item["result_code"] == "APPOINTMENT_SLOT_UNAVAILABLE"

    # Paciente A escolhe slot alternativo livre (slot_2) e conclui sincronização
    res_retry_alt = client.post(
        "/api/v1/sync/push",
        json={
            "operations": [
                {
                    "operation_id": "op-sim06-alt",
                    "idempotency_key": "idem-sim06-alt",
                    "operation_type": "APPOINTMENT_REQUEST",
                    "schema_version": 1,
                    "payload": {
                        "professional_id": actors["prof"].professional_profile.id,
                        "scheduled_start_at": slot_2_iso,
                        "consultation_type": "TELECONSULTA",
                        "reason_summary": "Novo horário escolhido após conflito",
                    },
                }
            ]
        },
        headers={"X-CSRF-Token": csrf_a},
    )
    assert res_retry_alt.status_code == 200
    assert res_retry_alt.json()["synced_count"] == 1


def test_ct_ux_01_to_04_accessibility_structure_and_pt_pt_compliance(client, db_session):
    """CT-UX-01 a CT-UX-04: Landmarks WCAG 2.2 AA, viewport mobile, aria-live, zero tracebacks e PT-PT."""
    _seed_cp10_world(db_session)

    for url in ("/", "/offline", "/auth/login", "/auth/register"):
        res = client.get(url)
        assert res.status_code == 200
        html = res.text
        assert 'lang="pt' in html
        assert 'name="viewport"' in html
        assert "<main" in html
        assert "Traceback" not in html

    _login(client, "+244980000003")
    for url in ("/patient/dashboard", "/triage/new", "/appointments", "/vaccination/wallet", "/profile"):
        res = client.get(url)
        assert res.status_code == 200
        html = res.text
        assert 'id="conteudo-principal"' in html
        assert 'aria-live="polite"' in html
        assert "mw-bottom-nav" in html
        assert "Traceback" not in html

    _login(client, "+244980000001")
    for url in ("/admin/dashboard", "/epidemiology", "/admin/audit-logs"):
        res = client.get(url)
        assert res.status_code == 200
        assert 'id="conteudo-principal"' in res.text
        assert "Traceback" not in res.text

    # Confirmar hook de limpeza no logout em pwa-bootstrap.js (CT-SYNC-06)
    res_boot = client.get("/static/js/offline/pwa-bootstrap.js")
    assert res_boot.status_code == 200
    assert "bindLogoutCleanup" in res_boot.text
