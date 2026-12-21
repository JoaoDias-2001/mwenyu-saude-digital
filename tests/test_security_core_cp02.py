from datetime import date, timedelta
import json
from fastapi import APIRouter, Depends, Request, Response
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.database import get_db
from app.core.permissions import (
    enforce_patient_access,
    get_client_ip,
    require_authenticated_api,
    require_authenticated_web,
    require_csrf_web,
    require_roles,
)
from app.core.security import (
    clear_session_cookie,
    generate_csrf_token,
    generate_opaque_token,
    hash_password,
    hash_token_sha256,
    password_needs_rehash,
    set_session_cookie,
    verify_password,
)
from app.main import create_app
from app.models import AuditLog, HealthUnit, PatientProfile, ProfessionalProfile, User, UserSession
from app.models.base import utc_now
from app.repositories.session_repository import SessionRepository
from app.services.audit_service import AuditService


def _create_session_for_user(db_session, user: User, *, last_activity_offset_sec: int = 0) -> tuple[str, UserSession]:
    raw_token = generate_opaque_token()
    now = utc_now()
    user_session = UserSession(
        user_id=user.id,
        session_token_hash=hash_token_sha256(raw_token),
        csrf_token=generate_csrf_token(),
        last_activity_at=now - timedelta(seconds=last_activity_offset_sec),
        expires_at=now + timedelta(hours=2),
    )
    SessionRepository.create(db_session, user_session)
    db_session.commit()
    return raw_token, user_session


def _build_test_client_with_probes(db_session):
    """Monta rotas de sonda isoladas apenas em teste para validar dependências de CP02-B."""
    app = create_app()
    probe = APIRouter()

    @probe.get("/patient/probe-web")
    def probe_web(session: UserSession = Depends(require_authenticated_web)):
        return {"user_id": session.user_id}

    @probe.get("/api/v1/probe-api")
    def probe_api(session: UserSession = Depends(require_authenticated_api)):
        return {"user_id": session.user_id}

    @probe.post("/profile/probe-csrf")
    def probe_csrf(session: UserSession = Depends(require_csrf_web)):
        return {"ok": True, "user_id": session.user_id}

    @probe.get("/admin/probe-admin")
    def probe_admin(session: UserSession = Depends(require_roles("ADMIN", api=True))):
        return {"admin_id": session.user_id}

    @probe.get("/professional/probe-pro")
    def probe_pro(session: UserSession = Depends(require_roles("PROFESSIONAL", api=True))):
        return {"pro_id": session.user_id}

    @probe.get("/api/v1/probe-patient/{patient_id}")
    def probe_patient(
        patient_id: int,
        request: Request,
        db=Depends(get_db),
        session: UserSession = Depends(require_authenticated_api),
    ):
        enforce_patient_access(
            db,
            actor=session.user,
            target_patient_id=patient_id,
            ip_address=get_client_ip(request),
            authorized_professional=False,
        )
        return {"patient_id": patient_id}

    @probe.post("/auth/probe-cookie")
    def probe_cookie(response: Response):
        set_session_cookie(response, "raw-demo-token")
        return {"cookie_set": True}

    @probe.post("/auth/probe-clear")
    def probe_clear(response: Response):
        clear_session_cookie(response)
        return {"cookie_cleared": True}

    app.include_router(probe)

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)


def test_argon2id_hashing_and_verification():
    """CT-SEG-01: Confirma Argon2id, verificação válida/inválida e ausência de texto simples."""
    plain = "SenhaForte#2026"
    hashed = hash_password(plain)

    assert hashed.startswith("$argon2id$")
    assert plain not in hashed
    assert verify_password(hashed, plain) is True
    assert verify_password(hashed, "SenhaErrada#2026") is False
    assert verify_password("hash-corrompido", plain) is False
    assert password_needs_rehash(hashed) is False


