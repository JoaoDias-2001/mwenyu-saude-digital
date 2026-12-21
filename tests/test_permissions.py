from datetime import date
from app.models import AuditLog, HealthUnit
from app.schemas.auth import PatientRegisterInput, ProfessionalRegisterInput
from app.services.admin_service import AdminService
from app.services.auth_service import AuthService
from app.schemas.admin import ProfessionalVerificationInput
from scripts.create_admin import create_admin_user


def _seed_actors(db_session):
    admin = create_admin_user(
        db_session,
        full_name="Admin Permissões",
        phone="+244925000001",
        password="AdminForte#2026",
    )
    unit = HealthUnit(
        code="HU-PERM-01",
        name="Posto Permissões",
        unit_type="POSTO_SAUDE",
        province="Bengo",
        municipality="Dande",
    )
    db_session.add(unit)
    db_session.commit()

    pat_a = AuthService.register_patient(
        db_session,
        PatientRegisterInput(
            full_name="Paciente A",
            phone="+244925000002",
            password="SenhaForte#2026",
            date_of_birth=date(1995, 3, 10),
            sex="F",
            province="Bengo",
            municipality="Dande",
            consent_data_processing=True,
        ),
    )
    pat_b = AuthService.register_patient(
        db_session,
        PatientRegisterInput(
            full_name="Paciente B",
            phone="+244925000003",
            password="SenhaForte#2026",
            date_of_birth=date(1994, 7, 20),
            sex="M",
            province="Bengo",
            municipality="Dande",
            consent_data_processing=True,
        ),
    )
    prof = AuthService.register_professional(
        db_session,
        ProfessionalRegisterInput(
            full_name="Profissional Verificado",
            phone="+244925000004",
            password="SenhaForte#2026",
            license_number="ORMED-PERM-01",
            specialty="Enfermagem",
            health_unit_id=unit.id,
        ),
    )
    AdminService.set_professional_verification(
        db_session,
        actor=admin,
        profile_id=prof.professional_profile.id,
        data=ProfessionalVerificationInput(is_verified=True),
    )
    return admin, pat_a, pat_b, prof


def _login(client, phone: str, password: str):
    res = client.post(
        "/auth/login",
        data={"identifier": phone, "password": password},
        follow_redirects=False,
    )
    assert res.status_code == 303


def test_ct_perm_01_patient_cannot_access_another_patient_profile_idor(client, db_session):
    """CT-PERM-01: Paciente A acede ao próprio perfil mas recebe 403 + AuditLog ao tentar Paciente B."""
    _, pat_a, pat_b, _ = _seed_actors(db_session)
    _login(client, pat_a.phone, "SenhaForte#2026")

    res_own = client.get(f"/api/v1/patients/{pat_a.patient_profile.id}/profile")
    assert res_own.status_code == 200
    assert res_own.json()["patient_code"] == pat_a.patient_profile.patient_code

    res_other = client.get(f"/api/v1/patients/{pat_b.patient_profile.id}/profile")
    assert res_other.status_code == 403

    denied = db_session.query(AuditLog).filter_by(
        action="IDOR_ACCESS_DENIED",
        actor_user_id=pat_a.id,
        outcome="DENIED",
    ).all()
    assert len(denied) == 1


def test_ct_perm_02_patient_cannot_access_admin_or_professional_routes(client, db_session):
    """CT-PERM-02: Paciente recebe 403 em rotas /admin/* e /professional/*."""
    _, pat_a, _, _ = _seed_actors(db_session)
    _login(client, pat_a.phone, "SenhaForte#2026")

    assert client.get("/admin/dashboard").status_code == 403
    assert client.get("/admin/users").status_code == 403
    assert client.get("/admin/audit-logs").status_code == 403
    assert client.get("/professional/dashboard").status_code == 403


def test_ct_perm_03_admin_blocked_from_individual_patient_clinical_profile(client, db_session):
    """CT-PERM-03: Administrador não pode aceder a dados clínicos individuais de paciente."""
    admin, pat_a, _, _ = _seed_actors(db_session)
    _login(client, admin.phone, "AdminForte#2026")

    assert client.get("/admin/dashboard").status_code == 200
    assert client.get(f"/api/v1/patients/{pat_a.patient_profile.id}/profile").status_code == 403
    assert client.get("/patient/dashboard").status_code == 403


def test_ct_perm_04_professional_without_care_relationship_blocked_from_patient(client, db_session):
    """CT-PERM-04: Profissional sem relação assistencial autorizada recebe 403 no perfil de paciente."""
    _, pat_a, _, prof = _seed_actors(db_session)
    _login(client, prof.phone, "SenhaForte#2026")

    assert client.get("/professional/dashboard").status_code == 200
    assert client.get(f"/api/v1/patients/{pat_a.patient_profile.id}/profile").status_code == 403
    assert client.get("/admin/dashboard").status_code == 403


def test_ct_perm_05_anonymous_redirected_on_web_and_401_on_api(client):
    """CT-PERM-05: Utilizador anónimo é redireccionado em rotas web e recebe 401 em /api/v1/*."""
    for web_path in ("/profile", "/patient/dashboard", "/professional/dashboard", "/admin/dashboard"):
        res = client.get(web_path, follow_redirects=False)
        assert res.status_code == 303
        assert res.headers["location"] == "/auth/login"

    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/patients/1/profile").status_code == 401
