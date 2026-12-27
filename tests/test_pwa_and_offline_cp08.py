from datetime import date
from pathlib import Path
import re

from app.core.security import hash_password
from app.models import HealthUnit, PatientProfile, User
from app.services.sync import reset_sync_rate_limiter

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


def test_pwa_manifest_icons_and_service_worker_security_policy(client):
    """CT-OFF-01, CT-OFF-02, CT-OFF-17: Manifesto válido, ícones 200 OK e SW sem cache de rotas privadas."""
    res_manifest = client.get("/manifest.webmanifest")
    assert res_manifest.status_code == 200
    assert "application/manifest+json" in res_manifest.headers.get("content-type", "")
    manifest = res_manifest.json()
    assert manifest["name"] == "MWENYU Saúde Digital"
    assert manifest["display"] == "standalone"
    assert manifest["start_url"] == "/"
    assert manifest["scope"] == "/"
    assert len(manifest["icons"]) >= 2

    for icon in manifest["icons"]:
        icon_resp = client.get(icon["src"])
        assert icon_resp.status_code == 200, f"Ícone PWA indisponível: {icon['src']}"
        assert len(icon_resp.content) > 100

    res_sw = client.get("/sw.js")
    assert res_sw.status_code == 200
    assert "application/javascript" in res_sw.headers.get("content-type", "")
    assert res_sw.headers.get("service-worker-allowed") == "/"
    assert "no-cache" in res_sw.headers.get("cache-control", "")

    sw_code = res_sw.text
    for sensitive_prefix in (
        '"/api/"',
        '"/auth"',
        '"/profile"',
        '"/patient"',
        '"/professional"',
        '"/admin"',
        '"/triage"',
        '"/appointments"',
        '"/vaccination"',
        '"/epidemiology"',
    ):
        assert sensitive_prefix in sw_code, f"Prefixo sensível ausente de NO_CACHE_PREFIXES: {sensitive_prefix}"
    assert "no-store" in sw_code and "private" in sw_code
    assert "deleteDatabase" not in sw_code


def test_offline_page_head_manifest_and_static_js_security_invariants(client):
    """CT-OFF-03, CT-OFF-13, CT-OFF-18, CT-OFF-19: Página /offline, zero Web Storage para segredos, locks e anti-XSS."""
    res_home = client.get("/")
    assert res_home.status_code == 200
    assert 'href="/manifest.webmanifest"' in res_home.text

    res_offline = client.get("/offline")
    assert res_offline.status_code == 200
    assert "Continuidade Offline e Sincronização" in res_offline.text
    assert "/static/js/offline/outbox.js" in res_offline.text
    assert "/static/js/offline/sync-engine.js" in res_offline.text

    offline_js_dir = PROJECT_ROOT / "app" / "static" / "js" / "offline"
    expected_scripts = [
        "crypto-store.js",
        "db.js",
        "outbox.js",
        "sync-engine.js",
        "ui-sync.js",
        "pwa-bootstrap.js",
    ]
    combined = ""
    for script_name in expected_scripts:
        script_path = offline_js_dir / script_name
        assert script_path.exists(), f"Módulo offline ausente: {script_name}"
        resp = client.get(f"/static/js/offline/{script_name}")
        assert resp.status_code == 200
        code = script_path.read_text(encoding="utf-8")
        assert "localStorage" not in code, f"Uso proibido de localStorage em {script_name}"
        assert "sessionStorage" not in code, f"Uso proibido de sessionStorage em {script_name}"
        assert ".innerHTML" not in code, f"Uso inseguro de innerHTML em {script_name}"
        combined += "\n" + code

    assert "AES-GCM" in combined
    assert "PROHIBITED_FIELDS" in combined
    assert "navigator.locks" in combined
    assert "QuotaExceededError" in combined
    assert "Retry-After" in combined
    assert 'current.status === "SYNCED"' in combined


def test_sync_push_rate_limit_returns_429_with_retry_after(client, db_session):
    """Fase 5.5 & Fase 6: Rate-limit devolve HTTP 429 com cabeçalho Retry-After."""
    reset_sync_rate_limiter()
    unit = HealthUnit(
        code="HU-RL-08",
        name="Centro Demo Rate Limit",
        unit_type="CENTRO_SAUDE",
        province="Luanda",
        municipality="Belas",
    )
    db_session.add(unit)
    db_session.flush()
    user = User(
        full_name="Paciente Rate Limit",
        phone="+244961000001",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    db_session.add(user)
    db_session.flush()
    db_session.add(
        PatientProfile(
            user_id=user.id,
            patient_code="MW-PAT-RL08",
            date_of_birth=date(1998, 1, 1),
            sex="M",
            province="Luanda",
            municipality="Belas",
            default_health_unit_id=unit.id,
        )
    )
    db_session.commit()

    res_login = client.post(
        "/auth/login",
        data={"identifier": "+244961000001", "password": "SenhaForte#2026"},
        follow_redirects=False,
    )
    assert res_login.status_code == 303
    csrf = _extract_csrf(client.get("/profile").text)

    from app.services.sync import sync_service

    for _ in range(sync_service._RATE_LIMIT_MAX_REQUESTS):
        assert sync_service.check_sync_rate_limit(user.id) is None

    res_429 = client.post(
        "/api/v1/sync/push",
        json={
            "operations": [
                {
                    "operation_id": "op-rl-0001",
                    "idempotency_key": "idem-rl-0001",
                    "operation_type": "QR_VERIFY",
                    "schema_version": 1,
                    "payload": {},
                }
            ]
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert res_429.status_code == 429
    assert int(res_429.headers.get("retry-after", "0")) >= 1
    reset_sync_rate_limiter()