def test_audit_service_sanitizes_sensitive_metadata_and_is_append_only(db_session):
    """CT-SEG-06: AuditService redige campos sensíveis e AuditRepository não expõe delete/update."""
    from app.repositories.audit_repository import AuditRepository

    assert not hasattr(AuditRepository, "delete")
    assert not hasattr(AuditRepository, "update")

    AuditService.record_event(
        db_session,
        action="LOGIN_FAILED",
        entity_type="User",
        outcome="DENIED",
        metadata={
            "phone": "+244900000099",
            "password": "segredo-nao-pode-aparecer",
            "csrf_token": "token-sensivel",
            "clinical_notes": "dados-clinicos-proibidos",
            "reason": "bad_credentials",
        },
        ip_address="127.0.0.1",
        commit=True,
    )

    logs = AuditService.list_logs(db_session, action="LOGIN_FAILED")
    assert len(logs) == 1
    meta = json.loads(logs[0].metadata_json)
    assert meta["password"] == "[REDACTED]"
    assert meta["csrf_token"] == "[REDACTED]"
    assert meta["clinical_notes"] == "[REDACTED]"
    assert meta["reason"] == "bad_credentials"


def test_session_cookie_flags_inactivity_timeout_and_revocation(db_session):
    """CT-AUT-03 & CT-SEG-02: Valida flags de cookie, expiração por inactividade e revogação."""
    user = User(
        full_name="Paciente Sessão",
        phone="+244900100001",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    db_session.add(user)
    db_session.commit()

    with _build_test_client_with_probes(db_session) as client:
        # 1. Flags HttpOnly e SameSite=Lax no cookie
        res_cookie = client.post("/auth/probe-cookie")
        set_cookie_hdr = res_cookie.headers.get("set-cookie", "").lower()
        assert "httponly" in set_cookie_hdr
        assert "samesite=lax" in set_cookie_hdr
        assert "no-store" in res_cookie.headers.get("cache-control", "")

        # 2. Sessão activa válida
        raw_token, sess = _create_session_for_user(db_session, user)
        client.cookies.set(settings.session_cookie_name, raw_token)
        assert client.get("/api/v1/probe-api").status_code == 200

        # 3. Revogação imediata no servidor invalida o cookie reutilizado
        SessionRepository.revoke(db_session, sess, utc_now())
        db_session.commit()
        assert client.get("/api/v1/probe-api").status_code == 401

        # 4. Expiração por inactividade
        stale_token, _ = _create_session_for_user(
            db_session,
            user,
            last_activity_offset_sec=settings.session_max_age_seconds + 60,
        )
        client.cookies.set(settings.session_cookie_name, stale_token)
        assert client.get("/api/v1/probe-api").status_code == 401


def test_csrf_accepts_form_or_header_and_blocks_missing_token(db_session):
    """CT-SEG-03: Valida CSRF em formulário HTML, cabeçalho HTMX e bloqueio 403 auditado."""
    user = User(
        full_name="Paciente CSRF",
        phone="+244900100002",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    db_session.add(user)
    db_session.commit()
    raw_token, sess = _create_session_for_user(db_session, user)

    with _build_test_client_with_probes(db_session) as client:
        client.cookies.set(settings.session_cookie_name, raw_token)

        # Sem token -> 403 + AuditLog
        res_missing = client.post("/profile/probe-csrf")
        assert res_missing.status_code == 403
        assert "no-store" in res_missing.headers.get("cache-control", "")

        # Token inválido -> 403
        res_bad = client.post(
            "/profile/probe-csrf",
            headers={settings.csrf_header_name: "token-errado"},
        )
        assert res_bad.status_code == 403

        # Via formulário HTML -> 200
        res_form = client.post(
            "/profile/probe-csrf",
            data={"csrf_token": sess.csrf_token},
        )
        assert res_form.status_code == 200

        # Via cabeçalho HTMX -> 200
        res_hdr = client.post(
            "/profile/probe-csrf",
            headers={settings.csrf_header_name: sess.csrf_token},
        )
        assert res_hdr.status_code == 200

    csrf_logs = db_session.query(AuditLog).filter_by(action="CSRF_REJECTED", outcome="DENIED").all()
    assert len(csrf_logs) == 2


def test_rbac_unverified_professional_and_anonymous_handling(db_session):
    """CT-AUT-05, CT-PERM-02, CT-PERM-04, CT-PERM-05: RBAC, verificação profissional e anónimos."""
    unit = HealthUnit(
        code="HU-SEC-01",
        name="Centro Demo",
        unit_type="CENTRO_SAUDE",
        province="Luanda",
        municipality="Luanda",
    )
    db_session.add(unit)
    db_session.flush()

    patient = User(
        full_name="Paciente RBAC",
        phone="+244900100003",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    prof = User(
        full_name="Profissional RBAC",
        phone="+244900100004",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    admin = User(
        full_name="Admin RBAC",
        phone="+244900100005",
        password_hash=hash_password("SenhaForte#2026"),
        role="ADMIN",
    )
    db_session.add_all([patient, prof, admin])
    db_session.flush()

    prof_profile = ProfessionalProfile(
        user_id=prof.id,
        license_number="LIC-RBAC-001",
        specialty="Medicina Geral",
        health_unit_id=unit.id,
        is_verified=False,
    )
    db_session.add(prof_profile)
    db_session.commit()

    with _build_test_client_with_probes(db_session) as client:
        # Anónimo em web -> redirect 303 para /auth/login; em API -> 401
        res_anon_web = client.get("/patient/probe-web", follow_redirects=False)
        assert res_anon_web.status_code == 303
        assert res_anon_web.headers["location"] == "/auth/login"
        assert client.get("/api/v1/probe-api").status_code == 401

        # Paciente bloqueado em /admin/* -> 403
        pat_token, _ = _create_session_for_user(db_session, patient)
        client.cookies.set(settings.session_cookie_name, pat_token)
        assert client.get("/admin/probe-admin").status_code == 403

        # Profissional NÃO verificado bloqueado em /professional/* -> 403
        prof_token, _ = _create_session_for_user(db_session, prof)
        client.cookies.set(settings.session_cookie_name, prof_token)
        assert client.get("/professional/probe-pro").status_code == 403

        # Após verificação administrativa -> 200
        prof_profile.is_verified = True
        db_session.commit()
        assert client.get("/professional/probe-pro").status_code == 200

        # Admin acede a /admin/* -> 200
        admin_token, _ = _create_session_for_user(db_session, admin)
        client.cookies.set(settings.session_cookie_name, admin_token)
        assert client.get("/admin/probe-admin").status_code == 200


def test_anti_idor_blocks_cross_patient_and_admin_access(db_session):
    """CT-PERM-01 & CT-PERM-03: Isolamento entre pacientes e bloqueio de Admin a dados individuais."""
    pat_a = User(
        full_name="Paciente A",
        phone="+244900100010",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    pat_b = User(
        full_name="Paciente B",
        phone="+244900100011",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    admin = User(
        full_name="Admin Isolamento",
        phone="+244900100012",
        password_hash=hash_password("SenhaForte#2026"),
        role="ADMIN",
    )
    db_session.add_all([pat_a, pat_b, admin])
    db_session.flush()

    prof_a = PatientProfile(
        user_id=pat_a.id,
        patient_code="MW-PAT-100010",
        date_of_birth=date(1995, 1, 1),
        sex="F",
        province="Luanda",
        municipality="Belas",
    )
    prof_b = PatientProfile(
        user_id=pat_b.id,
        patient_code="MW-PAT-100011",
        date_of_birth=date(1996, 2, 2),
        sex="M",
        province="Luanda",
        municipality="Belas",
    )
    db_session.add_all([prof_a, prof_b])
    db_session.commit()

    with _build_test_client_with_probes(db_session) as client:
        # Paciente A acede aos seus próprios dados -> 200; aos de Paciente B -> 403
        token_a, _ = _create_session_for_user(db_session, pat_a)
        client.cookies.set(settings.session_cookie_name, token_a)
        assert client.get(f"/api/v1/probe-patient/{prof_a.id}").status_code == 200
        assert client.get(f"/api/v1/probe-patient/{prof_b.id}").status_code == 403

        # Admin bloqueado em dados individuais de paciente -> 403
        token_admin, _ = _create_session_for_user(db_session, admin)
        client.cookies.set(settings.session_cookie_name, token_admin)
        assert client.get(f"/api/v1/probe-patient/{prof_a.id}").status_code == 403

    idor_logs = db_session.query(AuditLog).filter_by(action="IDOR_ACCESS_DENIED", outcome="DENIED").all()
    assert len(idor_logs) == 2