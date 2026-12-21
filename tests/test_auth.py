import re
from app.core.config import settings
from app.models import AuditLog, ConsentRecord, HealthUnit, User
from scripts.create_admin import create_admin_user


def _extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "Token CSRF não encontrado no HTML renderizado."
    return match.group(1)


def _register_patient_http(client, *, phone="+244924000001", email="pac1@mwenyu.local", consent="true"):
    data = {
        "full_name": "Maria Teste Paciente",
        "phone": phone,
        "email": email,
        "password": "SenhaForte#2026",
        "date_of_birth": "1998-04-12",
        "sex": "F",
        "province": "Luanda",
        "municipality": "Belas",
    }
    if consent is not None:
        data["consent_data_processing"] = consent
    return client.post("/auth/register", data=data, follow_redirects=False)


def test_ct_aut_01_patient_registration_persists_argon2_consent_and_audit(client, db_session):
    """CT-AUT-01: Registo de paciente via HTTP exige consentimento, gera Argon2id e AuditLog."""
    res = _register_patient_http(client)
    assert res.status_code == 303
    assert res.headers["location"] == "/auth/login?registered=patient"

    user = db_session.query(User).filter_by(phone="+244924000001").one()
    assert user.password_hash.startswith("$argon2id$")
    assert "SenhaForte#2026" not in user.password_hash

    consents = db_session.query(ConsentRecord).filter_by(user_id=user.id).all()
    assert len(consents) == 1
    assert consents[0].consent_type == "DATA_PROCESSING"
    assert consents[0].granted is True

    audits = db_session.query(AuditLog).filter_by(action="PATIENT_REGISTERED", actor_user_id=user.id).all()
    assert len(audits) == 1


def test_ct_aut_02_registration_rejected_without_consent(client, db_session):
    """CT-AUT-02: Registo sem consentimento informado é rejeitado com HTTP 400 e mensagem clara."""
    res = _register_patient_http(client, phone="+244924000002", email="sem@mwenyu.local", consent=None)
    assert res.status_code == 400
    assert "consentimento informado" in res.text.lower()
    assert db_session.query(User).filter_by(phone="+244924000002").first() is None


def test_ct_aut_03_login_cookie_flags_and_server_side_logout(client):
    """CT-AUT-03: Login emite cookie HttpOnly/SameSite=Lax e logout invalida sessão no servidor."""
    _register_patient_http(client, phone="+244924000003", email="sess@mwenyu.local")

    res_login = client.post(
        "/auth/login",
        data={"identifier": "+244924000003", "password": "SenhaForte#2026"},
        follow_redirects=False,
    )
    assert res_login.status_code == 303
    assert res_login.headers["location"] == "/patient/dashboard"

    set_cookie = res_login.headers.get("set-cookie", "").lower()
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie

    old_cookie_value = client.cookies.get(settings.session_cookie_name)
    assert old_cookie_value is not None

    dash = client.get("/patient/dashboard")
    assert dash.status_code == 200
    csrf_token = _extract_csrf_token(dash.text)

    res_logout = client.post(
        "/auth/logout",
        data={"csrf_token": csrf_token},
        follow_redirects=False,
    )
    assert res_logout.status_code == 303
    assert res_logout.headers["location"] == "/auth/login?logged_out=1"

    # Reutilizar manualmente o cookie antigo falha (sessão revogada no servidor)
    client.cookies.set(settings.session_cookie_name, old_cookie_value)
    assert client.get("/api/v1/auth/me").status_code == 401


def test_ct_aut_04_lockout_after_five_failed_logins(client, db_session):
    """CT-AUT-04: 5 tentativas falhadas consecutivas bloqueiam a conta e auditam eventos."""
    _register_patient_http(client, phone="+244924000004", email="lockhttp@mwenyu.local")

    for _ in range(4):
        res = client.post(
            "/auth/login",
            data={"identifier": "+244924000004", "password": "Errada#2026"},
        )
        assert res.status_code == 401
        assert "Credenciais inválidas" in res.text

    res_fifth = client.post(
        "/auth/login",
        data={"identifier": "+244924000004", "password": "Errada#2026"},
    )
    assert res_fifth.status_code == 423
    assert "temporariamente bloqueada" in res_fifth.text.lower()

    failed_logs = db_session.query(AuditLog).filter_by(action="LOGIN_FAILED", outcome="DENIED").all()
    locked_logs = db_session.query(AuditLog).filter_by(action="LOGIN_LOCKED", outcome="DENIED").all()
    assert len(failed_logs) == 4
    assert len(locked_logs) == 1


def test_ct_aut_05_unverified_professional_blocked_until_admin_approval(client, db_session):
    """CT-AUT-05: Profissional não verificado não acede ao painel clínico até aprovação do Admin."""
    unit = HealthUnit(
        code="HU-AUT-05",
        name="Centro Demo Verificação",
        unit_type="CENTRO_SAUDE",
        province="Luanda",
        municipality="Luanda",
    )
    db_session.add(unit)
    db_session.commit()

    res_reg = client.post(
        "/auth/register/professional",
        data={
            "full_name": "Dr. Pendente Demo",
            "phone": "+244924000005",
            "email": "pendente@mwenyu.local",
            "password": "SenhaForte#2026",
            "license_number": "ORMED-AUT-05",
            "specialty": "Medicina Geral",
            "health_unit_id": str(unit.id),
        },
        follow_redirects=False,
    )
    assert res_reg.status_code == 303

    # Profissional faz login -> é reencaminhado para /profile com aviso e bloqueado em /professional/dashboard
    res_login = client.post(
        "/auth/login",
        data={"identifier": "+244924000005", "password": "SenhaForte#2026"},
        follow_redirects=False,
    )
    assert res_login.status_code == 303
    assert res_login.headers["location"] == "/profile?pending_verification=1"
    assert client.get("/professional/dashboard").status_code == 403

    # Admin aprova profissional via router administrativo
    create_admin_user(
        db_session,
        full_name="Admin Aprovador",
        phone="+244924000099",
        password="AdminForte#2026",
    )
    client.post(
        "/auth/login",
        data={"identifier": "+244924000099", "password": "AdminForte#2026"},
        follow_redirects=False,
    )
    prof_page = client.get("/admin/professionals")
    assert prof_page.status_code == 200
    admin_csrf = _extract_csrf_token(prof_page.text)

    prof_user = db_session.query(User).filter_by(phone="+244924000005").one()
    res_verify = client.post(
        f"/admin/professionals/{prof_user.professional_profile.id}/verify",
        data={"csrf_token": admin_csrf, "is_verified": "true"},
        follow_redirects=False,
    )
    assert res_verify.status_code == 303

    # Profissional volta a entrar e agora acede ao painel profissional -> 200
    res_login_after = client.post(
        "/auth/login",
        data={"identifier": "+244924000005", "password": "SenhaForte#2026"},
        follow_redirects=False,
    )
    assert res_login_after.status_code == 303
    assert res_login_after.headers["location"] == "/professional/dashboard"
    assert client.get("/professional/dashboard").status_code == 200
