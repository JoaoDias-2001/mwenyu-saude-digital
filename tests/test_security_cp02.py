from datetime import date, timedelta
import re
from app.core.config import settings
from app.core.security import hash_token_sha256
from app.models import AuditLog, User
from app.models.base import utc_now
from app.repositories.session_repository import SessionRepository
from app.schemas.auth import PatientRegisterInput
from app.services.auth_service import AuthService
from scripts.create_admin import create_admin_user


def _extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


def test_ct_seg_02_session_rotation_and_inactivity_expiration_end_to_end(client, db_session):
    """CT-SEG-02: Login gera novo token revogando o anterior; inactividade invalida cookie."""
    AuthService.register_patient(
        db_session,
        PatientRegisterInput(
            full_name="Paciente Rotação",
            phone="+244926000001",
            password="SenhaForte#2026",
            date_of_birth=date(1999, 1, 15),
            sex="M",
            province="Luanda",
            municipality="Luanda",
            consent_data_processing=True,
        ),
    )

    client.post(
        "/auth/login",
        data={"identifier": "+244926000001", "password": "SenhaForte#2026"},
        follow_redirects=False,
    )
    token_1 = client.cookies.get(settings.session_cookie_name)
    assert token_1 is not None

    # Novo login com cookie existente roda a sessão e revoga token_1
    client.post(
        "/auth/login",
        data={"identifier": "+244926000001", "password": "SenhaForte#2026"},
        follow_redirects=False,
    )
    token_2 = client.cookies.get(settings.session_cookie_name)
    assert token_2 is not None and token_2 != token_1

    sess_1 = SessionRepository.get_by_token_hash(db_session, hash_token_sha256(token_1))
    assert sess_1 is not None and sess_1.revoked_at is not None

    # Simular inactividade superior a session_max_age_seconds na sessão 2
    sess_2 = SessionRepository.get_by_token_hash(db_session, hash_token_sha256(token_2))
    sess_2.last_activity_at = utc_now() - timedelta(seconds=settings.session_max_age_seconds + 30)
    db_session.commit()

    assert client.get("/api/v1/auth/me").status_code == 401


def test_ct_seg_03_csrf_blocks_real_mutating_routes_without_token(client, db_session):
    """CT-SEG-03: POST em /profile, /profile/consents e /auth/logout falha sem CSRF."""
    AuthService.register_patient(
        db_session,
        PatientRegisterInput(
            full_name="Paciente CSRF Real",
            phone="+244926000002",
            password="SenhaForte#2026",
            date_of_birth=date(1999, 2, 20),
            sex="F",
            province="Luanda",
            municipality="Luanda",
            consent_data_processing=True,
        ),
    )
    client.post(
        "/auth/login",
        data={"identifier": "+244926000002", "password": "SenhaForte#2026"},
        follow_redirects=False,
    )

    assert client.post("/profile", data={"full_name": "Alterado Sem CSRF"}).status_code == 403
    assert client.post(
        "/profile/consents",
        data={"consent_type": "OFFLINE_LOCAL_CACHE", "granted": "true"},
    ).status_code == 403
    assert client.post("/auth/logout").status_code == 403

    # Com cabeçalho X-CSRF-Token (padrão HTMX) o pedido é aceite
    profile_page = client.get("/profile")
    csrf = _extract_csrf_token(profile_page.text)
    res_ok = client.post(
        "/profile",
        data={"full_name": "Alterado Com Header CSRF"},
        headers={settings.csrf_header_name: csrf},
        follow_redirects=False,
    )
    assert res_ok.status_code == 303


def test_ct_seg_04_xss_payload_is_escaped_and_csp_is_present(client, db_session):
    """CT-SEG-04: Payload XSS no nome do utilizador é neutralizado via auto-escaping Jinja2 + CSP."""
    xss_payload = '<script>alert("xss")</script>'
    AuthService.register_patient(
        db_session,
        PatientRegisterInput(
            full_name=xss_payload,
            phone="+244926000003",
            password="SenhaForte#2026",
            date_of_birth=date(1999, 3, 10),
            sex="F",
            province="Luanda",
            municipality="Luanda",
            consent_data_processing=True,
        ),
    )
    client.post(
        "/auth/login",
        data={"identifier": "+244926000003", "password": "SenhaForte#2026"},
        follow_redirects=False,
    )

    res = client.get("/patient/dashboard")
    assert res.status_code == 200
    assert xss_payload not in res.text
    assert "&lt;script&gt;alert(&#34;xss&#34;)&lt;/script&gt;" in res.text
    assert "script-src 'self'" in res.headers["content-security-policy"]


def test_ct_seg_05_sql_injection_neutralized_on_login_and_admin_search(client, db_session):
    """CT-SEG-05: Payloads de SQL Injection no login e na pesquisa administrativa são neutralizados."""
    admin = create_admin_user(
        db_session,
        full_name="Admin SQLi",
        phone="+244926000004",
        password="AdminForte#2026",
    )

    # Tentativa SQLi no login
    res_sqli_login = client.post(
        "/auth/login",
        data={"identifier": "' OR '1'='1", "password": "' OR '1'='1"},
    )
    assert res_sqli_login.status_code == 401

    # Tentativa SQLi no filtro de pesquisa de utilizadores
    client.post(
        "/auth/login",
        data={"identifier": admin.phone, "password": "AdminForte#2026"},
        follow_redirects=False,
    )
    res_sqli_search = client.get("/admin/users", params={"search": "'; DROP TABLE users; --"})
    assert res_sqli_search.status_code == 200
    assert db_session.query(User).count() == 1


def test_ct_seg_07_no_store_and_security_headers_on_authenticated_html_routes(client, db_session):
    """CT-SEG-07: Rotas HTML autenticadas devolvem Cache-Control: no-store, private e headers."""
    admin = create_admin_user(
        db_session,
        full_name="Admin Headers",
        phone="+244926000005",
        password="AdminForte#2026",
    )
    client.post(
        "/auth/login",
        data={"identifier": admin.phone, "password": "AdminForte#2026"},
        follow_redirects=False,
    )

    for path in ("/profile", "/profile/consents", "/admin/dashboard", "/admin/audit-logs"):
        res = client.get(path)
        assert res.status_code == 200
        assert "no-store" in res.headers.get("cache-control", "")
        assert "private" in res.headers.get("cache-control", "")
        assert res.headers.get("x-content-type-options") == "nosniff"
        assert res.headers.get("x-frame-options") == "DENY"

    # Nenhuma rota de eliminação de AuditLog existe (CT-SEG-06)
    res_del = client.delete("/admin/audit-logs")
    assert res_del.status_code == 405
