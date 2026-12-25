from datetime import date, datetime, timedelta, timezone
import hashlib

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.models import (
    HealthUnit,
    PatientProfile,
    ProfessionalProfile,
    QRAccessToken,
    User,
    VaccinationRecord,
    VaccinationRecordCorrection,
    VaccineCatalog,
)


def _sha256_hex(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def _create_base_actors(db_session):
    unit = HealthUnit(
        code="HU-CP06-01",
        name="Centro Demo Vacinação Luanda",
        unit_type="CENTRO_SAUDE",
        province="Luanda",
        municipality="Belas",
    )
    db_session.add(unit)
    db_session.flush()

    admin_user = User(
        full_name="Admin Demo CP06",
        phone="+244940000001",
        password_hash="$argon2id$demo-placeholder",
        role="ADMIN",
    )
    patient_user = User(
        full_name="Paciente Demo CP06",
        phone="+244940000002",
        password_hash="$argon2id$demo-placeholder",
        role="PATIENT",
    )
    prof_user = User(
        full_name="Enf. Demo CP06",
        phone="+244940000003",
        password_hash="$argon2id$demo-placeholder",
        role="PROFESSIONAL",
    )
    db_session.add_all([admin_user, patient_user, prof_user])
    db_session.flush()

    patient = PatientProfile(
        user_id=patient_user.id,
        patient_code="MW-PAT-CP0601",
        date_of_birth=date(1999, 6, 15),
        sex="F",
        province="Luanda",
        municipality="Belas",
        default_health_unit_id=unit.id,
    )
    professional = ProfessionalProfile(
        user_id=prof_user.id,
        license_number="ORENF-CP06-001",
        specialty="Enfermagem de Saúde Pública",
        health_unit_id=unit.id,
        is_verified=True,
    )
    db_session.add_all([patient, professional])
    db_session.commit()
    return unit, admin_user, patient_user, prof_user, patient, professional


def test_cp06_domain_graph_versioning_corrections_and_qr_token(db_session):
    """Valida catálogo versionado, registo vacinal, correcção imutável e QRAccessToken (hash SHA-256)."""
    unit, admin_user, patient_user, _, patient, professional = _create_base_actors(db_session)

    vac_v1 = VaccineCatalog(
        code="VAC-DEMO-A",
        version=1,
        name="Vacina Demonstrativa Alfa",
        short_description="Entrada sintética para demonstração académica (PV-02 pendente).",
        expected_doses_count=2,
        interval_days_between_doses=28,
        validation_status="DEMO_ACADEMICO",
        is_active=True,
        created_by_user_id=admin_user.id,
        updated_by_user_id=admin_user.id,
    )
    db_session.add(vac_v1)
    db_session.flush()

    record = VaccinationRecord(
        record_code="MW-VAC-000001",
        patient_id=patient.id,
        vaccine_id=vac_v1.id,
        vaccine_code_snapshot=vac_v1.code,
        vaccine_name_snapshot=vac_v1.name,
        vaccine_version_snapshot=vac_v1.version,
        vaccine_validation_status_snapshot=vac_v1.validation_status,
        dose_number=1,
        dose_label="1.ª Dose",
        administered_date=date(2026, 12, 1),
        batch_number="LOTE-DEMO-01",
        health_unit_id=unit.id,
        recorded_by_professional_id=professional.id,
        record_source="PROFESSIONAL_CONFIRMED",
        verification_status="CONFIRMED",
        next_due_date=date(2026, 12, 29),
        next_due_date_source="DEMO_RULE",
        is_demo_academic=True,
    )
    db_session.add(record)
    db_session.flush()

    correction = VaccinationRecordCorrection(
        vaccination_record_id=record.id,
        corrected_by_professional_id=professional.id,
        previous_values_json='{"batch_number": "LOTE-DEMO-01"}',
        new_values_json='{"batch_number": "LOTE-DEMO-01B"}',
        reason="Correcção de dígito do lote registado.",
    )
    db_session.add(correction)

    qr_token = QRAccessToken(
        patient_id=patient.id,
        created_by_user_id=patient_user.id,
        token_hash=_sha256_hex("raw-token-never-persisted"),
        scope="VACCINATION_WALLET",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
    )
    db_session.add(qr_token)
    db_session.commit()
    db_session.expire_all()

    loaded_record = db_session.get(VaccinationRecord, record.id)
    assert loaded_record is not None
    assert loaded_record.vaccine_version_snapshot == 1
    assert len(loaded_record.corrections) == 1

    loaded_qr = db_session.get(QRAccessToken, qr_token.id)
    assert loaded_qr is not None
    assert len(loaded_qr.token_hash) == 64
    assert not hasattr(QRAccessToken, "pin_hash")
    assert not hasattr(QRAccessToken, "pin_failed_attempts")
    assert db_session.execute(text("PRAGMA integrity_check;")).scalar() == "ok"


def test_cp06_check_constraints_and_delete_protection(db_session):
    """Confirma restrições CHECK (sem confirmação sem profissional, SHA-256 64 chars) e ON DELETE RESTRICT."""
    unit, admin_user, patient_user, _, patient, professional = _create_base_actors(db_session)

    vac = VaccineCatalog(
        code="VAC-DEMO-CHK",
        version=1,
        name="Vacina Demo Check",
        validation_status="DEMO_ACADEMICO",
        created_by_user_id=admin_user.id,
    )
    db_session.add(vac)
    db_session.commit()

    # 1. Registo PROFESSIONAL_CONFIRMED sem profissional responsável -> rejeitado na BD
    db_session.add(
        VaccinationRecord(
            record_code="MW-VAC-BAD01",
            patient_id=patient.id,
            vaccine_id=vac.id,
            vaccine_code_snapshot=vac.code,
            vaccine_name_snapshot=vac.name,
            vaccine_version_snapshot=1,
            vaccine_validation_status_snapshot="DEMO_ACADEMICO",
            dose_number=1,
            administered_date=date(2026, 12, 1),
            recorded_by_professional_id=None,
            record_source="PROFESSIONAL_CONFIRMED",
            verification_status="CONFIRMED",
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # 2. Registo PATIENT_DECLARED com estado CONFIRMED -> rejeitado na BD
    db_session.add(
        VaccinationRecord(
            record_code="MW-VAC-BAD02",
            patient_id=patient.id,
            vaccine_id=vac.id,
            vaccine_code_snapshot=vac.code,
            vaccine_name_snapshot=vac.name,
            vaccine_version_snapshot=1,
            vaccine_validation_status_snapshot="DEMO_ACADEMICO",
            dose_number=1,
            administered_date=date(2026, 12, 1),
            recorded_by_professional_id=None,
            record_source="PATIENT_DECLARED",
            verification_status="CONFIRMED",
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # 3. QRAccessToken com token_hash fora dos 64 caracteres SHA-256 -> rejeitado
    db_session.add(
        QRAccessToken(
            patient_id=patient.id,
            created_by_user_id=patient_user.id,
            token_hash="token-em-texto-curto",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # 4. ON DELETE RESTRICT impede eliminar vacina referenciada por registo histórico
    valid_rec = VaccinationRecord(
        record_code="MW-VAC-OK01",
        patient_id=patient.id,
        vaccine_id=vac.id,
        vaccine_code_snapshot=vac.code,
        vaccine_name_snapshot=vac.name,
        vaccine_version_snapshot=1,
        vaccine_validation_status_snapshot="DEMO_ACADEMICO",
        dose_number=1,
        administered_date=date(2026, 12, 2),
        health_unit_id=unit.id,
        recorded_by_professional_id=professional.id,
        record_source="PROFESSIONAL_CONFIRMED",
        verification_status="CONFIRMED",
    )
    db_session.add(valid_rec)
    db_session.commit()

    db_session.delete(vac)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_qr_third_party_pin_cannot_be_enabled_by_env():
    """CT-QR-07 / Fase 4.6: QR_ALLOW_THIRD_PARTY_PIN=True é bloqueado mesmo por variável de ambiente."""
    with pytest.raises(ValueError, match="QR_ALLOW_THIRD_PARTY_PIN"):
        Settings(qr_allow_third_party_pin=True)