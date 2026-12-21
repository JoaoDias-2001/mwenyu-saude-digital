from datetime import date
import pytest
from pydantic import ValidationError

from app.core.security import hash_token_sha256, verify_password
from app.models import AuditLog, ConsentRecord, HealthUnit, UserSession
from app.repositories.consent_repository import ConsentRepository
from app.repositories.session_repository import SessionRepository
from app.schemas.admin import (
    AuditLogFilterParams,
    HealthUnitCreateInput,
    HealthUnitUpdateInput,
    ProfessionalVerificationInput,
    UserStatusUpdateInput,
)
from app.schemas.auth import (
    ChangePasswordInput,
    LoginInput,
    PatientRegisterInput,
    ProfessionalRegisterInput,
)
from app.schemas.consent import ConsentUpdateInput
from app.schemas.user import ProfileUpdateInput
from app.services.admin_service import AdminService
from app.services.auth_service import AuthService
from app.services.consent_service import ConsentService
from app.services.exceptions import (
    AccountLockedError,
    AuthenticationError,
    ConflictDomainError,
    PermissionDomainError,
    ValidationDomainError,
)
from app.services.user_service import UserService
from scripts.create_admin import create_admin_user


def _patient_payload(**overrides) -> PatientRegisterInput:
    base = {
        "full_name": "Ana Demo Paciente",
        "phone": "+244923000001",
        "email": "ana.demo@mwenyu.local",
        "password": "SenhaForte#2026",
        "date_of_birth": date(1997, 8, 14),
        "sex": "F",
        "province": "Luanda",
        "municipality": "Belas",
        "consent_data_processing": True,
    }
    base.update(overrides)
    return PatientRegisterInput(**base)


def test_register_patient_creates_profile_consent_and_audit(db_session):
    """CT-AUT-01: Registo de paciente cria Argon2id, PatientProfile, ConsentRecord e AuditLog."""
    user = AuthService.register_patient(db_session, _patient_payload(), ip_address="127.0.0.1")

    assert user.id is not None
    assert user.role == "PATIENT"
    assert user.password_hash.startswith("$argon2id$")
    assert verify_password(user.password_hash, "SenhaForte#2026") is True
    assert user.patient_profile is not None
    assert user.patient_profile.patient_code.startswith("MW-PAT-")

    consents = ConsentService.list_history(db_session, user.id)
    assert len(consents) == 1
    assert consents[0].consent_type == "DATA_PROCESSING"
    assert consents[0].granted is True

    logs = db_session.query(AuditLog).filter_by(action="PATIENT_REGISTERED", actor_user_id=user.id).all()
    assert len(logs) == 1


def test_register_patient_requires_consent_and_unique_phone(db_session):
    """CT-AUT-02: Bloqueio sem consentimento informado e prevenção de telefone/email duplicados."""
    with pytest.raises(ValidationError):
        _patient_payload(consent_data_processing=False)

    AuthService.register_patient(db_session, _patient_payload())

    with pytest.raises(ConflictDomainError):
        AuthService.register_patient(
            db_session,
            _patient_payload(email="outro.demo@mwenyu.local"),
        )


def test_register_professional_starts_unverified_and_requires_active_unit(db_session):
    """CT-AUT-05 (camada serviço): Profissional inicia com is_verified=False em unidade activa."""
    inactive_unit = HealthUnit(
        code="HU-INACT-01",
        name="Posto Inactivo",
        unit_type="POSTO_SAUDE",
        province="Bengo",
        municipality="Dande",
        is_active=False,
    )
    active_unit = HealthUnit(
        code="HU-ACT-01",
        name="Centro Activo",
        unit_type="CENTRO_SAUDE",
        province="Bengo",
        municipality="Dande",
        is_active=True,
    )
    db_session.add_all([inactive_unit, active_unit])
    db_session.commit()

    with pytest.raises(ValidationDomainError):
        AuthService.register_professional(
            db_session,
            ProfessionalRegisterInput(
                full_name="Dr. Demo Inactivo",
                phone="+244923000010",
                password="SenhaForte#2026",
                license_number="ORMED-9001",
                specialty="Medicina Geral",
                health_unit_id=inactive_unit.id,
            ),
        )

    prof_user = AuthService.register_professional(
        db_session,
        ProfessionalRegisterInput(
            full_name="Dra. Demo Activa",
            phone="+244923000011",
            email="dra.demo@mwenyu.local",
            password="SenhaForte#2026",
            license_number="ORMED-9002",
            specialty="Enfermagem",
            health_unit_id=active_unit.id,
        ),
    )

    assert prof_user.role == "PROFESSIONAL"
    assert prof_user.professional_profile is not None
    assert prof_user.professional_profile.is_verified is False


