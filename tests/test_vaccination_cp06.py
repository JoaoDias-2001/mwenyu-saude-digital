from datetime import date, timedelta
import re

from app.core.security import hash_password
from app.models import (
    AuditLog,
    HealthUnit,
    PatientProfile,
    ProfessionalProfile,
    QRAccessToken,
    User,
    VaccinationRecord,
)
from app.models.base import utc_now
from app.repositories.vaccination_repository import VaccinationRepository
from app.services.appointments.timezone_utils import to_luanda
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


def _seed_http_actors(db_session):
    unit_a = HealthUnit(
        code="HU-VH06-A",
        name="Centro Demo Luanda Norte",
        unit_type="CENTRO_SAUDE",
        province="Luanda",
        municipality="Cacuaco",
    )
    unit_b = HealthUnit(
        code="HU-VH06-B",
        name="Centro Demo Huambo Sul",
        unit_type="CENTRO_SAUDE",
        province="Huambo",
        municipality="Huambo",
    )
    db_session.add_all([unit_a, unit_b])
    db_session.flush()

    admin = User(
        full_name="Admin Vac HTTP",
        phone="+244942000001",
        password_hash=hash_password("SenhaForte#2026"),
        role="ADMIN",
    )
    pat_a = User(
        full_name="Paciente Vac Alfa",
        phone="+244942000002",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    pat_b = User(
        full_name="Paciente Vac Beta",
        phone="+244942000003",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    prof_a = User(
        full_name="Enf. Verificada Alfa",
        phone="+244942000004",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    prof_b = User(
        full_name="Enf. Verificada Beta",
        phone="+244942000005",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    prof_unv = User(
        full_name="Enf. Pendente HTTP",
        phone="+244942000006",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    db_session.add_all([admin, pat_a, pat_b, prof_a, prof_b, prof_unv])
    db_session.flush()

    db_session.add_all(
        [
            PatientProfile(
                user_id=pat_a.id,
                patient_code="MW-PAT-VH06A",
                date_of_birth=date(1997, 3, 20),
                sex="F",
                province="Luanda",
                municipality="Cacuaco",
                default_health_unit_id=unit_a.id,
            ),
            PatientProfile(
                user_id=pat_b.id,
                patient_code="MW-PAT-VH06B",
                date_of_birth=date(1993, 11, 5),
                sex="M",
                province="Huambo",
                municipality="Huambo",
                default_health_unit_id=unit_b.id,
            ),
            ProfessionalProfile(
                user_id=prof_a.id,
                license_number="ORENF-H06-A",
                specialty="Saúde Pública",
                health_unit_id=unit_a.id,
                is_verified=True,
            ),
            ProfessionalProfile(
                user_id=prof_b.id,
                license_number="ORENF-H06-B",
                specialty="Saúde Pública",
                health_unit_id=unit_b.id,
                is_verified=True,
            ),
            ProfessionalProfile(
                user_id=prof_unv.id,
                license_number="ORENF-H06-U",
                specialty="Enfermagem",
                health_unit_id=unit_a.id,
                is_verified=False,
            ),
        ]
    )
    db_session.commit()
    seed_demo_vaccines(db_session)
    for user in (admin, pat_a, pat_b, prof_a, prof_b, prof_unv):
        db_session.refresh(user)
    return {
        "unit_a": unit_a,
        "unit_b": unit_b,
        "admin": admin,
        "pat_a": pat_a,
        "pat_b": pat_b,
        "prof_a": prof_a,
        "prof_b": prof_b,
        "prof_unv": prof_unv,
    }


def test_http_catalog_admin_versioning_and_dose_registration(client, db_session):
    """CT-VAC-01..07: Catálogo, versionamento admin sem mutação histórica, registo e correcção HTTP."""
    actors = _seed_http_actors(db_session)
    today = to_luanda(utc_now()).date()
    admin_date = (today - timedelta(days=2)).isoformat()

    # 1. Paciente consulta catálogo (CT-VAC-01) mas não acede a /admin/vaccines
    _login(client, "+244942000002")
    res_cat = client.get("/vaccination/catalog")
    assert res_cat.status_code == 200
    assert "VAC-DEMO-A" in res_cat.text
    assert "Demonstração Académica" in res_cat.text
    assert client.get("/admin/vaccines").status_code == 403

    # 2. Admin cria nova entrada e nova versão (sempre DEMO_ACADEMICO)
    csrf_admin = _login(client, "+244942000001")
    res_new_vac = client.post(
        "/admin/vaccines",
        data={
            "csrf_token": csrf_admin,
            "code": "VAC-DEMO-Z",
            "name": "Vacina Demonstrativa Zeta v1",
            "expected_doses_count": "2",
            "interval_days_between_doses": "21",
        },
        follow_redirects=False,
    )
    assert res_new_vac.status_code == 303
    vac_v1 = VaccinationRepository.get_latest_vaccine_by_code(db_session, "VAC-DEMO-Z")
    assert vac_v1 is not None and vac_v1.validation_status == "DEMO_ACADEMICO"

    # 3. Profissional verificado A regista dose oficial para Paciente A (CT-VAC-02)
    csrf_prof_a = _login(client, "+244942000004")
    res_rec = client.post(
        f"/professional/vaccinations/patients/{actors['pat_a'].patient_profile.id}/records",
        data={
            "csrf_token": csrf_prof_a,
            "vaccine_id": str(vac_v1.id),
            "dose_number": "1",
            "administered_date": admin_date,
            "batch_number": "LOTE-Z01",
            "notes": "Nota clínica privada",
        },
        follow_redirects=False,
    )
    assert res_rec.status_code == 303

    # 4. Admin publica v2 da vacina -> não altera o registo histórico do paciente
    csrf_admin = _login(client, "+244942000001")
    res_v2 = client.post(
        f"/admin/vaccines/{vac_v1.id}/version",
        data={
            "csrf_token": csrf_admin,
            "name": "Vacina Demonstrativa Zeta v2",
            "expected_doses_count": "3",
            "interval_days_between_doses": "30",
        },
        follow_redirects=False,
    )
    assert res_v2.status_code == 303

    # 5. Paciente A vê a própria carteira com o snapshot v1 intacto (CT-VAC-04)
    csrf_pat_a = _login(client, "+244942000002")
    res_wallet = client.get("/vaccination/wallet")
    assert res_wallet.status_code == 200
    assert "no-store" in res_wallet.headers.get("cache-control", "")
    assert "Vacina Demonstrativa Zeta v1" in res_wallet.text
    assert "Confirmada por Profissional" in res_wallet.text

    # Paciente declara uma dose própria -> fica estritamente como Não Verificada
    vac_c = VaccinationRepository.get_latest_vaccine_by_code(db_session, "VAC-DEMO-C")
    res_decl = client.post(
        "/vaccination/declare",
        data={
            "csrf_token": csrf_pat_a,
            "vaccine_id": str(vac_c.id),
            "dose_number": "1",
            "administered_date": admin_date,
            "verification_status": "CONFIRMED",  # manipulação ignorada
        },
        follow_redirects=False,
    )
    assert res_decl.status_code == 303
    res_wallet2 = client.get("/vaccination/wallet")
    assert "Declarada pelo Paciente (Não Verificada)" in res_wallet2.text

    # 6. Correcção auditada pelo profissional A
    rec_obj = (
        db_session.query(VaccinationRecord)
        .filter_by(patient_id=actors["pat_a"].patient_profile.id, record_source="PROFESSIONAL_CONFIRMED")
        .first()
    )
    assert rec_obj is not None
    csrf_prof_a = _login(client, "+244942000004")
    res_corr = client.post(
        f"/professional/vaccinations/records/{rec_obj.id}/correct",
        data={
            "csrf_token": csrf_prof_a,
            "dose_number": "1",
            "administered_date": admin_date,
            "batch_number": "LOTE-Z01-REV",
            "reason": "Correcção de erro tipográfico no lote.",
        },
        follow_redirects=False,
    )
    assert res_corr.status_code == 303
    db_session.expire_all()
    assert db_session.get(VaccinationRecord, rec_obj.id).verification_status == "CORRECTED"


def test_http_qr_generation_verification_revocation_headers_and_rbac(client, db_session):
    """CT-QR-01..07: QR seguro, headers no-store/no-referrer, apenas Prof verificado, revogação e QR_VERIFY."""
    actors = _seed_http_actors(db_session)
    today = to_luanda(utc_now()).date()
    admin_date = (today - timedelta(days=1)).isoformat()

    vac_a = VaccinationRepository.get_latest_vaccine_by_code(db_session, "VAC-DEMO-A")

    # Profissional A regista dose confirmada para Paciente A
    csrf_prof_a = _login(client, "+244942000004")
    assert (
        client.post(
            f"/professional/vaccinations/patients/{actors['pat_a'].patient_profile.id}/records",
            data={
                "csrf_token": csrf_prof_a,
                "vaccine_id": str(vac_a.id),
                "dose_number": "1",
                "administered_date": admin_date,
                "notes": "Nota confidencial que não deve sair no QR",
            },
            follow_redirects=False,
        ).status_code
        == 303
    )

    # Paciente A gera QR Code (com CSRF)
    csrf_pat_a = _login(client, "+244942000002")
    res_gen = client.post(
        "/vaccination/qr/generate",
        data={"csrf_token": csrf_pat_a},
    )
    assert res_gen.status_code == 200
    assert "no-store" in res_gen.headers.get("cache-control", "")
    assert res_gen.headers.get("referrer-policy") == "no-referrer"
    assert "data:image/svg+xml;base64," in res_gen.text

    token_match = re.search(r'id="qr_token_fallback"[^>]*value="([^"]+)"', res_gen.text)
    assert token_match is not None
    raw_token = token_match.group(1)
    assert len(raw_token) >= 43

    token_row = db_session.query(QRAccessToken).first()
    assert token_row is not None
    assert token_row.token_hash != raw_token
    assert len(token_row.token_hash) == 64

    # 1. Visitante anónimo redireccionado para /auth/login SEM expor token no Location (CT-QR-04 & CT-QR-06)
    client.cookies.clear()
    res_anon = client.get(f"/professional/qr/verify?token={raw_token}", follow_redirects=False)
    assert res_anon.status_code == 303
    assert res_anon.headers["location"] == "/auth/login"
    assert raw_token not in res_anon.headers["location"]

    # 2. Paciente, Profissional não verificado e Admin recebem 403 em /professional/qr/verify (CT-QR-04)
    for phone in ("+244942000002", "+244942000006", "+244942000001"):
        _login(client, phone)
        assert client.get(f"/professional/qr/verify?token={raw_token}").status_code == 403

    # 3. Profissional verificado B valida via GET e POST -> 200, menor privilégio e QR_VERIFY (CT-QR-02 & CT-QR-05)
    csrf_prof_b = _login(client, "+244942000005")
    res_verify = client.post(
        "/professional/qr/verify",
        data={"csrf_token": csrf_prof_b, "token_input": raw_token},
    )
    assert res_verify.status_code == 200
    assert "no-store" in res_verify.headers.get("cache-control", "")
    assert res_verify.headers.get("referrer-policy") == "no-referrer"
    assert "MW-PAT-VH06A" in res_verify.text
    assert "Paciente Vac Alfa" in res_verify.text
    assert "Nota confidencial" not in res_verify.text
    assert "+244942000002" not in res_verify.text

    # 4. Paciente B não pode revogar o token de Paciente A (IDOR)
    csrf_pat_b = _login(client, "+244942000003")
    assert (
        client.post(
            f"/vaccination/qr/{token_row.id}/revoke",
            data={"csrf_token": csrf_pat_b},
        ).status_code
        == 403
    )

    # 5. Paciente A revoga o token -> verificação passa a falhar com mensagem genérica sem ecoar token (CT-QR-03 & CT-QR-06)
    csrf_pat_a = _login(client, "+244942000002")
    assert (
        client.post(
            f"/vaccination/qr/{token_row.id}/revoke",
            data={"csrf_token": csrf_pat_a},
            follow_redirects=False,
        ).status_code
        == 303
    )

    csrf_prof_b = _login(client, "+244942000005")
    res_revoked = client.post(
        "/professional/qr/verify",
        data={"csrf_token": csrf_prof_b, "token_input": raw_token},
    )
    assert res_revoked.status_code == 400
    assert "Código QR inválido, expirado ou revogado." in res_revoked.text
    assert raw_token not in res_revoked.text

    # 6. QR_VERIFY registado em AuditLog e token original ausente de todos os registos
    qr_logs = db_session.query(AuditLog).filter_by(action="QR_VERIFY").all()
    assert any(entry.outcome == "SUCCESS" for entry in qr_logs)
    assert any(entry.outcome == "DENIED" for entry in qr_logs)
    all_logs = db_session.query(AuditLog).all()
    assert all(raw_token not in (entry.metadata_json or "") for entry in all_logs)

    # 7. Isolamento profissional: Profissional B (outra unidade) não acede à carteira directa de Paciente A nem regista dose
    assert client.get(f"/professional/vaccinations/patients/{actors['pat_a'].patient_profile.id}").status_code == 403
    assert (
        client.post(
            f"/professional/vaccinations/patients/{actors['pat_a'].patient_profile.id}/records",
            data={
                "csrf_token": csrf_prof_b,
                "vaccine_id": str(vac_a.id),
                "dose_number": "2",
                "administered_date": admin_date,
            },
        ).status_code
        == 403
    )

    # 8. Profissional não verificado bloqueado de todas as rotas vacinais clínicas
    _login(client, "+244942000006")
    assert client.get("/professional/vaccinations").status_code == 403
    assert client.get("/professional/qr").status_code == 403

    # 9. Admin não acede ao histórico vacinal individual de pacientes
    _login(client, "+244942000001")
    assert client.get("/vaccination/wallet").status_code == 403
    assert client.get(f"/professional/vaccinations/patients/{actors['pat_a'].patient_profile.id}").status_code == 403
