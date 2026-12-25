from datetime import date, datetime, timedelta, timezone
import json

import pytest

from app.core.security import hash_password, hash_token_sha256
from app.models import (
    AuditLog,
    HealthUnit,
    PatientProfile,
    ProfessionalProfile,
    QRAccessToken,
    User,
    VaccinationRecord,
    VaccineCatalog,
)
from app.repositories.vaccination_repository import VaccinationRepository
from app.schemas.vaccination import (
    PatientDeclaredVaccinationInput,
    VaccinationRecordCorrectionInput,
    VaccinationRecordCreateInput,
    VaccineCatalogCreateInput,
    VaccineCatalogVersionInput,
)
from app.services.audit_service import AuditService
from app.services.exceptions import (
    ConflictDomainError,
    PermissionDomainError,
    ValidationDomainError,
)
from app.services.vaccination import (
    QRVerificationService,
    VaccinationService,
    VaccineCatalogService,
)
from scripts.seed_demo_vaccines import seed_demo_vaccines


def _seed_actors(db_session):
    unit_a = HealthUnit(
        code="HU-V06-A",
        name="Centro Demo Luanda A",
        unit_type="CENTRO_SAUDE",
        province="Luanda",
        municipality="Kilamba Kiaxi",
    )
    unit_b = HealthUnit(
        code="HU-V06-B",
        name="Posto Demo Benguela B",
        unit_type="POSTO_SAUDE",
        province="Benguela",
        municipality="Lobito",
    )
    db_session.add_all([unit_a, unit_b])
    db_session.flush()

    admin_u = User(
        full_name="Admin CP06",
        phone="+244941000001",
        password_hash=hash_password("SenhaForte#2026"),
        role="ADMIN",
    )
    pat_a_u = User(
        full_name="Paciente A Vac",
        phone="+244941000002",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    pat_b_u = User(
        full_name="Paciente B Vac",
        phone="+244941000003",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    prof_a_u = User(
        full_name="Enf. Verificada A",
        phone="+244941000004",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    prof_b_u = User(
        full_name="Enf. Verificada B",
        phone="+244941000005",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    prof_unv_u = User(
        full_name="Enf. Pendente",
        phone="+244941000006",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    db_session.add_all([admin_u, pat_a_u, pat_b_u, prof_a_u, prof_b_u, prof_unv_u])
    db_session.flush()

    pat_a = PatientProfile(
        user_id=pat_a_u.id,
        patient_code="MW-PAT-V06A",
        date_of_birth=date(1998, 2, 15),
        sex="F",
        province="Luanda",
        municipality="Kilamba Kiaxi",
        default_health_unit_id=unit_a.id,
    )
    pat_b = PatientProfile(
        user_id=pat_b_u.id,
        patient_code="MW-PAT-V06B",
        date_of_birth=date(1995, 9, 10),
        sex="M",
        province="Benguela",
        municipality="Lobito",
        default_health_unit_id=unit_b.id,
    )
    prof_a = ProfessionalProfile(
        user_id=prof_a_u.id,
        license_number="ORENF-V06-A",
        specialty="Saúde Pública",
        health_unit_id=unit_a.id,
        is_verified=True,
    )
    prof_b = ProfessionalProfile(
        user_id=prof_b_u.id,
        license_number="ORENF-V06-B",
        specialty="Saúde Pública",
        health_unit_id=unit_b.id,
        is_verified=True,
    )
    prof_unv = ProfessionalProfile(
        user_id=prof_unv_u.id,
        license_number="ORENF-V06-U",
        specialty="Enfermagem",
        health_unit_id=unit_a.id,
        is_verified=False,
    )
    db_session.add_all([pat_a, pat_b, prof_a, prof_b, prof_unv])
    db_session.commit()
    for user in (admin_u, pat_a_u, pat_b_u, prof_a_u, prof_b_u, prof_unv_u):
        db_session.refresh(user)
    return {
        "unit_a": unit_a,
        "unit_b": unit_b,
        "admin": admin_u,
        "pat_a": pat_a_u,
        "pat_b": pat_b_u,
        "prof_a": prof_a_u,
        "prof_b": prof_b_u,
        "prof_unv": prof_unv_u,
    }


def test_catalog_versioning_rbac_and_historical_immutability(db_session):
    """CT-VAC-01 & CT-VAC-07: Gestão versionada do catálogo sem alterar registos históricos nem promover estado clínico."""
    actors = _seed_actors(db_session)

    # Paciente e Profissional não podem criar entradas administrativas no catálogo
    for forbidden in (actors["pat_a"], actors["prof_a"]):
        with pytest.raises(PermissionDomainError):
            VaccineCatalogService.create_vaccine(
                db_session,
                actor=forbidden,
                data=VaccineCatalogCreateInput(
                    code="VAC-TEST-01",
                    name="Vacina Teste Indevida",
                ),
            )

    # Admin cria v1 -> sempre DEMO_ACADEMICO
    v1 = VaccineCatalogService.create_vaccine(
        db_session,
        actor=actors["admin"],
        data=VaccineCatalogCreateInput(
            code="VAC-DEMO-X",
            name="Vacina Sintética X v1",
            short_description="Descrição v1",
            expected_doses_count=2,
            interval_days_between_doses=28,
        ),
    )
    assert v1.version == 1
    assert v1.validation_status == "DEMO_ACADEMICO"

    # Registar dose com v1
    rec, _ = VaccinationService.record_professional_dose(
        db_session,
        actor=actors["prof_a"],
        data=VaccinationRecordCreateInput(
            patient_id=actors["pat_a"].patient_profile.id,
            vaccine_id=v1.id,
            dose_number=1,
            administered_date=date(2026, 12, 1),
        ),
        today_luanda=date(2026, 12, 22),
    )

    # Admin cria v2 -> desactiva v1, gera v2 mantendo DEMO_ACADEMICO e sem alterar rec histórico
    v2 = VaccineCatalogService.create_new_version(
        db_session,
        actor=actors["admin"],
        vaccine_id=v1.id,
        data=VaccineCatalogVersionInput(
            name="Vacina Sintética X v2 Actualizada",
            short_description="Nova descrição v2",
            expected_doses_count=3,
            interval_days_between_doses=30,
        ),
    )
    assert v2.version == 2
    assert v2.previous_version_id == v1.id
    assert v2.validation_status == "DEMO_ACADEMICO"
    db_session.refresh(v1)
    assert v1.is_active is False

    db_session.expire_all()
    reloaded_rec = db_session.get(VaccinationRecord, rec.id)
    assert reloaded_rec.vaccine_name_snapshot == "Vacina Sintética X v1"
    assert reloaded_rec.vaccine_version_snapshot == 1


def test_dose_registration_calendar_rules_warnings_and_corrections(db_session):
    """CT-VAC-02, CT-VAC-05, CT-VAC-06: Registo oficial, ausência de data artificial, avisos informativos e correcção auditada."""
    actors = _seed_actors(db_session)
    assert seed_demo_vaccines(db_session) == 4
    assert seed_demo_vaccines(db_session) == 0  # idempotente

    vac_2doses = VaccinationRepository.get_latest_vaccine_by_code(db_session, "VAC-DEMO-A")
    vac_no_rule = VaccinationRepository.get_latest_vaccine_by_code(db_session, "VAC-DEMO-C")
    assert vac_2doses is not None and vac_no_rule is not None

    # 1. Profissional não verificado e Paciente não podem registar dose oficial
    for forbidden in (actors["prof_unv"], actors["pat_a"], actors["admin"]):
        with pytest.raises(PermissionDomainError):
            VaccinationService.record_professional_dose(
                db_session,
                actor=forbidden,
                data=VaccinationRecordCreateInput(
                    patient_id=actors["pat_a"].patient_profile.id,
                    vaccine_id=vac_2doses.id,
                    dose_number=1,
                    administered_date=date(2026, 12, 5),
                ),
                today_luanda=date(2026, 12, 22),
            )

    # 2. Profissional B (outra unidade, sem vínculo) bloqueado de registar em Paciente A
    with pytest.raises(PermissionDomainError):
        VaccinationService.record_professional_dose(
            db_session,
            actor=actors["prof_b"],
            data=VaccinationRecordCreateInput(
                patient_id=actors["pat_a"].patient_profile.id,
                vaccine_id=vac_2doses.id,
                dose_number=1,
                administered_date=date(2026, 12, 5),
            ),
            today_luanda=date(2026, 12, 22),
        )

    # 3. Data futura rejeitada (CT-VAC-05)
    with pytest.raises(ValidationDomainError):
        VaccinationService.record_professional_dose(
            db_session,
            actor=actors["prof_a"],
            data=VaccinationRecordCreateInput(
                patient_id=actors["pat_a"].patient_profile.id,
                vaccine_id=vac_2doses.id,
                dose_number=1,
                administered_date=date(2026, 12, 25),
            ),
            today_luanda=date(2026, 12, 22),
        )

    # 4. Vacina sem regra (VAC-DEMO-C) NÃO inventa next_due_date (CT-VAC-06)
    rec_no_rule, _ = VaccinationService.record_professional_dose(
        db_session,
        actor=actors["prof_a"],
        data=VaccinationRecordCreateInput(
            patient_id=actors["pat_a"].patient_profile.id,
            vaccine_id=vac_no_rule.id,
            dose_number=1,
            administered_date=date(2026, 12, 1),
        ),
        today_luanda=date(2026, 12, 22),
    )
    assert rec_no_rule.next_due_date is None
    assert rec_no_rule.next_due_date_source == "NONE"

    # 5. Em modo operacional (demo_mode=False), vacina DEMO_ACADEMICO é bloqueada
    with pytest.raises(ValidationDomainError):
        VaccinationService.record_professional_dose(
            db_session,
            actor=actors["prof_a"],
            data=VaccinationRecordCreateInput(
                patient_id=actors["pat_a"].patient_profile.id,
                vaccine_id=vac_2doses.id,
                dose_number=1,
                administered_date=date(2026, 12, 1),
            ),
            today_luanda=date(2026, 12, 22),
            demo_mode=False,
        )

    # 6. Registo válido com DEMO_RULE + segunda dose com intervalo curto gera aviso informativo sem bloquear
    rec1, warn1 = VaccinationService.record_professional_dose(
        db_session,
        actor=actors["prof_a"],
        data=VaccinationRecordCreateInput(
            patient_id=actors["pat_a"].patient_profile.id,
            vaccine_id=vac_2doses.id,
            dose_number=1,
            administered_date=date(2026, 12, 1),
            batch_number="LOTE-A01",
            client_operation_id="vac-op-001",
        ),
        today_luanda=date(2026, 12, 22),
    )
    assert rec1.next_due_date == date(2026, 12, 29)
    assert rec1.next_due_date_source == "DEMO_RULE"
    assert warn1 == []

    # Duplicado exacto -> ConflictDomainError
    with pytest.raises(ConflictDomainError):
        VaccinationService.record_professional_dose(
            db_session,
            actor=actors["prof_a"],
            data=VaccinationRecordCreateInput(
                patient_id=actors["pat_a"].patient_profile.id,
                vaccine_id=vac_2doses.id,
                dose_number=1,
                administered_date=date(2026, 12, 1),
            ),
            today_luanda=date(2026, 12, 22),
        )

    # 2.ª dose após 10 dias (menor que 28 dias demo) -> aceite com aviso informativo
    rec2, warn2 = VaccinationService.record_professional_dose(
        db_session,
        actor=actors["prof_a"],
        data=VaccinationRecordCreateInput(
            patient_id=actors["pat_a"].patient_profile.id,
            vaccine_id=vac_2doses.id,
            dose_number=2,
            administered_date=date(2026, 12, 11),
        ),
        today_luanda=date(2026, 12, 22),
    )
    assert rec2.next_due_date is None  # última dose do esquema de 2
    assert len(warn2) == 1 and "Aviso informativo" in warn2[0]

    # 7. Correcção rastreável preserva valores anteriores e motivo
    corrected = VaccinationService.correct_record(
        db_session,
        actor=actors["prof_a"],
        record_id=rec1.id,
        data=VaccinationRecordCorrectionInput(
            dose_number=1,
            administered_date=date(2026, 12, 1),
            batch_number="LOTE-A01-CORRIGIDO",
            reason="Correcção de etiqueta do frasco.",
        ),
        today_luanda=date(2026, 12, 22),
    )
    assert corrected.verification_status == "CORRECTED"
    assert len(corrected.corrections) == 1
    prev_vals = json.loads(corrected.corrections[0].previous_values_json)
    new_vals = json.loads(corrected.corrections[0].new_values_json)
    assert prev_vals["batch_number"] == "LOTE-A01"
    assert new_vals["batch_number"] == "LOTE-A01-CORRIGIDO"

    # 8. Declaração própria do paciente fica estritamente separada (DECLARED_UNVERIFIED)
    declared = VaccinationService.record_patient_declaration(
        db_session,
        actor=actors["pat_a"],
        data=PatientDeclaredVaccinationInput(
            vaccine_id=vac_no_rule.id,
            dose_number=2,
            administered_date=date(2026, 11, 10),
            notes="Tomada em campanha móvel anterior.",
        ),
        today_luanda=date(2026, 12, 22),
    )
    assert declared.record_source == "PATIENT_DECLARED"
    assert declared.verification_status == "DECLARED_UNVERIFIED"
    assert declared.recorded_by_professional_id is None


def test_wallet_isolation_patient_professional_and_admin(db_session):
    """CT-VAC-03 & CT-VAC-04: Isolamento da carteira entre pacientes, profissionais sem vínculo e Admin."""
    actors = _seed_actors(db_session)
    seed_demo_vaccines(db_session)
    vac = VaccinationRepository.get_latest_vaccine_by_code(db_session, "VAC-DEMO-A")

    VaccinationService.record_professional_dose(
        db_session,
        actor=actors["prof_a"],
        data=VaccinationRecordCreateInput(
            patient_id=actors["pat_a"].patient_profile.id,
            vaccine_id=vac.id,
            dose_number=1,
            administered_date=date(2026, 12, 2),
        ),
        today_luanda=date(2026, 12, 22),
    )

    # Paciente A acede à própria carteira; bloqueado da carteira de Paciente B
    own_wallet = VaccinationService.get_patient_wallet(db_session, actor=actors["pat_a"])
    assert own_wallet.confirmed_count == 1

    with pytest.raises(PermissionDomainError):
        VaccinationService.get_patient_wallet(
            db_session,
            actor=actors["pat_a"],
            target_patient_id=actors["pat_b"].patient_profile.id,
        )

    # Admin e Profissional B (sem vínculo) bloqueados da carteira de Paciente A
    for forbidden in (actors["admin"], actors["prof_b"], actors["prof_unv"]):
        with pytest.raises(PermissionDomainError):
            VaccinationService.get_patient_wallet(
                db_session,
                actor=forbidden,
                target_patient_id=actors["pat_a"].patient_profile.id,
            )


def test_qr_token_generation_sha256_expiry_revocation_rbac_and_audit(db_session):
    """CT-QR-01..06: 256 bits, apenas hash SHA-256, TTL 24h, revogação, apenas Prof verificado e QR_VERIFY sem token."""
    actors = _seed_actors(db_session)
    seed_demo_vaccines(db_session)
    vac = VaccinationRepository.get_latest_vaccine_by_code(db_session, "VAC-DEMO-A")

    VaccinationService.record_professional_dose(
        db_session,
        actor=actors["prof_a"],
        data=VaccinationRecordCreateInput(
            patient_id=actors["pat_a"].patient_profile.id,
            vaccine_id=vac.id,
            dose_number=1,
            administered_date=date(2026, 12, 3),
            notes="Nota clínica privada que não deve ir no QR",
        ),
        today_luanda=date(2026, 12, 22),
    )

    fixed_now = datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc)
    gen = QRVerificationService.generate_wallet_token(
        db_session,
        actor=actors["pat_a"],
        verify_base_url="http://127.0.0.1:8000/professional/qr/verify",
        now_utc=fixed_now,
    )

    # CT-QR-01: Entropia 256 bits (>=43 chars base64url), URL sem dados pessoais, apenas hash SHA-256 persistido
    assert len(gen.raw_token) >= 43
    assert actors["pat_a"].full_name not in gen.verify_url
    assert actors["pat_a"].patient_profile.patient_code not in gen.verify_url
    assert gen.qr_svg_data_uri.startswith("data:image/svg+xml;base64,")
    stored = db_session.get(QRAccessToken, gen.token_record.id)
    assert stored is not None
    assert stored.token_hash == hash_token_sha256(gen.raw_token)
    assert stored.token_hash != gen.raw_token

    # CT-QR-04: Paciente, Profissional não verificado e Admin bloqueados de verificar QR
    for unauthorized in (actors["pat_a"], actors["prof_unv"], actors["admin"]):
        with pytest.raises(PermissionDomainError):
            QRVerificationService.verify_token(
                db_session,
                actor=unauthorized,
                raw_input=gen.verify_url,
                now_utc=fixed_now + timedelta(hours=1),
            )

    # CT-QR-02 & CT-QR-05: Profissional verificado valida dentro das 24h -> sucesso + QR_VERIFY
    verified = QRVerificationService.verify_token(
        db_session,
        actor=actors["prof_b"],
        raw_input=gen.verify_url,
        now_utc=fixed_now + timedelta(hours=2),
    )
    assert verified.patient_code == "MW-PAT-V06A"
    assert verified.confirmed_count == 1
    assert not hasattr(verified, "phone")
    assert not hasattr(verified, "notes")

    # Expirado após 24h -> rejeitado (CT-QR-02)
    with pytest.raises(ValidationDomainError, match="inválido, expirado ou revogado"):
        QRVerificationService.verify_token(
            db_session,
            actor=actors["prof_b"],
            raw_input=gen.raw_token,
            now_utc=fixed_now + timedelta(hours=24, minutes=1),
        )

    # Paciente B não pode revogar token de Paciente A
    with pytest.raises(PermissionDomainError):
        QRVerificationService.revoke_token(
            db_session,
            actor=actors["pat_b"],
            token_id=gen.token_record.id,
        )

    # CT-QR-03: Revogação imediata invalida o token mesmo dentro das 24h
    QRVerificationService.revoke_token(
        db_session,
        actor=actors["pat_a"],
        token_id=gen.token_record.id,
        now_utc=fixed_now + timedelta(hours=3),
    )
    with pytest.raises(ValidationDomainError, match="inválido, expirado ou revogado"):
        QRVerificationService.verify_token(
            db_session,
            actor=actors["prof_b"],
            raw_input=gen.raw_token,
            now_utc=fixed_now + timedelta(hours=4),
        )

    # CT-QR-05 & CT-QR-06: QR_VERIFY gravado e raw_token ausente em toda a tabela AuditLog
    verify_logs = db_session.query(AuditLog).filter_by(action="QR_VERIFY", outcome="SUCCESS").all()
    assert len(verify_logs) == 1
    all_logs = db_session.query(AuditLog).all()
    assert all(gen.raw_token not in (log.metadata_json or "") for log in all_logs)
    assert all(gen.raw_token not in (log.entity_id or "") for log in all_logs)


def test_vaccination_record_rollback_on_audit_failure(db_session, monkeypatch):
    """Falha intermédia ao registar vacinação reverte completamente a transacção."""
    actors = _seed_actors(db_session)
    seed_demo_vaccines(db_session)
    vac = VaccinationRepository.get_latest_vaccine_by_code(db_session, "VAC-DEMO-A")

    def _boom(*_args, **_kwargs):
        raise RuntimeError("Erro simulado na auditoria")

    monkeypatch.setattr(AuditService, "record_event", staticmethod(_boom))

    with pytest.raises(RuntimeError):
        VaccinationService.record_professional_dose(
            db_session,
            actor=actors["prof_a"],
            data=VaccinationRecordCreateInput(
                patient_id=actors["pat_a"].patient_profile.id,
                vaccine_id=vac.id,
                dose_number=1,
                administered_date=date(2026, 12, 4),
            ),
            today_luanda=date(2026, 12, 22),
        )

    assert db_session.query(VaccinationRecord).count() == 0