def test_login_lockout_after_five_failures_and_session_rotation(db_session):
    """CT-AUT-03, CT-AUT-04 e CT-SEG-02: Bloqueio após 5 falhas e rotação de sessão no login."""
    AuthService.register_patient(db_session, _patient_payload(phone="+244923000020", email="lock@mwenyu.local"))

    # 4 falhas -> AuthenticationError
    for _ in range(4):
        with pytest.raises(AuthenticationError):
            AuthService.authenticate_user(
                db_session,
                LoginInput(identifier="+244923000020", password="Errada#2026"),
            )

    # 5.ª falha -> AccountLockedError + AuditLog LOGIN_LOCKED
    with pytest.raises(AccountLockedError):
        AuthService.authenticate_user(
            db_session,
            LoginInput(identifier="+244923000020", password="Errada#2026"),
        )

    # Mesmo com palavra-passe correcta, continua bloqueada durante janela de lockout
    with pytest.raises(AccountLockedError):
        AuthService.authenticate_user(
            db_session,
            LoginInput(identifier="lock@mwenyu.local", password="SenhaForte#2026"),
        )

    locked_logs = db_session.query(AuditLog).filter_by(action="LOGIN_LOCKED", outcome="DENIED").all()
    assert len(locked_logs) == 2

    # Novo utilizador para testar login por email e rotação de sessão
    AuthService.register_patient(db_session, _patient_payload(phone="+244923000021", email="rot@mwenyu.local"))
    _, first_token, first_session = AuthService.authenticate_user(
        db_session,
        LoginInput(identifier="rot@mwenyu.local", password="SenhaForte#2026"),
    )
    _, second_token, second_session = AuthService.authenticate_user(
        db_session,
        LoginInput(identifier="+244923000021", password="SenhaForte#2026"),
        previous_raw_token=first_token,
    )

    assert first_token != second_token
    assert first_session.id != second_session.id
    reloaded_first = SessionRepository.get_by_token_hash(db_session, hash_token_sha256(first_token))
    assert reloaded_first is not None
    assert reloaded_first.revoked_at is not None


def test_logout_and_change_password_revoke_sessions(db_session):
    """Confirma invalidação no logout e revogação de outras sessões ao mudar palavra-passe."""
    AuthService.register_patient(db_session, _patient_payload(phone="+244923000030", email=None))

    user, tok_1, sess_1 = AuthService.authenticate_user(
        db_session,
        LoginInput(identifier="+244923000030", password="SenhaForte#2026"),
    )
    _, tok_2, sess_2 = AuthService.authenticate_user(
        db_session,
        LoginInput(identifier="+244923000030", password="SenhaForte#2026"),
    )

    AuthService.change_password(
        db_session,
        user=user,
        current_session=sess_2,
        data=ChangePasswordInput(
            current_password="SenhaForte#2026",
            new_password="NovaSenha#2027",
        ),
    )

    # sess_1 revogada; sess_2 mantida activa
    s1 = SessionRepository.get_by_token_hash(db_session, hash_token_sha256(tok_1))
    s2 = SessionRepository.get_by_token_hash(db_session, hash_token_sha256(tok_2))
    assert s1.revoked_at is not None
    assert s2.revoked_at is None

    # Logout revoga sess_2
    AuthService.logout_session(db_session, sess_2)
    s2_after = SessionRepository.get_by_token_hash(db_session, hash_token_sha256(tok_2))
    assert s2_after.revoked_at is not None


def test_profile_update_and_anti_idor_service_guard(db_session):
    """Valida actualização do próprio perfil e bloqueio anti-IDOR na camada de serviço."""
    pat_a = AuthService.register_patient(
        db_session, _patient_payload(phone="+244923000040", email="a@mwenyu.local")
    )
    pat_b = AuthService.register_patient(
        db_session, _patient_payload(phone="+244923000041", email="b@mwenyu.local")
    )

    updated = UserService.update_own_profile(
        db_session,
        user=pat_a,
        data=ProfileUpdateInput(
            full_name="Ana Demo Actualizada",
            email="a.nova@mwenyu.local",
            province="Benguela",
            municipality="Lobito",
            emergency_contact_name="Contacto Emergência",
            emergency_contact_phone="+244923000099",
        ),
    )
    assert updated.full_name == "Ana Demo Actualizada"
    assert updated.patient_profile.province == "Benguela"

    # Próprio perfil -> permitido; perfil de outro paciente -> PermissionDomainError
    own = UserService.get_patient_profile_for_actor(
        db_session, actor=pat_a, target_patient_id=pat_a.patient_profile.id
    )
    assert own.id == pat_a.patient_profile.id

    with pytest.raises(PermissionDomainError):
        UserService.get_patient_profile_for_actor(
            db_session, actor=pat_a, target_patient_id=pat_b.patient_profile.id
        )


