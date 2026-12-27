from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from app.core.security import hash_password
from app.models import (
    AuditLog,
    HealthUnit,
    PatientProfile,
    ProfessionalProfile,
    TriageResult,
    TriageSession,
    User,
)
from app.repositories.epidemiology.repository import EpidemiologyRepository
from app.repositories.vaccination_repository import VaccinationRepository
from app.schemas.epidemiology import (
    EpidemiologyAccessGrantInput,
    EpidemiologyConditionCreateInput,
    EpidemiologyConditionVersionInput,
    EpidemiologyFilterInput,
    EpidemiologyOccurrenceCreateInput,
)
from app.schemas.vaccination import (
    PatientDeclaredVaccinationInput,
    VaccinationRecordCreateInput,
)
from app.services.epidemiology import (
    EpidemiologyAccessService,
    EpidemiologyAggregationService,
    EpidemiologyExportService,
    EpidemiologyTaxonomyService,
    PrivacyService,
)
from app.services.exceptions import PermissionDomainError, ValidationDomainError
from app.services.vaccination import VaccinationService
from scripts.seed_demo_epidemiology import seed_demo_epidemiology_conditions
from scripts.seed_demo_vaccines import seed_demo_vaccines


def _seed_actors(db_session):
    unit = HealthUnit(
        code="HU-EPI-01",
        name="Centro Demo Epidemiologia Luanda",
        unit_type="CENTRO_SAUDE",
        province="Luanda",
        municipality="Kilamba Kiaxi",
        commune="Golfe",
    )
    db_session.add(unit)
    db_session.flush()

    admin_plain = User(
        full_name="Admin Sem Grant",
        phone="+244950000001",
        password_hash=hash_password("SenhaForte#2026"),
        role="ADMIN",
    )
    admin_epi = User(
        full_name="Admin Epidemiologia",
        phone="+244950000002",
        password_hash=hash_password("SenhaForte#2026"),
        role="ADMIN",
    )
    prof_ver = User(
        full_name="Dr. Verificado Epi",
        phone="+244950000003",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    prof_unv = User(
        full_name="Dr. Pendente Epi",
        phone="+244950000004",
        password_hash=hash_password("SenhaForte#2026"),
        role="PROFESSIONAL",
    )
    pat = User(
        full_name="Paciente Epi Demo",
        phone="+244950000005",
        password_hash=hash_password("SenhaForte#2026"),
        role="PATIENT",
    )
    db_session.add_all([admin_plain, admin_epi, prof_ver, prof_unv, pat])
    db_session.flush()

    pat_profile = PatientProfile(
        user_id=pat.id,
        patient_code="MW-PAT-EPI01",
        date_of_birth=date(1996, 5, 10),
        sex="F",
        province="Luanda",
        municipality="Kilamba Kiaxi",
        commune="Golfe",
        default_health_unit_id=unit.id,
    )
    prof_ver_profile = ProfessionalProfile(
        user_id=prof_ver.id,
        license_number="ORMED-EPI-01",
        specialty="Saúde Pública",
        health_unit_id=unit.id,
        is_verified=True,
    )
    prof_unv_profile = ProfessionalProfile(
        user_id=prof_unv.id,
        license_number="ORMED-EPI-02",
        specialty="Enfermagem",
        health_unit_id=unit.id,
        is_verified=False,
    )
    db_session.add_all([pat_profile, prof_ver_profile, prof_unv_profile])
    db_session.commit()

    seed_demo_epidemiology_conditions(db_session)
    seed_demo_vaccines(db_session)

    for u in (admin_plain, admin_epi, prof_ver, prof_unv, pat):
        db_session.refresh(u)

    EpidemiologyAccessService.upsert_grant(
        db_session,
        admin_actor=admin_plain,
        data=EpidemiologyAccessGrantInput(
            user_id=admin_epi.id,
            can_view_dashboard=True,
            can_export_reports=True,
            can_manage_taxonomy=True,
            is_active=True,
        ),
    )

    return {
        "unit": unit,
        "admin_plain": admin_plain,
        "admin_epi": admin_epi,
        "prof_ver": prof_ver,
        "prof_unv": prof_unv,
        "pat": pat,
    }


def test_privacy_primary_and_complementary_suppression_prevents_subtraction():
    """CT-EPI-03 & CT-EPI-04: Supressão primária (< k) e complementar impedem reconstrução por subtracção."""
    bd1 = PrivacyService.protect_breakdown(
        dimension="province",
        title="Teste 1",
        raw_items=[("Luanda", "Luanda", 10), ("Bengo", "Bengo", 3)],
        threshold=5,
    )
    cell_map = {c.key: c for c in bd1.items}
    assert cell_map["Bengo"].suppressed is True
    assert cell_map["Bengo"].count is None
    assert cell_map["Bengo"].display == "< 5"
    assert cell_map["Luanda"].suppressed is True
    assert cell_map["Luanda"].count is None
    assert cell_map["Luanda"].suppression_reason == "COMPLEMENTARY_DISCLOSURE_PROTECTION"
    assert bd1.total_count == 13

    bd2 = PrivacyService.protect_breakdown(
        dimension="province",
        title="Teste 2",
        raw_items=[("Luanda", "Luanda", 12), ("Huambo", "Huambo", 2), ("Bengo", "Bengo", 2)],
        threshold=5,
    )
    assert sum(1 for c in bd2.items if c.suppressed) == 3
    assert all(c.count is None for c in bd2.items)

    bd3 = PrivacyService.protect_breakdown(
        dimension="province",
        title="Teste 3",
        raw_items=[("Bengo", "Bengo", 3)],
        threshold=5,
    )
    assert bd3.total_suppressed is True
    assert bd3.total_count is None
    assert bd3.total_display == "< 5"

    assert PrivacyService.sanitize_csv_cell("=SUM(A1:A2)").startswith("'")
    assert PrivacyService.sanitize_csv_cell("+cmd|'/C calc'!A0").startswith("'")
    assert PrivacyService.sanitize_csv_cell("-1+1").startswith("'")
    assert PrivacyService.sanitize_csv_cell("@HYPERLINK").startswith("'")
    assert PrivacyService.sanitize_csv_cell("Luanda") == "Luanda"


def test_rbac_access_grants_and_taxonomy_versioning(db_session):
    """CT-EPI-08 & CT-EPI-10: Nem todo Admin acede ao painel; taxonomia versionada permanece DEMO_ACADEMICO."""
    actors = _seed_actors(db_session)
    flt = EpidemiologyFilterInput(date_from=date(2026, 12, 1), date_to=date(2026, 12, 27))

    for unauthorized in (actors["admin_plain"], actors["pat"], actors["prof_ver"], actors["prof_unv"]):
        with pytest.raises(PermissionDomainError):
            EpidemiologyAggregationService.get_dashboard(db_session, actor=unauthorized, filters=flt)

    for invalid_target in (actors["pat"], actors["prof_unv"]):
        with pytest.raises(ValidationDomainError):
            EpidemiologyAccessService.upsert_grant(
                db_session,
                admin_actor=actors["admin_plain"],
                data=EpidemiologyAccessGrantInput(user_id=invalid_target.id),
            )

    c1 = EpidemiologyTaxonomyService.create_condition(
        db_session,
        actor=actors["admin_epi"],
        data=EpidemiologyConditionCreateInput(
            code="EPI-DEMO-CUSTOM",
            name="Condição Sintética v1",
            category="SINDROME_DEMO",
        ),
    )
    assert c1.version == 1 and c1.validation_status == "DEMO_ACADEMICO"

    c2 = EpidemiologyTaxonomyService.create_new_version(
        db_session,
        actor=actors["admin_epi"],
        condition_id=c1.id,
        data=EpidemiologyConditionVersionInput(
            name="Condição Sintética v2",
            category="SINDROME_DEMO",
        ),
    )
    assert c2.version == 2 and c2.previous_version_id == c1.id
    assert c2.validation_status == "DEMO_ACADEMICO"


def test_aggregation_origin_separation_vaccination_privacy_and_export(db_session):
    """CT-EPI-01..11: Separação TRIAGE/SUSPECT/CONFIRMED, vacinação sem cobertura artificial, supressão e exportação CSV."""
    actors = _seed_actors(db_session)
    cond_feb = EpidemiologyRepository.get_latest_condition_by_code(db_session, "EPI-DEMO-FEBRIL")
    cond_resp = EpidemiologyRepository.get_latest_condition_by_code(db_session, "EPI-DEMO-RESP")
    assert cond_feb is not None and cond_resp is not None

    for idx in range(6):
        ts = TriageSession(
            client_operation_id=f"tri-epi-{idx}",
            patient_id=actors["pat"].patient_profile.id,
            health_unit_id=actors["unit"].id,
            chief_complaint="FEBRE_DEMO",
            status="COMPLETED",
            created_at=datetime(2026, 12, 10, 10, idx, tzinfo=timezone.utc),
        )
        db_session.add(ts)
        db_session.flush()
        db_session.add(
            TriageResult(
                triage_session_id=ts.id,
                priority_level="URGENTE",
                has_red_flags=True,
                rule_snapshot_version="RF-DEMO@v1:DEMO_ACADEMICO",
                guidance_text="Orientação demonstrativa.",
            )
        )
    db_session.commit()

    for idx in range(7):
        EpidemiologyTaxonomyService.register_occurrence(
            db_session,
            actor=actors["prof_ver"],
            data=EpidemiologyOccurrenceCreateInput(
                condition_id=cond_feb.id,
                classification_origin="SUSPECT",
                event_date=date(2026, 12, 12),
                province="Luanda",
                municipality="Kilamba Kiaxi",
                commune="Golfe",
                age_group="25_44",
                sex="F",
            ),
            today_luanda=date(2026, 12, 27),
        )

    for idx in range(2):
        EpidemiologyTaxonomyService.register_occurrence(
            db_session,
            actor=actors["prof_ver"],
            data=EpidemiologyOccurrenceCreateInput(
                condition_id=cond_resp.id,
                classification_origin="CONFIRMED",
                event_date=date(2026, 12, 13),
                province="Bengo",
                municipality="Dande",
                age_group="15_24",
                sex="M",
                confirmation_basis="Confirmação clínica/laboratorial demonstrativa.",
            ),
            today_luanda=date(2026, 12, 27),
        )

    with pytest.raises(ValidationError):
        EpidemiologyOccurrenceCreateInput(
            condition_id=cond_resp.id,
            classification_origin="CONFIRMED",
            event_date=date(2026, 12, 13),
            province="Bengo",
            municipality="Dande",
            confirmation_basis="",
        )

    vac = VaccinationRepository.get_latest_vaccine_by_code(db_session, "VAC-DEMO-A")
    for idx in range(6):
        VaccinationService.record_professional_dose(
            db_session,
            actor=actors["prof_ver"],
            data=VaccinationRecordCreateInput(
                patient_id=actors["pat"].patient_profile.id,
                vaccine_id=vac.id,
                dose_number=idx + 1,
                administered_date=date(2026, 12, 10 + (idx % 5)),
            ),
            today_luanda=date(2026, 12, 27),
        )
    for idx in range(2):
        VaccinationService.record_patient_declaration(
            db_session,
            actor=actors["pat"],
            data=PatientDeclaredVaccinationInput(
                vaccine_id=vac.id,
                dose_number=idx + 1,
                administered_date=date(2026, 12, 1 + idx),
            ),
            today_luanda=date(2026, 12, 27),
        )

    flt = EpidemiologyFilterInput(date_from=date(2026, 12, 1), date_to=date(2026, 12, 27))
    dash = EpidemiologyAggregationService.get_dashboard(
        db_session,
        actor=actors["admin_epi"],
        filters=flt,
    )

    origin_cells = {c.key: c for c in dash.origin_breakdown.items}
    assert origin_cells["CONFIRMED"].suppressed is True
    assert origin_cells["CONFIRMED"].count is None
    assert origin_cells["CONFIRMED"].display == "< 5"
    assert origin_cells["TRIAGE"].suppressed is True
    assert origin_cells["TRIAGE"].count is None
    assert origin_cells["TRIAGE"].suppression_reason == "COMPLEMENTARY_DISCLOSURE_PROTECTION"
    assert origin_cells["SUSPECT"].count == 7

    assert "cobertura vacinal" in dash.vaccination_coverage_notice.lower()
    vac_by_vac = {c.key: c for c in dash.vaccination_by_vaccine.items}
    assert vac_by_vac["VAC-DEMO-A"].count == 6

    assert len(dash.indicator_cards) == 4
    for card in dash.indicator_cards:
        assert card.provenance.source
        assert card.provenance.formula
        assert card.provenance.validation_status == "DEMO_ACADEMICO"

    dumped = dash.model_dump_json()
    assert "Paciente Epi Demo" not in dumped
    assert "MW-PAT-EPI01" not in dumped

    filename, csv_content = EpidemiologyExportService.export_aggregated_csv(
        db_session,
        actor=actors["admin_epi"],
        filters=flt,
    )
    assert filename.endswith(".csv")
    assert "DEMO_ACADEMICO" in csv_content
    assert "< 5" in csv_content
    assert "Suprimido (complementar)" in csv_content
    assert "Paciente Epi Demo" not in csv_content
    assert "MW-PAT-EPI01" not in csv_content

    export_logs = db_session.query(AuditLog).filter_by(action="EPIDEMIO_REPORT_EXPORTED", outcome="SUCCESS").all()
    assert len(export_logs) == 1


def test_filter_granularity_rejects_narrow_commune_combo_and_rolls_up_geo(db_session):
    """CT-EPI-07: Combinação demasiado granular com comuna é rejeitada; nível geográfico faz recuo automático."""
    actors = _seed_actors(db_session)
    cond_feb = EpidemiologyRepository.get_latest_condition_by_code(db_session, "EPI-DEMO-FEBRIL")

    with pytest.raises(ValidationError):
        EpidemiologyFilterInput(
            date_from=date(2026, 12, 1),
            date_to=date(2026, 12, 27),
            province="Luanda",
            municipality="Kilamba Kiaxi",
            commune="Golfe",
            age_group="25_44",
            condition_code="EPI-DEMO-FEBRIL",
        )

    for muni in ("Kilamba Kiaxi", "Belas"):
        for idx in range(3):
            EpidemiologyTaxonomyService.register_occurrence(
                db_session,
                actor=actors["prof_ver"],
                data=EpidemiologyOccurrenceCreateInput(
                    condition_id=cond_feb.id,
                    classification_origin="SUSPECT",
                    event_date=date(2026, 12, 15 + idx),
                    province="Luanda",
                    municipality=muni,
                    age_group="25_44",
                    sex="F",
                ),
                today_luanda=date(2026, 12, 27),
            )

    flt_luanda = EpidemiologyFilterInput(
        date_from=date(2026, 12, 1),
        date_to=date(2026, 12, 27),
        province="Luanda",
    )
    dash = EpidemiologyAggregationService.get_dashboard(
        db_session,
        actor=actors["admin_epi"],
        filters=flt_luanda,
    )
    assert dash.geographic_breakdown.dimension == "province"
    assert dash.geographic_breakdown.granularity_note is not None
    assert dash.geographic_breakdown.items[0].count == 6
