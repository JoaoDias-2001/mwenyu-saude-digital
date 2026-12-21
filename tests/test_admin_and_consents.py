from datetime import date
import re
from app.core.config import settings
from app.models import AuditLog, ConsentRecord, HealthUnit, User
from app.schemas.auth import PatientRegisterInput
from app.services.auth_service import AuthService
from scripts.create_admin import create_admin_user


def _extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


def test_admin_health_unit_crud_and_audit_log_filtering(client, db_session):
    """Valida criação/actualização de HealthUnit e consulta filtrada de AuditLog."""
    admin = create_admin_user(
        db_session,
        full_name="Admin Unidades",
        phone="+244927000001",
        password="AdminForte#2026",
    )
    client.post(
        "/auth/login",
        data={"identifier": admin.phone, "password": "AdminForte#2026"},
        follow_redirects=False,
    )

    page = client.get("/admin/health-units")
    assert page.status_code == 200
    csrf = _extract_csrf_token(page.text)

    res_create = client.post(
        "/admin/health-units",
        data={
            "csrf_token": csrf,
            "code": "HU-NAM-01",
            "name": "Centro Saúde Namibe Demo",
            "unit_type": "CENTRO_SAUDE",
            "province": "Namibe",
            "municipality": "Moçâmedes",
        },
        follow_redirects=False,
    )
    assert res_create.status_code == 303

    unit = db_session.query(HealthUnit).filter_by(code="HU-NAM-01").one()
    res_update = client.post(
        f"/admin/health-units/{unit.id}/update",
        data={
            "csrf_token": csrf,
            "name": "Hospital Municipal Moçâmedes Demo",
            "unit_type": "HOSPITAL_MUNICIPAL",
            "province": "Namibe",
            "municipality": "Moçâmedes",
            "is_active": "true",
        },
        follow_redirects=False,
    )
    assert res_update.status_code == 303

    db_session.expire_all()
    refreshed = db_session.get(HealthUnit, unit.id)
    assert refreshed.name == "Hospital Municipal Moçâmedes Demo"
    assert refreshed.unit_type == "HOSPITAL_MUNICIPAL"

    audit_page = client.get("/admin/audit-logs", params={"action": "HEALTH_UNIT_CREATED", "outcome": "SUCCESS"})
    assert audit_page.status_code == 200
    assert "HEALTH_UNIT_CREATED" in audit_page.text


def test_admin_suspend_user_revokes_active_session_immediately(client, db_session):
    """Suspensão administrativa revoga de imediato as sessões activas do utilizador alvo."""
    admin = create_admin_user(
        db_session,
        full_name="Admin Suspensão",
        phone="+244927000002",
        password="AdminForte#2026",
    )
    patient = AuthService.register_patient(
        db_session,
        PatientRegisterInput(
            full_name="Paciente Activo",
            phone="+244927000003",
            password="SenhaForte#2026",
            date_of_birth=date(1996, 5, 5),
            sex="M",
            province="Huíla",
            municipality="Lubango",
            consent_data_processing=True,
        ),
    )

    # Paciente inicia sessão e guarda o cookie
    client.post(
        "/auth/login",
        data={"identifier": patient.phone, "password": "SenhaForte#2026"},
        follow_redirects=False,
    )
    patient_cookie = client.cookies.get(settings.session_cookie_name)
    assert client.get("/api/v1/auth/me").status_code == 200

    # Admin inicia sessão e suspende o paciente
    client.cookies.clear()
    client.post(
        "/auth/login",
        data={"identifier": admin.phone, "password": "AdminForte#2026"},
        follow_redirects=False,
    )
    users_page = client.get("/admin/users")
    csrf = _extract_csrf_token(users_page.text)

    res_suspend = client.post(
        f"/admin/users/{patient.id}/status",
        data={"csrf_token": csrf, "is_active": "false"},
        follow_redirects=False,
    )
    assert res_suspend.status_code == 303

    # Cookie anterior do paciente deixa imediatamente de funcionar
    client.cookies.clear()
    client.cookies.set(settings.session_cookie_name, patient_cookie)
    assert client.get("/api/v1/auth/me").status_code == 401


def test_patient_consent_management_and_password_change_via_http(client, db_session):
    """Valida gestão de consentimentos imutáveis e alteração de palavra-passe via HTTP."""
    patient = AuthService.register_patient(
        db_session,
        PatientRegisterInput(
            full_name="Paciente Consentimentos",
            phone="+244927000004",
            password="SenhaForte#2026",
            date_of_birth=date(1997, 9, 9),
            sex="F",
            province="Huíla",
            municipality="Lubango",
            consent_data_processing=True,
        ),
    )
    client.post(
        "/auth/login",
        data={"identifier": patient.phone, "password": "SenhaForte#2026"},
        follow_redirects=False,
    )

    consents_page = client.get("/profile/consents")
    assert consents_page.status_code == 200
    csrf = _extract_csrf_token(consents_page.text)

    res_grant = client.post(
        "/profile/consents",
        data={"csrf_token": csrf, "consent_type": "OFFLINE_LOCAL_CACHE", "granted": "true"},
        follow_redirects=False,
    )
    assert res_grant.status_code == 303

    res_revoke = client.post(
        "/profile/consents",
        data={"csrf_token": csrf, "consent_type": "OFFLINE_LOCAL_CACHE", "granted": "false"},
        follow_redirects=False,
    )
    assert res_revoke.status_code == 303

    records = db_session.query(ConsentRecord).filter_by(user_id=patient.id).all()
    assert len(records) == 3

    # Alterar palavra-passe e confirmar login com a nova palavra-passe
    res_pw = client.post(
        "/profile/password",
        data={
            "csrf_token": csrf,
            "current_password": "SenhaForte#2026",
            "new_password": "NovaSenha#2027",
        },
        follow_redirects=False,
    )
    assert res_pw.status_code == 303

    client.cookies.clear()
    res_old = client.post(
        "/auth/login",
        data={"identifier": patient.phone, "password": "SenhaForte#2026"},
    )
    assert res_old.status_code == 401

    res_new = client.post(
        "/auth/login",
        data={"identifier": patient.phone, "password": "NovaSenha#2027"},
        follow_redirects=False,
    )
    assert res_new.status_code == 303
