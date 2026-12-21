from datetime import date, datetime, timedelta, timezone
import hashlib
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import (
    AuditLog,
    ConsentRecord,
    HealthUnit,
    PatientProfile,
    ProfessionalProfile,
    User,
    UserSession,
)


def _sample_sha256(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def test_create_full_cp02_domain_graph(db_session):
    """Valida criação e relações entre as 7 entidades do CP02 com dados sintéticos."""
    unit = HealthUnit(
        code="HU-LDA-001",
        name="Centro de Saúde Demo Luanda",
        unit_type="CENTRO_SAUDE",
        province="Luanda",
        municipality="Kilamba Kiaxi",
    )
    db_session.add(unit)
    db_session.flush()

    admin = User(
        full_name="Admin Demo",
        phone="+244900000001",
        email="admin.demo@mwenyu.local",
        password_hash="$argon2id$demo-hash-placeholder",
        role="ADMIN",
    )
    patient_user = User(
        full_name="Paciente Demo",
        phone="+244900000002",
        password_hash="$argon2id$demo-hash-placeholder",
        role="PATIENT",
    )
    prof_user = User(
        full_name="Profissional Demo",
        phone="+244900000003",
        email="prof.demo@mwenyu.local",
        password_hash="$argon2id$demo-hash-placeholder",
        role="PROFESSIONAL",
    )
    db_session.add_all([admin, patient_user, prof_user])
    db_session.flush()

    patient_profile = PatientProfile(
        user_id=patient_user.id,
        patient_code="MW-PAT-000001",
        date_of_birth=date(1998, 5, 10),
        sex="F",
        province="Luanda",
        municipality="Kilamba Kiaxi",
        default_health_unit_id=unit.id,
    )
    prof_profile = ProfessionalProfile(
        user_id=prof_user.id,
        license_number="ORMED-DEMO-001",
        specialty="Medicina Geral",
        health_unit_id=unit.id,
        is_verified=False,
    )
    consent = ConsentRecord(
        user_id=patient_user.id,
        consent_type="DATA_PROCESSING",
        policy_version="1.0",
        granted=True,
        source_ip="127.0.0.1",
    )
    session = UserSession(
        user_id=patient_user.id,
        session_token_hash=_sample_sha256("token-1"),
        csrf_token="csrf-demo-token-1234567890",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
    )
    audit = AuditLog(
        actor_user_id=admin.id,
        actor_role="ADMIN",
        action="UNIT_CREATED",
        entity_type="HealthUnit",
        entity_id=str(unit.id),
        outcome="SUCCESS",
    )
    db_session.add_all([patient_profile, prof_profile, consent, session, audit])
    db_session.commit()

    db_session.refresh(patient_user)
    db_session.refresh(prof_user)
    assert patient_user.patient_profile is not None
    assert patient_user.patient_profile.default_health_unit.code == "HU-LDA-001"
    assert prof_user.professional_profile is not None
    assert prof_user.professional_profile.is_verified is False
    assert len(patient_user.consents) == 1
    assert len(patient_user.sessions) == 1
    assert db_session.execute(text("PRAGMA integrity_check;")).scalar() == "ok"


def test_check_constraints_reject_invalid_values(db_session):
    """Valida restrições CHECK em User, HealthUnit, ConsentRecord, AuditLog e UserSession."""
    bad_user = User(
        full_name="Role Inválido",
        phone="+244900000010",
        password_hash="hash",
        role="SUPERADMIN",
    )
    db_session.add(bad_user)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    bad_unit = HealthUnit(
        code="HU-BAD-01",
        name="Unidade Inválida",
        unit_type="CLINICA_INEXISTENTE",
        province="Luanda",
        municipality="Belas",
    )
    db_session.add(bad_unit)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    valid_user = User(
        full_name="Utilizador Base",
        phone="+244900000011",
        password_hash="hash",
        role="PATIENT",
    )
    db_session.add(valid_user)
    db_session.commit()

    bad_consent = ConsentRecord(
        user_id=valid_user.id,
        consent_type="TIPO_INVALIDO",
        policy_version="1.0",
        granted=True,
    )
    db_session.add(bad_consent)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    bad_audit = AuditLog(
        actor_user_id=valid_user.id,
        actor_role="PATIENT",
        action="TEST_ACTION",
        entity_type="User",
        outcome="INVALIDO",
    )
    db_session.add(bad_audit)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    bad_session = UserSession(
        user_id=valid_user.id,
        session_token_hash="hash-curto-invalido",
        csrf_token="csrf-token",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
    )
    db_session.add(bad_session)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_foreign_key_delete_policies_restrict_cascade_and_set_null(db_session):
    """Confirma ON DELETE RESTRICT, CASCADE e SET NULL directamente no SQLite."""
    unit = HealthUnit(
        code="HU-BGO-001",
        name="Posto Demo Bengo",
        unit_type="POSTO_SAUDE",
        province="Bengo",
        municipality="Dande",
    )
    db_session.add(unit)
    db_session.flush()

    prof_user = User(
        full_name="Enfermeiro Demo",
        phone="+244900000020",
        password_hash="hash",
        role="PROFESSIONAL",
    )
    patient_with_consent = User(
        full_name="Paciente Com Consentimento",
        phone="+244900000021",
        password_hash="hash",
        role="PATIENT",
    )
    ephemeral_user = User(
        full_name="Paciente Sem Consentimento",
        phone="+244900000022",
        password_hash="hash",
        role="PATIENT",
    )
    db_session.add_all([prof_user, patient_with_consent, ephemeral_user])
    db_session.flush()

    db_session.add(
        ProfessionalProfile(
            user_id=prof_user.id,
            license_number="ORENF-DEMO-020",
            specialty="Enfermagem",
            health_unit_id=unit.id,
        )
    )
    db_session.add(
        ConsentRecord(
            user_id=patient_with_consent.id,
            consent_type="DATA_PROCESSING",
            policy_version="1.0",
            granted=True,
        )
    )
    db_session.add(
        PatientProfile(
            user_id=ephemeral_user.id,
            patient_code="MW-PAT-000022",
            date_of_birth=date(2000, 1, 1),
            sex="M",
            province="Bengo",
            municipality="Dande",
        )
    )
    db_session.add(
        UserSession(
            user_id=ephemeral_user.id,
            session_token_hash=_sample_sha256("ephemeral-session"),
            csrf_token="csrf-ephemeral",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
        )
    )
    audit = AuditLog(
        actor_user_id=ephemeral_user.id,
        actor_role="PATIENT",
        action="TEST_EVENT",
        entity_type="User",
        entity_id=str(ephemeral_user.id),
        outcome="SUCCESS",
    )
    db_session.add(audit)
    db_session.commit()

    # 1. ON DELETE RESTRICT: não permite apagar HealthUnit ligada a ProfessionalProfile
    db_session.delete(unit)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # 2. ON DELETE RESTRICT: não permite apagar User com ConsentRecord
    db_session.delete(patient_with_consent)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # 3. ON DELETE CASCADE (PatientProfile, UserSession) + SET NULL (AuditLog.actor_user_id)
    audit_id = audit.id
    ephemeral_id = ephemeral_user.id
    db_session.delete(ephemeral_user)
    db_session.commit()
    db_session.expire_all()

    remaining_profiles = db_session.query(PatientProfile).filter_by(user_id=ephemeral_id).count()
    remaining_sessions = db_session.query(UserSession).filter_by(user_id=ephemeral_id).count()
    refreshed_audit = db_session.get(AuditLog, audit_id)

    assert remaining_profiles == 0
    assert remaining_sessions == 0
    assert refreshed_audit is not None
    assert refreshed_audit.actor_user_id is None