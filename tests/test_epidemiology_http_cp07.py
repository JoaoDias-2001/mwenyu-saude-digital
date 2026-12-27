from datetime import date
import re

from app.core.security import hash_password
from app.models import (
    AuditLog,
    HealthUnit,
    PatientProfile,
    ProfessionalProfile,
    User,
)
from app.repositories.epidemiology.repository import EpidemiologyRepository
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


def _seed_http_actors(db_session):
    unit = HealthUnit(
        code="HU-EPIH-01",
        name="Centro Demo Luanda Epi",
        unit_type="CENTRO_SAUDE",
        province="Luanda",
        municipality="Belas",
    )
    db_session.add(unit)
    db_session.flush()

    admin_u = User(
        full_name="Admin Epi HTTP",
        phone="+244951000001",
        password_hash=hash_password("SenhaForte#2026"),
        role="ADMIN",
    )
    prof_u = User(
        full_name="Dr. Epi Verificado",
        phone="+244951000002",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    prof_unv_u = User(
        full_name="Dr. Epi Pendente",
        phone="+244951000003",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    pat_u = User(
        full_name="Paciente Sigiloso HTTP",
        phone="+244951000004",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    db_session.add_all([admin_u, prof_u, prof_unv_u, pat_u])
    db_session.flush()

    db_session.add_all(
        [
            PatientProfile(
                user_id=pat_u.id,
                patient_code="MW-PAT-EH01",
                date_of_birth=date(1995, 6, 15),
                sex="F",
                province="Luanda",
                municipality="Belas",
                default_health_unit_id=unit.id,
            ),
            ProfessionalProfile(
                user_id=prof_u.id,
                license_number="ORMED-EH-01",
                specialty="Saúde Pública",
                health_unit_id=unit.id,
                is_verified=True,
            ),
            ProfessionalProfile(
                user_id=prof_unv_u.id,
                license_number="ORMED-EH-02",
                specialty="Enfermagem",
                health_unit_id=unit.id,
                is_verified=False,
            ),
        ]
    )
    db_session.commit()
    seed_demo_epidemiology_conditions(db_session)
    seed_demo_vaccines(db_session)
    for u in (admin_u, prof_u, prof_unv_u, pat_u):
        db_session.refresh(u)
    return {"unit": unit, "admin": admin_u, "prof": prof_u, "prof_unv": prof_unv_u, "pat": pat_u}


def test_http_epidemiology_rbac_grants_api_suppression_and_csv_export(client, db_session):
    """CT-EPI-01..11 (HTTP + API + CSV): RBAC granular, supressão na API/CSV, no-store e auditoria."""
    actors = _seed_http_actors(db_session)
    cond_feb = EpidemiologyRepository.get_latest_condition_by_code(db_session, "EPI-DEMO-FEBRIL")
    assert cond_feb is not None

    assert client.get("/epidemiology", follow_redirects=False).status_code == 303
    assert client.get("/api/v1/epidemiology/dashboard").status_code == 401

    for phone in ("+244951000004", "+244951000003", "+244951000001"):
        _login(client, phone)
        assert client.get("/epidemiology").status_code == 403
        assert client.get("/api/v1/epidemiology/dashboard").status_code == 403
        assert client.get("/epidemiology/export").status_code == 403

    _login(client, "+244951000003")
    assert client.get("/professional/epidemiology/occurrences/new").status_code == 403

    csrf_prof = _login(client, "+244951000002")
    for idx in range(6):
        res_occ = client.post(
            "/professional/epidemiology/occurrences/new",
            data={
                "csrf_token": csrf_prof,
                "condition_id": str(cond_feb.id),
                "classification_origin": "SUSPECT",
                "event_date": "2026-12-15",
                "province": "Luanda",
                "municipality": "Belas",
                "age_group": "25_44",
                "sex": "F",
            },
            follow_redirects=False,
        )
        assert res_occ.status_code == 303

    for idx in range(2):
        res_occ2 = client.post(
            "/professional/epidemiology/occurrences/new",
            data={
                "csrf_token": csrf_prof,
                "condition_id": str(cond_feb.id),
                "classification_origin": "CONFIRMED",
                "event_date": "2026-12-16",
                "province": "Bengo",
                "municipality": "Dande",
                "age_group": "15_24",
                "sex": "M",
                "confirmation_basis": "Confirmação laboratorial sintética",
            },
            follow_redirects=False,
        )
        assert res_occ2.status_code == 303

    csrf_admin = _login(client, "+244951000001")
    res_grant1 = client.post(
        "/admin/epidemiology/grants",
        data={
            "csrf_token": csrf_admin,
            "user_id": str(actors["prof"].id),
            "can_view_dashboard": "1",
            "is_active": "1",
            "notes": "Analista de vigilância",
        },
        follow_redirects=False,
    )
    assert res_grant1.status_code == 303

    _login(client, "+244951000002")
    qs = "date_from=2026-12-01&date_to=2026-12-27"
    res_dash = client.get(f"/epidemiology?{qs}")
    assert res_dash.status_code == 200
    assert "no-store" in res_dash.headers.get("cache-control", "")
    assert "PV-03" in res_dash.text
    assert "/static/vendor/chartjs/chart.umd.min.js" in res_dash.text
    assert "Paciente Sigiloso HTTP" not in res_dash.text

    assert client.get(f"/epidemiology/export?{qs}").status_code == 403
    assert client.get(f"/api/v1/epidemiology/export.csv?{qs}").status_code == 403

    res_api = client.get(f"/api/v1/epidemiology/dashboard?{qs}")
    assert res_api.status_code == 200
    assert "no-store" in res_api.headers.get("cache-control", "")
    payload = res_api.json()
    geo_map = {item["key"]: item for item in payload["geographic_breakdown"]["items"]}
    assert geo_map["Bengo"]["suppressed"] is True
    assert geo_map["Bengo"]["count"] is None
    assert geo_map["Bengo"]["display"] == "< 5"
    assert geo_map["Luanda"]["suppressed"] is True
    assert geo_map["Luanda"]["count"] is None

    csrf_admin = _login(client, "+244951000001")
    assert (
        client.post(
            "/admin/epidemiology/grants",
            data={
                "csrf_token": csrf_admin,
                "user_id": str(actors["prof"].id),
                "can_view_dashboard": "1",
                "can_export_reports": "1",
                "can_manage_taxonomy": "1",
                "is_active": "1",
            },
            follow_redirects=False,
        ).status_code
        == 303
    )

    _login(client, "+244951000002")
    res_csv = client.get(f"/epidemiology/export?{qs}")
    assert res_csv.status_code == 200
    assert "text/csv" in res_csv.headers.get("content-type", "")
    assert "no-store" in res_csv.headers.get("cache-control", "")
    assert "< 5" in res_csv.text
    assert "Suprimido (complementar)" in res_csv.text
    assert "Paciente Sigiloso HTTP" not in res_csv.text

    assert client.get("/static/js/epidemiology_charts.js").status_code == 200

    actions = {log.action for log in db_session.query(AuditLog).all()}
    assert "EPIDEMIO_ACCESS_GRANTED" in actions
    assert "EPIDEMIO_DASHBOARD_VIEWED" in actions
    assert "EPIDEMIO_REPORT_EXPORTED" in actions
