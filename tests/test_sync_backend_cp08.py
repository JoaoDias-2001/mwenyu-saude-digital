from datetime import date, datetime, timedelta, timezone
import re

from app.core.security import hash_password
from app.models import (
    Appointment,
    AuditLog,
    HealthUnit,
    PatientProfile,
    ProfessionalProfile,
    SyncOperationReceipt,
    User,
    VaccinationRecord,
)
from app.models.base import utc_now
from app.repositories.vaccination_repository import VaccinationRepository
from app.schemas.appointment import AvailabilityCreateInput
from app.services.appointments.service import AppointmentService
from app.services.appointments.timezone_utils import to_luanda
from app.services.sync import reset_sync_rate_limiter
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
    assert res.status_code == 303
    profile_res = client.get("/profile")
    assert profile_res.status_code == 200
    return _extract_csrf(profile_res.text)


def _seed_sync_actors(db_session):
    reset_sync_rate_limiter()
    unit = HealthUnit(
        code="HU-SYNC-01",
        name="Centro Demo Sync Luanda",
        unit_type="CENTRO_SAUDE",
        province="Luanda",
        municipality="Kilamba Kiaxi",
    )
    db_session.add(unit)
    db_session.flush()

    pat_a = User(
        full_name="Paciente Sync A",
        phone="+244960000001",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    pat_b = User(
        full_name="Paciente Sync B",
        phone="+244960000002",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    prof_ver = User(
        full_name="Dr. Sync Verificado",
        phone="+244960000003",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    prof_unv = User(
        full_name="Dr. Sync Pendente",
        phone="+244960000004",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    db_session.add_all([pat_a, pat_b, prof_ver, prof_unv])
    db_session.flush()

    db_session.add_all(
        [
            PatientProfile(
                user_id=pat_a.id,
                patient_code="MW-PAT-SY01",
                date_of_birth=date(1995, 4, 12),
                sex="F",
                province="Luanda",
                municipality="Kilamba Kiaxi",
                default_health_unit_id=unit.id,
            ),
            PatientProfile(
                user_id=pat_b.id,
                patient_code="MW-PAT-SY02",
                date_of_birth=date(1992, 8, 20),
                sex="M",
                province="Luanda",
                municipality="Kilamba Kiaxi",
                default_health_unit_id=unit.id,
            ),
            ProfessionalProfile(
                user_id=prof_ver.id,
                license_number="ORMED-SY-01",
                specialty="Medicina Geral",
                health_unit_id=unit.id,
                is_verified=True,
            ),
            ProfessionalProfile(
                user_id=prof_unv.id,
                license_number="ORMED-SY-02",
                specialty="Enfermagem",
                health_unit_id=unit.id,
                is_verified=False,
            ),
        ]
    )
    db_session.commit()
    seed_demo_vaccines(db_session)
    seed_demo_epidemiology_conditions(db_session)
    for u in (pat_a, pat_b, prof_ver, prof_unv):
        db_session.refresh(u)
    return {"unit": unit, "pat_a": pat_a, "pat_b": pat_b, "prof_ver": prof_ver, "prof_unv": prof_unv}


def test_sync_auth_csrf_idempotency_conflict_and_user_isolation(client, db_session):
    """CT-OFF-07..12, CT-OFF-14: Sessão, CSRF, idempotência, conflito de slot e isolamento entre utilizadores."""
    actors = _seed_sync_actors(db_session)
    target_day = (to_luanda(utc_now()) + timedelta(days=5)).date()

    AppointmentService.create_availability(
        db_session,
        actor=actors["prof_ver"],
        data=AvailabilityCreateInput(
            starts_at=datetime.combine(target_day, datetime.min.time().replace(hour=9)),
            ends_at=datetime.combine(target_day, datetime.min.time().replace(hour=10)),
            slot_duration_minutes=30,
        ),
    )
    slots = AppointmentService.get_available_slots(
        db_session,
        professional_id=actors["prof_ver"].professional_profile.id,
        target_date_luanda=target_day,
    )
    slot_iso = slots[0].starts_at_utc.isoformat()

    # 1. Anónimo bloqueado em ping, status e push (CT-OFF-11)
    assert client.get("/api/v1/sync/ping").status_code == 401
    assert client.get("/api/v1/sync/status").status_code == 401
    assert client.post("/api/v1/sync/push", json={"operations": []}).status_code == 401

    # 2. Paciente A autenticado: ping ok com no-store, push sem CSRF -> 403
    csrf_a = _login(client, "+244960000001")
    res_ping = client.get("/api/v1/sync/ping")
    assert res_ping.status_code == 200
    assert "no-store" in res_ping.headers.get("cache-control", "")
    assert res_ping.json()["user_id"] == actors["pat_a"].id

    op_payload = {
        "operations": [
            {
                "operation_id": "op-apt-0001",
                "idempotency_key": "idem-apt-0001",
                "operation_type": "APPOINTMENT_REQUEST",
                "schema_version": 1,
                "created_at_client": "2020-01-01T00:00:00Z",  # relógio adulterado no cliente
                "payload": {
                    "professional_id": actors["prof_ver"].professional_profile.id,
                    "scheduled_start_at": slot_iso,
                    "consultation_type": "TELECONSULTA",
                    "reason_summary": "Pedido offline sincronizado",
                },
            }
        ]
    }
    assert client.post("/api/v1/sync/push", json=op_payload).status_code == 403

    # 3. Push com CSRF -> SYNCED em estado REQUESTED (nunca CONFIRMED — CT-OFF-14) e data oficial do servidor
    res_push1 = client.post(
        "/api/v1/sync/push",
        json=op_payload,
        headers={"X-CSRF-Token": csrf_a},
    )
    assert res_push1.status_code == 200
    body1 = res_push1.json()
    assert body1["synced_count"] == 1
    item1 = body1["results"][0]
    assert item1["status"] == "SYNCED"
    assert item1["replayed"] is False
    apt = db_session.get(Appointment, int(item1["entity_id"]))
    assert apt is not None and apt.status == "REQUESTED"
    assert apt.created_at.year >= 2026  # relógio adulterado de 2020 não altera data oficial

    # 4. Repetição idêntica -> replayed=True, ZERO duplicação (CT-OFF-07 & CT-OFF-08)
    res_push2 = client.post(
        "/api/v1/sync/push",
        json=op_payload,
        headers={"X-CSRF-Token": csrf_a},
    )
    assert res_push2.status_code == 200
    item2 = res_push2.json()["results"][0]
    assert item2["status"] == "SYNCED"
    assert item2["replayed"] is True
    assert item2["entity_id"] == item1["entity_id"]
    assert db_session.query(Appointment).count() == 1

    # 5. Reutilização da mesma chave com payload diferente -> CONFLICT (CT-OFF-07)
    tampered_payload = {
        "operations": [
            {
                **op_payload["operations"][0],
                "payload": {
                    **op_payload["operations"][0]["payload"],
                    "reason_summary": "Payload alterado indevidamente",
                },
            }
        ]
    }
    res_tamper = client.post(
        "/api/v1/sync/push",
        json=tampered_payload,
        headers={"X-CSRF-Token": csrf_a},
    )
    assert res_tamper.status_code == 200
    assert res_tamper.json()["results"][0]["status"] == "CONFLICT"
    assert res_tamper.json()["results"][0]["result_code"] == "IDEMPOTENCY_KEY_PAYLOAD_MISMATCH"

    # 6. Paciente B tenta o mesmo slot -> CONFLICT sem sobrescrever marcação de A (CT-OFF-09)
    # E status de Paciente B está isolado (não vê recibos de Paciente A — CT-OFF-10)
    csrf_b = _login(client, "+244960000002")
    res_status_b = client.get("/api/v1/sync/status")
    assert res_status_b.status_code == 200
    assert res_status_b.json()["recent_receipts"] == []

    res_conflict_b = client.post(
        "/api/v1/sync/push",
        json={
            "operations": [
                {
                    "operation_id": "op-apt-b001",
                    "idempotency_key": "idem-apt-b001",
                    "operation_type": "APPOINTMENT_REQUEST",
                    "schema_version": 1,
                    "payload": {
                        "professional_id": actors["prof_ver"].professional_profile.id,
                        "scheduled_start_at": slot_iso,
                        "consultation_type": "TELECONSULTA",
                    },
                }
            ]
        },
        headers={"X-CSRF-Token": csrf_b},
    )
    assert res_conflict_b.status_code == 200
    assert res_conflict_b.json()["conflict_count"] == 1
    assert res_conflict_b.json()["results"][0]["result_code"] == "APPOINTMENT_SLOT_UNAVAILABLE"


def test_sync_vaccination_rbac_forbidden_ops_schema_and_dependencies(client, db_session):
    """CT-OFF-05, 12, 15, 16: Revalidação RBAC, separação vacinal, bloqueio de QR_VERIFY offline, schema e depends_on."""
    actors = _seed_sync_actors(db_session)
    vac_a = VaccinationRepository.get_latest_vaccine_by_code(db_session, "VAC-DEMO-A")
    today_iso = to_luanda(utc_now()).date().isoformat()

    # 1. Profissional NÃO verificado tenta sincronizar dose oficial -> REJECTED 403 (CT-OFF-12 & CT-OFF-15)
    csrf_unv = _login(client, "+244960000004")
    res_unv = client.post(
        "/api/v1/sync/push",
        json={
            "operations": [
                {
                    "operation_id": "op-vac-unv1",
                    "idempotency_key": "idem-vac-unv1",
                    "operation_type": "VACCINATION_DOSE_DRAFT",
                    "schema_version": 1,
                    "payload": {
                        "patient_id": actors["pat_a"].patient_profile.id,
                        "vaccine_id": vac_a.id,
                        "dose_number": 1,
                        "administered_date": today_iso,
                    },
                }
            ]
        },
        headers={"X-CSRF-Token": csrf_unv},
    )
    assert res_unv.status_code == 200
    assert res_unv.json()["results"][0]["status"] == "REJECTED"
    assert res_unv.json()["results"][0]["http_status"] == 403
    assert db_session.query(VaccinationRecord).count() == 0

    # 2. Paciente tenta: (a) QR_VERIFY offline -> REJECTED; (b) schema v99 -> REJECTED;
    #    (c) declaração própria -> SYNCED como DECLARED_UNVERIFIED; (d) operação dependente de pai inexistente -> NEEDS_REVIEW
    csrf_a = _login(client, "+244960000001")
    res_pat = client.post(
        "/api/v1/sync/push",
        json={
            "operations": [
                {
                    "operation_id": "op-qr-off1",
                    "idempotency_key": "idem-qr-off1",
                    "operation_type": "QR_VERIFY",
                    "schema_version": 1,
                    "payload": {"token": "tentativa-offline"},
                },
                {
                    "operation_id": "op-schema-99",
                    "idempotency_key": "idem-schema-99",
                    "operation_type": "VACCINATION_PATIENT_DECLARATION",
                    "schema_version": 99,
                    "payload": {},
                },
                {
                    "operation_id": "op-decl-001",
                    "idempotency_key": "idem-decl-001",
                    "operation_type": "VACCINATION_PATIENT_DECLARATION",
                    "schema_version": 1,
                    "payload": {
                        "vaccine_id": vac_a.id,
                        "dose_number": 1,
                        "administered_date": today_iso,
                        "notes": "Texto clínico sensível que não vai ao AuditLog",
                    },
                },
                {
                    "operation_id": "op-dep-child1",
                    "idempotency_key": "idem-dep-child1",
                    "operation_type": "VACCINATION_PATIENT_DECLARATION",
                    "schema_version": 1,
                    "depends_on": ["op-inexistente-pai"],
                    "payload": {
                        "vaccine_id": vac_a.id,
                        "dose_number": 2,
                        "administered_date": today_iso,
                    },
                },
            ]
        },
        headers={"X-CSRF-Token": csrf_a},
    )
    assert res_pat.status_code == 200
    by_op = {r["operation_id"]: r for r in res_pat.json()["results"]}
    assert by_op["op-qr-off1"]["status"] == "REJECTED"
    assert by_op["op-qr-off1"]["result_code"] == "UNSUPPORTED_OFFLINE_OPERATION"
    assert by_op["op-schema-99"]["status"] == "REJECTED"
    assert by_op["op-schema-99"]["result_code"] == "UNSUPPORTED_SCHEMA_VERSION"
    assert by_op["op-decl-001"]["status"] == "SYNCED"
    assert by_op["op-dep-child1"]["status"] == "NEEDS_REVIEW"
    assert by_op["op-dep-child1"]["result_code"] == "DEPENDENCY_NOT_SATISFIED"

    rec = db_session.get(VaccinationRecord, int(by_op["op-decl-001"]["entity_id"]))
    assert rec is not None and rec.verification_status == "DECLARED_UNVERIFIED"

    # Confirmar que conteúdo clínico da nota NÃO foi gravado em AuditLog nem em SyncOperationReceipt
    for log in db_session.query(AuditLog).all():
        assert "Texto clínico sensível" not in (log.metadata_json or "")
    for receipt in db_session.query(SyncOperationReceipt).all():
        assert len(receipt.payload_hash) == 64
        assert "Texto clínico sensível" not in receipt.result_message
