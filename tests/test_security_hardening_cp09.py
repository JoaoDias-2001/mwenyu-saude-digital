from datetime import date, timedelta
import logging
from pathlib import Path
import re
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app.core.config import DEFAULT_DEV_SECRET_KEY, Settings
from app.core.logging import SensitiveDataRedactionFilter, redact_sensitive_text
from app.core.rate_limit import reset_login_rate_limiter
from app.core.security import hash_password
from app.main import create_app
from app.models import (
    AuditLog,
    HealthUnit,
    PatientProfile,
    ProfessionalProfile,
    User,
    UserSession,
)
from app.models.base import utc_now
from app.repositories.vaccination_repository import VaccinationRepository
from app.services.appointments.timezone_utils import to_luanda
from app.services.sync import reset_sync_rate_limiter
from scripts.backup_db import create_sqlite_backup
from scripts.restore_db import restore_sqlite_backup
from scripts.security_audit import (
    generate_cyclonedx_sbom,
    scan_python_ast_security,
    scan_secrets,
)
from scripts.seed_demo_vaccines import seed_demo_vaccines


def _extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "Token CSRF não encontrado no HTML"
    return match.group(1)


def _seed_sec_actors(db_session):
    reset_login_rate_limiter()
    reset_sync_rate_limiter()
    unit = HealthUnit(
        code="HU-SEC-09",
        name="Centro Demo Segurança Luanda",
        unit_type="CENTRO_SAUDE",
        province="Luanda",
        municipality="Kilamba Kiaxi",
    )
    db_session.add(unit)
    db_session.flush()

    pat_a = User(
        full_name="Paciente Sec A",
        phone="+244970000001",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    pat_b = User(
        full_name="Paciente Sec B",
        phone="+244970000002",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    prof_ver = User(
        full_name="Dr. Sec Verificado",
        phone="+244970000003",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    admin = User(
        full_name="Admin Sec CP09",
        phone="+244970000004",
        password_hash=hash_password("SenhaForte#2026"),
        role="ADMIN",
    )
    db_session.add_all([pat_a, pat_b, prof_ver, admin])
    db_session.flush()

    db_session.add_all(
        [
            PatientProfile(
                user_id=pat_a.id,
                patient_code="MW-PAT-SEC01",
                date_of_birth=date(1996, 3, 15),
                sex="F",
                province="Luanda",
                municipality="Kilamba Kiaxi",
                default_health_unit_id=unit.id,
            ),
            PatientProfile(
                user_id=pat_b.id,
                patient_code="MW-PAT-SEC02",
                date_of_birth=date(1991, 7, 22),
                sex="M",
                province="Luanda",
                municipality="Kilamba Kiaxi",
                default_health_unit_id=unit.id,
            ),
            ProfessionalProfile(
                user_id=prof_ver.id,
                license_number="ORMED-SEC-09",
                specialty="Saúde Pública",
                health_unit_id=unit.id,
                is_verified=True,
            ),
        ]
    )
    db_session.commit()
    seed_demo_vaccines(db_session)
    for u in (pat_a, pat_b, prof_ver, admin):
        db_session.refresh(u)
    return {"unit": unit, "pat_a": pat_a, "pat_b": pat_b, "prof_ver": prof_ver, "admin": admin}


def test_ct_sec_01_login_ip_rate_limit_and_audit(client, db_session, monkeypatch):
    """CT-SEC-01: Rate limiting por IP no login devolve HTTP 429 com Retry-After e regista auditoria."""
    _seed_sec_actors(db_session)
    from app.core import config as config_mod

    monkeypatch.setattr(config_mod.settings, "login_ip_rate_limit_max_failures", 4)
    reset_login_rate_limiter()

    for idx in range(4):
        res = client.post(
            "/auth/login",
            data={"identifier": f"+24497999900{idx}", "password": "SenhaErrada#2026"},
        )
        assert res.status_code == 401

    res_limited = client.post(
        "/auth/login",
        data={"identifier": "+244970000001", "password": "SenhaErrada#2026"},
    )
    assert res_limited.status_code == 429
    assert int(res_limited.headers.get("retry-after", "0")) >= 1
    assert db_session.query(AuditLog).filter_by(action="LOGIN_RATE_LIMITED", outcome="DENIED").count() >= 1
    reset_login_rate_limiter()


def test_ct_sec_08_09_13_sqli_mass_assignment_and_health_data_separation(client, db_session):
    """CT-SEC-08, CT-SEC-09, CT-SEC-13: SQLi neutralizada, Mass Assignment rejeitado (422) e Admin sem acesso clínico."""
    actors = _seed_sec_actors(db_session)

    # Login como Paciente A
    assert (
        client.post(
            "/auth/login",
            data={"identifier": "+244970000001", "password": "SenhaForte#2026"},
            follow_redirects=False,
        ).status_code
        == 303
    )
    csrf_pat = _extract_csrf(client.get("/profile").text)

    # CT-SEC-08: Pesquisa no catálogo com payload SQL Injection não altera consultas nem derruba tabelas
    res_sqli = client.get("/vaccination/catalog", params={"search": "' OR '1'='1'; DROP TABLE users;--"})
    assert res_sqli.status_code == 200
    assert db_session.query(User).count() == 4

    # CT-SEC-09: Mass Assignment em /api/v1/sync/push com campo privilegiado extra -> HTTP 422
    res_mass = client.post(
        "/api/v1/sync/push",
        json={
            "role": "ADMIN",
            "is_verified": True,
            "operations": [
                {
                    "operation_id": "op-mass-0001",
                    "idempotency_key": "idem-mass-0001",
                    "operation_type": "VACCINATION_PATIENT_DECLARATION",
                    "schema_version": 1,
                    "user_id": actors["pat_b"].id,
                    "payload": {},
                }
            ],
        },
        headers={"X-CSRF-Token": csrf_pat},
    )
    assert res_mass.status_code == 422

    # CT-SEC-13: Admin autenticado NÃO acede a dados de saúde individuais de pacientes
    assert (
        client.post(
            "/auth/login",
            data={"identifier": "+244970000004", "password": "SenhaForte#2026"},
            follow_redirects=False,
        ).status_code
        == 303
    )
    assert client.get(f"/api/v1/patients/{actors['pat_a'].patient_profile.id}/profile").status_code == 403
    assert client.get("/vaccination/wallet").status_code == 403
    assert client.get("/triage/history").status_code == 403


def test_ct_sec_10_11_21_headers_cors_hsts_and_production_hardening():
    """CT-SEC-10, CT-SEC-11, CT-SEC-21: Cabeçalhos, HSTS apenas HTTPS, CORS restrito, prod sem /openapi.json nem stack trace."""
    # Guardrails de produção (CT-SEC-21 — isolados do .env local via _env_file=None)
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(
            _env_file=None,
            app_env="production",
            debug=False,
            cookie_secure=True,
            secret_key=DEFAULT_DEV_SECRET_KEY,
        )
    with pytest.raises(ValueError, match="COOKIE_SECURE"):
        Settings(
            _env_file=None,
            app_env="production",
            debug=False,
            cookie_secure=False,
            secret_key="Prod#Key!2026_Extremely_Strong_And_Unique_32Chars",
        )
    with pytest.raises(ValueError, match="DEBUG"):
        Settings(
            _env_file=None,
            app_env="production",
            debug=True,
            cookie_secure=True,
            secret_key="Prod#Key!2026_Extremely_Strong_And_Unique_32Chars",
        )
    with pytest.raises(ValueError, match="CORS wildcard"):
        Settings(_env_file=None, cors_allowed_origins="*")
    with pytest.raises(ValueError, match="HTTPS"):
        Settings(
            _env_file=None,
            app_env="production",
            debug=False,
            cookie_secure=True,
            secret_key="Prod#Key!2026_Extremely_Strong_And_Unique_32Chars",
            cors_allowed_origins="http://localhost:3000",
        )

    prod_cfg = Settings(
        _env_file=None,
        app_env="production",
        debug=False,
        cookie_secure=True,
        secret_key="Prod#Key!2026_Extremely_Strong_And_Unique_32Chars",
        cors_allowed_origins="https://mwenyu.ao",
    )
    prod_app = create_app(custom_settings=prod_cfg)

    @prod_app.get("/api/v1/_trigger_error_test")
    def _boom():
        raise RuntimeError("Segredo interno da pilha que nunca pode vazar")

    with TestClient(prod_app, raise_server_exceptions=False) as prod_client:
        # Documentação interativa e schema OpenAPI desactivados em produção
        assert prod_client.get("/docs").status_code == 404
        assert prod_client.get("/openapi.json").status_code == 404

        # Cabeçalhos HTTP em pedido HTTP vs HTTPS (HSTS condicional)
        res_http = prod_client.get("/api/v1/health")
        assert res_http.status_code == 200
        assert res_http.headers.get("x-content-type-options") == "nosniff"
        assert res_http.headers.get("x-frame-options") == "DENY"
        assert res_http.headers.get("x-permitted-cross-domain-policies") == "none"
        assert "form-action 'self'" in res_http.headers.get("content-security-policy", "")
        assert "camera=()" in res_http.headers.get("permissions-policy", "")
        assert "strict-transport-security" not in res_http.headers

        res_https = prod_client.get(
            "/api/v1/health",
            headers={"X-Forwarded-Proto": "https"},
        )
        assert "max-age=" in res_https.headers.get("strict-transport-security", "")

        # CORS: origem autorizada aceite; origem maliciosa bloqueada (CT-SEC-11)
        res_cors_ok = prod_client.options(
            "/api/v1/health",
            headers={
                "Origin": "https://mwenyu.ao",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert res_cors_ok.headers.get("access-control-allow-origin") == "https://mwenyu.ao"
        assert res_cors_ok.headers.get("access-control-allow-credentials") == "true"

        res_cors_bad = prod_client.options(
            "/api/v1/health",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert res_cors_bad.headers.get("access-control-allow-origin") is None

        # Handler 500 sem exposição de stack trace nem detalhes da excepção
        res_500 = prod_client.get("/api/v1/_trigger_error_test")
        assert res_500.status_code == 500
        assert "Segredo interno" not in res_500.text
        assert "Traceback" not in res_500.text


def test_ct_sec_15_sync_blocked_after_privilege_revocation(client, db_session):
    """CT-SEC-15 + complementar: Sincronização offline rejeitada após revogação da verificação profissional."""
    actors = _seed_sec_actors(db_session)
    vac_a = VaccinationRepository.get_latest_vaccine_by_code(db_session, "VAC-DEMO-A")
    today_iso = to_luanda(utc_now()).date().isoformat()

    # Profissional entra enquanto verificado
    assert (
        client.post(
            "/auth/login",
            data={"identifier": "+244970000003", "password": "SenhaForte#2026"},
            follow_redirects=False,
        ).status_code
        == 303
    )
    csrf_prof = _extract_csrf(client.get("/profile").text)

    # Privilégio clínico revogado entretanto na BD
    actors["prof_ver"].professional_profile.is_verified = False
    db_session.commit()

    # Tentativa de sincronizar dose preparada offline -> REJECTED 403
    res_sync = client.post(
        "/api/v1/sync/push",
        json={
            "operations": [
                {
                    "operation_id": "op-rev-0001",
                    "idempotency_key": "idem-rev-0001",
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
        headers={"X-CSRF-Token": csrf_prof},
    )
    assert res_sync.status_code == 200
    assert res_sync.json()["results"][0]["status"] == "REJECTED"
    assert res_sync.json()["results"][0]["http_status"] == 403


def test_ct_sec_18_log_redaction_filter():
    """CT-SEC-18: Filtro de redacção remove tokens QR, cookies de sessão, CSRF e passwords dos logs."""
    raw_msg = (
        'GET /professional/qr/verify?token=RAW_QR_SECRET_TOKEN_12345&x=1 '
        'Cookie: mwenyu_session=SESSION_COOKIE_SECRET_999 '
        'X-CSRF-Token: CSRF_SECRET_888 Authorization: Bearer BEARER_SECRET_777 '
        '{"password": "MyRealPassword#2026"}'
    )
    cleaned = redact_sensitive_text(raw_msg)
    for leaked in (
        "RAW_QR_SECRET_TOKEN_12345",
        "SESSION_COOKIE_SECRET_999",
        "CSRF_SECRET_888",
        "BEARER_SECRET_777",
        "MyRealPassword#2026",
    ):
        assert leaked not in cleaned
    assert "[REDACTED]" in cleaned

    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Pedido %s",
        args=("/professional/qr/verify?token=OPAQUE_SECRET_XYZ",),
        exc_info=None,
    )
    assert SensitiveDataRedactionFilter().filter(record) is True
    assert "OPAQUE_SECRET_XYZ" not in record.getMessage()


def test_ct_sec_19_backup_restore_and_tamper_detection(tmp_path: Path):
    """CT-SEC-19: Backup consistente SQLite, restauração isolada validada e detecção de adulteração SHA-256."""
    source_db = tmp_path / "source.db"
    conn = sqlite3.connect(str(source_db))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("CREATE TABLE demo_items (id INTEGER PRIMARY KEY, label TEXT NOT NULL);")
    conn.execute("INSERT INTO demo_items (label) VALUES ('registo-sintetico-1');")
    conn.commit()
    conn.close()

    backup_dir = tmp_path / "backups"
    meta = create_sqlite_backup(source_db_path=source_db, backup_dir=backup_dir, retain_count=5)
    backup_file = backup_dir / meta["backup_file"]
    assert backup_file.exists()
    assert meta["integrity_check"] == "ok"
    assert meta["foreign_key_violations"] == 0

    restored_db = tmp_path / "restored_isolated.db"
    res = restore_sqlite_backup(backup_file=backup_file, target_db_path=restored_db, verify_checksum=True)
    assert res["integrity_check"] == "ok"
    assert res["sha256_verified"] is True

    r_conn = sqlite3.connect(str(restored_db))
    try:
        rows = r_conn.execute("SELECT label FROM demo_items;").fetchall()
        assert rows == [("registo-sintetico-1",)]
    finally:
        r_conn.close()

    # Adulterar 1 byte do backup -> restauração deve abortar por SHA-256 divergente
    with backup_file.open("r+b") as fh:
        fh.seek(0)
        first = fh.read(1)
        fh.seek(0)
        fh.write(bytes([first[0] ^ 0xFF]))

    with pytest.raises(ValueError, match="SHA-256 divergente"):
        restore_sqlite_backup(
            backup_file=backup_file,
            target_db_path=tmp_path / "should_fail.db",
            verify_checksum=True,
        )


def test_ct_sec_12_20_static_secret_scan_ast_and_sbom():
    """CT-SEC-12 & CT-SEC-20: Zero segredos expostos, zero alertas AST críticos e SBOM CycloneDX 1.5 válida."""
    assert scan_secrets() == []
    assert scan_python_ast_security() == []

    sbom = generate_cyclonedx_sbom()
    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["specVersion"] == "1.5"
    assert len(sbom["components"]) >= 10