def test_consent_service_append_only_history(db_session):
    """RF-AUT-02: Concessão e revogação criam novos registos imutáveis sem alterar os anteriores."""
    assert not hasattr(ConsentRepository, "delete")
    assert not hasattr(ConsentRepository, "update")

    user = AuthService.register_patient(
        db_session, _patient_payload(phone="+244923000050", email=None)
    )
    ConsentService.record_decision(
        db_session,
        user=user,
        data=ConsentUpdateInput(consent_type="OFFLINE_LOCAL_CACHE", granted=True),
    )
    ConsentService.record_decision(
        db_session,
        user=user,
        data=ConsentUpdateInput(consent_type="OFFLINE_LOCAL_CACHE", granted=False),
    )

    history = ConsentService.list_history(db_session, user.id)
    assert len(history) == 3  # 1 DATA_PROCESSING + 2 OFFLINE_LOCAL_CACHE
    states = ConsentService.get_current_states(db_session, user.id)
    assert states["DATA_PROCESSING"] is True
    assert states["OFFLINE_LOCAL_CACHE"] is False


def test_admin_service_health_units_verification_and_suspension(db_session):
    """RF-ADM-01/02/03/06: Unidades sanitárias, verificação profissional, suspensão e auditoria."""
    admin = create_admin_user(
        db_session,
        full_name="Administrador Principal",
        phone="+244923000060",
        email="admin@mwenyu.local",
        password="AdminForte#2026",
    )

    unit = AdminService.create_health_unit(
        db_session,
        actor=admin,
        data=HealthUnitCreateInput(
            code="HU-HUA-01",
            name="Hospital Municipal Demo",
            unit_type="HOSPITAL_MUNICIPAL",
            province="Huambo",
            municipality="Huambo",
        ),
    )
    AdminService.update_health_unit(
        db_session,
        actor=admin,
        unit_id=unit.id,
        data=HealthUnitUpdateInput(
            name="Hospital Municipal Demo Actualizado",
            unit_type="HOSPITAL_MUNICIPAL",
            province="Huambo",
            municipality="Huambo",
            is_active=True,
        ),
    )
    assert AdminService.list_health_units(db_session)[0].name == "Hospital Municipal Demo Actualizado"

    # Registar profissional e verificar via AdminService
    prof_user = AuthService.register_professional(
        db_session,
        ProfessionalRegisterInput(
            full_name="Dr. Huambo Demo",
            phone="+244923000061",
            password="SenhaForte#2026",
            license_number="ORMED-HUA-01",
            specialty="Pediatria",
            health_unit_id=unit.id,
        ),
    )
    verified_profile = AdminService.set_professional_verification(
        db_session,
        actor=admin,
        profile_id=prof_user.professional_profile.id,
        data=ProfessionalVerificationInput(is_verified=True),
    )
    assert verified_profile.is_verified is True
    assert verified_profile.verified_by_user_id == admin.id

    # Suspender profissional revoga imediatamente as sessões activas
    _, prof_tok, _ = AuthService.authenticate_user(
        db_session,
        LoginInput(identifier="+244923000061", password="SenhaForte#2026"),
    )
    AdminService.set_user_active_status(
        db_session,
        actor=admin,
        target_user_id=prof_user.id,
        data=UserStatusUpdateInput(is_active=False),
    )
    revoked_sess = SessionRepository.get_by_token_hash(db_session, hash_token_sha256(prof_tok))
    assert revoked_sess is not None and revoked_sess.revoked_at is not None

    # Administrador não pode suspender a própria conta
    with pytest.raises(ValidationDomainError):
        AdminService.set_user_active_status(
            db_session,
            actor=admin,
            target_user_id=admin.id,
            data=UserStatusUpdateInput(is_active=False),
        )

    # Consulta filtrada de AuditLog
    audit_entries = AdminService.list_audit_logs(
        db_session,
        actor=admin,
        filters=AuditLogFilterParams(action="PROFESSIONAL_VERIFIED"),
    )
    assert len(audit_entries) == 1


def test_create_admin_script_helper_prevents_duplicates(db_session):
    """Confirma criação de administrador via helper CLI e bloqueio de duplicação."""
    admin = create_admin_user(
        db_session,
        full_name="Admin CLI Demo",
        phone="+244923000070",
        email="cli.admin@mwenyu.local",
        password="AdminForte#2026",
    )
    assert admin.role == "ADMIN"

    with pytest.raises(ConflictDomainError):
        create_admin_user(
            db_session,
            full_name="Admin Duplicado",
            phone="+244923000070",
            password="AdminForte#2026",
        )