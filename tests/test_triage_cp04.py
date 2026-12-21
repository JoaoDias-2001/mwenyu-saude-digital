from datetime import date
import json
import re
import uuid
import pytest

from app.models import AuditLog, HealthUnit, TriageAnswer, TriageResult, TriageSession
from app.repositories.triage_repository import TriageRepository
from app.schemas.admin import ProfessionalVerificationInput
from app.schemas.auth import PatientRegisterInput, ProfessionalRegisterInput
from app.schemas.triage import (
    TriageRuleVersionInput,
    TriageSubmissionInput,
)
from app.services.admin_service import AdminService
from app.services.auth_service import AuthService
from app.services.triage.catalog import DEMO_TRIAGE_RULES_SEED
from app.services.triage.engine import (
    NON_DIAGNOSTIC_DISCLAIMER_PT,
    RuleSnapshot,
    TriageAnswerDTO,
    TriageEngine,
)
from app.services.triage.service import TriageService
from scripts.create_admin import create_admin_user


def _extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "Token CSRF não encontrado no HTML."
    return match.group(1)


def _extract_client_op_id(html: str) -> str:
    match = re.search(r'name="client_operation_id"\s+value="([^"]+)"', html)
    assert match is not None, "client_operation_id não encontrado no wizard."
    return match.group(1)


def _login(client, phone: str, password: str):
    client.cookies.clear()
    res = client.post(
        "/auth/login",
        data={"identifier": phone, "password": password},
        follow_redirects=False,
    )
    assert res.status_code == 303


def _seed_triage_actors(db_session):
    admin = create_admin_user(
        db_session,
        full_name="Admin Triagem Demo",
        phone="+244929000001",
        password="AdminForte#2026",
    )
    unit_a = HealthUnit(
        code="HU-TRI-A",
        name="Centro Triagem Unidade A",
        unit_type="CENTRO_SAUDE",
        province="Luanda",
        municipality="Kilamba Kiaxi",
    )
    unit_b = HealthUnit(
        code="HU-TRI-B",
        name="Centro Triagem Unidade B",
        unit_type="CENTRO_SAUDE",
        province="Benguela",
        municipality="Lobito",
    )
    db_session.add_all([unit_a, unit_b])
    db_session.commit()

    pat_a = AuthService.register_patient(
        db_session,
        PatientRegisterInput(
            full_name="Paciente Triagem A",
            phone="+244929000002",
            password="SenhaForte#2026",
            date_of_birth=date(1998, 2, 10),
            sex="F",
            province="Luanda",
            municipality="Kilamba Kiaxi",
            default_health_unit_id=unit_a.id,
            consent_data_processing=True,
        ),
    )
    pat_b = AuthService.register_patient(
        db_session,
        PatientRegisterInput(
            full_name="Paciente Triagem B",
            phone="+244929000003",
            password="SenhaForte#2026",
            date_of_birth=date(1995, 5, 20),
            sex="M",
            province="Benguela",
            municipality="Lobito",
            default_health_unit_id=unit_b.id,
            consent_data_processing=True,
        ),
    )
    prof_unit_a = AuthService.register_professional(
        db_session,
        ProfessionalRegisterInput(
            full_name="Dr. Unidade A",
            phone="+244929000004",
            password="SenhaForte#2026",
            license_number="ORMED-TRI-A",
            specialty="Medicina Geral",
            health_unit_id=unit_a.id,
        ),
    )
    prof_unit_b = AuthService.register_professional(
        db_session,
        ProfessionalRegisterInput(
            full_name="Dra. Unidade B",
            phone="+244929000005",
            password="SenhaForte#2026",
            license_number="ORMED-TRI-B",
            specialty="Enfermagem",
            health_unit_id=unit_b.id,
        ),
    )
    prof_unverified = AuthService.register_professional(
        db_session,
        ProfessionalRegisterInput(
            full_name="Profissional Pendente A",
            phone="+244929000006",
            password="SenhaForte#2026",
            license_number="ORMED-TRI-PEND",
            specialty="Enfermagem",
            health_unit_id=unit_a.id,
        ),
    )
    AdminService.set_professional_verification(
        db_session,
        actor=admin,
        profile_id=prof_unit_a.professional_profile.id,
        data=ProfessionalVerificationInput(is_verified=True),
    )
    AdminService.set_professional_verification(
        db_session,
        actor=admin,
        profile_id=prof_unit_b.professional_profile.id,
        data=ProfessionalVerificationInput(is_verified=True),
    )
    TriageService.ensure_demo_rules(db_session, demo_academic_mode=True)
    return admin, unit_a, unit_b, pat_a, pat_b, prof_unit_a, prof_unit_b, prof_unverified


def test_ct_tri_01_deterministic_engine_and_four_step_wizard_flow(client, db_session):
    """CT-TRI-01: Mesmas respostas produzem classificação idêntica; wizard 4 etapas preserva estado ao recuar."""
    _, unit_a, _, pat_a, _, _, _, _ = _seed_triage_actors(db_session)

    rules = [RuleSnapshot(**{**item, "id": idx + 1}) for idx, item in enumerate(DEMO_TRIAGE_RULES_SEED)]
    answers = [
        TriageAnswerDTO(2, "RED_FLAG_DEMO_01", "nao", is_red_flag_answer=True),
        TriageAnswerDTO(2, "RED_FLAG_DEMO_02", "nao", is_red_flag_answer=True),
        TriageAnswerDTO(
            3,
            "SINTOMA_DEMO_01",
            "sim",
            duration_category="1_A_3_DIAS",
            intensity_level="INTENSO",
        ),
    ]
    eval_1 = TriageEngine.evaluate(
        chief_complaint="QUEIXA_DEMO_GERAL",
        answers=answers,
        rules=rules,
        demo_academic_mode=True,
    )
    eval_2 = TriageEngine.evaluate(
        chief_complaint="QUEIXA_DEMO_GERAL",
        answers=answers,
        rules=rules,
        demo_academic_mode=True,
    )
    assert eval_1 == eval_2
    assert eval_1.classified is True
    assert eval_1.priority_level == "ALTA"
    assert eval_1.rule_snapshot_version == "DEMO-MAT-ALTA-01@v1:DEMO_ACADEMICO"

    _login(client, pat_a.phone, "SenhaForte#2026")
    step1_page = client.get("/triage/new")
    assert step1_page.status_code == 200
    assert "no-store" in step1_page.headers.get("cache-control", "")
    csrf = _extract_csrf_token(step1_page.text)
    op_id = _extract_client_op_id(step1_page.text)

    step2_page = client.post(
        "/triage/new",
        data={
            "csrf_token": csrf,
            "current_step": "1",
            "nav_action": "next",
            "client_operation_id": op_id,
            "chief_complaint": "QUEIXA_DEMO_FEBRIL",
            "health_unit_id": str(unit_a.id),
        },
    )
    assert step2_page.status_code == 200
    assert "Etapa 2" in step2_page.text

    step3_page = client.post(
        "/triage/new",
        data={
            "csrf_token": csrf,
            "current_step": "2",
            "nav_action": "next",
            "client_operation_id": op_id,
            "chief_complaint": "QUEIXA_DEMO_FEBRIL",
            "health_unit_id": str(unit_a.id),
            "rf_RED_FLAG_DEMO_01": "nao",
            "rf_RED_FLAG_DEMO_02": "nao",
        },
    )
    assert step3_page.status_code == 200
    assert "Etapa 3" in step3_page.text

    step4_page = client.post(
        "/triage/new",
        data={
            "csrf_token": csrf,
            "current_step": "3",
            "nav_action": "next",
            "client_operation_id": op_id,
            "chief_complaint": "QUEIXA_DEMO_FEBRIL",
            "health_unit_id": str(unit_a.id),
            "rf_RED_FLAG_DEMO_01": "nao",
            "rf_RED_FLAG_DEMO_02": "nao",
            "selected_symptoms": ["SINTOMA_DEMO_01"],
            "duration_category": "MENOS_24H",
            "intensity_level": "LIGEIRO",
        },
    )
    assert step4_page.status_code == 200
    assert "Etapa 4" in step4_page.text

    back_to_3 = client.post(
        "/triage/new",
        data={
            "csrf_token": csrf,
            "current_step": "4",
            "nav_action": "back",
            "client_operation_id": op_id,
            "chief_complaint": "QUEIXA_DEMO_FEBRIL",
            "health_unit_id": str(unit_a.id),
            "rf_RED_FLAG_DEMO_01": "nao",
            "rf_RED_FLAG_DEMO_02": "nao",
            "selected_symptoms": ["SINTOMA_DEMO_01"],
            "duration_category": "MENOS_24H",
            "intensity_level": "LIGEIRO",
        },
    )
    assert back_to_3.status_code == 200
    assert "Etapa 3" in back_to_3.text
    assert 'value="SINTOMA_DEMO_01"' in back_to_3.text

    submit_res = client.post(
        "/triage/new",
        data={
            "csrf_token": csrf,
            "current_step": "4",
            "nav_action": "submit",
            "client_operation_id": op_id,
            "chief_complaint": "QUEIXA_DEMO_FEBRIL",
            "health_unit_id": str(unit_a.id),
            "rf_RED_FLAG_DEMO_01": "nao",
            "rf_RED_FLAG_DEMO_02": "nao",
            "selected_symptoms": ["SINTOMA_DEMO_01"],
            "duration_category": "MENOS_24H",
            "intensity_level": "LIGEIRO",
        },
        follow_redirects=False,
    )
    assert submit_res.status_code == 303
    result_url = submit_res.headers["location"]
    assert re.match(r"^/triage/\d+/result$", result_url)

    # Reenvio duplicado com o mesmo client_operation_id não cria nova sessão
    dup_res = client.post(
        "/triage/new",
        data={
            "csrf_token": csrf,
            "current_step": "4",
            "nav_action": "submit",
            "client_operation_id": op_id,
            "chief_complaint": "QUEIXA_DEMO_FEBRIL",
            "health_unit_id": str(unit_a.id),
            "rf_RED_FLAG_DEMO_01": "nao",
            "rf_RED_FLAG_DEMO_02": "nao",
            "selected_symptoms": ["SINTOMA_DEMO_01"],
            "duration_category": "MENOS_24H",
            "intensity_level": "LIGEIRO",
        },
        follow_redirects=False,
    )
    assert dup_res.status_code == 303
    assert dup_res.headers["location"] == result_url
    assert db_session.query(TriageSession).count() == 1


def test_ct_tri_02_red_flag_interrupts_secondary_steps_and_forces_urgente(client, db_session):
    """CT-TRI-02: Sinal de perigo na Etapa 2 interrompe Etapa 3 e devolve URGENTE."""
    _, unit_a, _, pat_a, _, _, _, _ = _seed_triage_actors(db_session)
    _login(client, pat_a.phone, "SenhaForte#2026")

    page = client.get("/triage/new")
    csrf = _extract_csrf_token(page.text)
    op_id = _extract_client_op_id(page.text)

    res = client.post(
        "/triage/new",
        data={
            "csrf_token": csrf,
            "current_step": "2",
            "nav_action": "next",
            "client_operation_id": op_id,
            "chief_complaint": "QUEIXA_DEMO_RESPIRATORIA",
            "health_unit_id": str(unit_a.id),
            "rf_RED_FLAG_DEMO_01": "sim",
            "rf_RED_FLAG_DEMO_02": "nao",
        },
        follow_redirects=False,
    )
    assert res.status_code == 303
    result_page = client.get(res.headers["location"])
    assert result_page.status_code == 200
    assert "Prioridade URGENTE" in result_page.text
    assert "Sinal de Perigo Detectado" in result_page.text
    assert "Pedir teleconsulta com esta triagem" not in result_page.text

    saved_result = db_session.query(TriageResult).one()
    assert saved_result.priority_level == "URGENTE"
    assert saved_result.has_red_flags is True


def test_ct_tri_03_result_shows_non_diagnostic_disclaimer_and_rule_snapshot(client, db_session):
    """CT-TRI-03: Resultado exibe aviso obrigatório, modo académico e rule_snapshot_version."""
    _, unit_a, _, pat_a, _, _, _, _ = _seed_triage_actors(db_session)
    session_obj, _ = TriageService.submit_triage(
        db_session,
        actor=pat_a,
        data=TriageSubmissionInput(
            client_operation_id=str(uuid.uuid4()),
            chief_complaint="QUEIXA_DEMO_GERAL",
            health_unit_id=unit_a.id,
            red_flag_answers={"RED_FLAG_DEMO_01": "nao", "RED_FLAG_DEMO_02": "nao"},
            selected_symptoms=["SINTOMA_DEMO_01"],
            duration_category="1_A_3_DIAS",
            intensity_level="MODERADO",
        ),
    )

    _login(client, pat_a.phone, "SenhaForte#2026")
    res = client.get(f"/triage/{session_obj.id}/result")
    assert res.status_code == 200
    assert NON_DIAGNOSTIC_DISCLAIMER_PT in res.text
    assert "DEMO-MAT-MEDIA-01@v1:DEMO_ACADEMICO" in res.text
    assert "Demonstração Académica" in res.text
    assert session_obj.result.non_diagnostic_disclaimer_shown is True


def test_ct_tri_04_rule_versioning_does_not_mutate_previous_results(db_session):
    """CT-TRI-04: Nova versão da regra desactiva a anterior sem alterar resultados históricos."""
    admin, unit_a, _, pat_a, _, _, _, _ = _seed_triage_actors(db_session)

    sess_v1, _ = TriageService.submit_triage(
        db_session,
        actor=pat_a,
        data=TriageSubmissionInput(
            client_operation_id=str(uuid.uuid4()),
            chief_complaint="QUEIXA_DEMO_GERAL",
            health_unit_id=unit_a.id,
            red_flag_answers={"RED_FLAG_DEMO_01": "nao", "RED_FLAG_DEMO_02": "nao"},
            selected_symptoms=["SINTOMA_DEMO_01"],
            duration_category="1_A_3_DIAS",
            intensity_level="MODERADO",
        ),
    )
    assert sess_v1.result.priority_level == "MEDIA"
    assert sess_v1.result.rule_snapshot_version == "DEMO-MAT-MEDIA-01@v1:DEMO_ACADEMICO"

    v2_rule = TriageService.create_rule_version(
        db_session,
        actor=admin,
        data=TriageRuleVersionInput(
            code="DEMO-MAT-MEDIA-01",
            name="[DEMO ACADÉMICA] Regra v2 Promovida",
            rule_type="SYMPTOM_MATRIX",
            condition_json=json.dumps(
                {"requires_red_flags": False, "intensity_in": ["MODERADO"], "min_symptoms": 1}
            ),
            priority_level="ALTA",
            guidance_template_pt="[DEMONSTRAÇÃO ACADÉMICA] Orientação actualizada na versão 2 da regra.",
            validation_status="DEMO_ACADEMICO",
            is_active=True,
        ),
    )
    assert v2_rule.version == 2
    old_v1 = TriageRepository.get_rule_by_code_version(db_session, "DEMO-MAT-MEDIA-01", 1)
    assert old_v1 is not None and old_v1.is_active is False

    sess_v2, _ = TriageService.submit_triage(
        db_session,
        actor=pat_a,
        data=TriageSubmissionInput(
            client_operation_id=str(uuid.uuid4()),
            chief_complaint="QUEIXA_DEMO_GERAL",
            health_unit_id=unit_a.id,
            red_flag_answers={"RED_FLAG_DEMO_01": "nao", "RED_FLAG_DEMO_02": "nao"},
            selected_symptoms=["SINTOMA_DEMO_01"],
            duration_category="1_A_3_DIAS",
            intensity_level="MODERADO",
        ),
    )
    assert sess_v2.result.priority_level == "ALTA"
    assert sess_v2.result.rule_snapshot_version == "DEMO-MAT-MEDIA-01@v2:DEMO_ACADEMICO"

    db_session.expire_all()
    reloaded_v1 = TriageRepository.get_session_by_id(db_session, sess_v1.id)
    assert reloaded_v1.result.priority_level == "MEDIA"
    assert reloaded_v1.result.rule_snapshot_version == "DEMO-MAT-MEDIA-01@v1:DEMO_ACADEMICO"


def test_ct_tri_05_professional_review_and_override_preserve_automatic_priority(client, db_session):
    """CT-TRI-05: Profissional autorizado revê triagem, regista override e preserva priority_level original."""
    _, unit_a, _, pat_a, _, prof_unit_a, _, _ = _seed_triage_actors(db_session)

    sess_low, _ = TriageService.submit_triage(
        db_session,
        actor=pat_a,
        data=TriageSubmissionInput(
            client_operation_id=str(uuid.uuid4()),
            chief_complaint="QUEIXA_DEMO_GERAL",
            health_unit_id=unit_a.id,
            red_flag_answers={"RED_FLAG_DEMO_01": "nao", "RED_FLAG_DEMO_02": "nao"},
            selected_symptoms=["SINTOMA_DEMO_01"],
            duration_category="MENOS_24H",
            intensity_level="LIGEIRO",
        ),
    )
    sess_urgent, _ = TriageService.submit_triage(
        db_session,
        actor=pat_a,
        data=TriageSubmissionInput(
            client_operation_id=str(uuid.uuid4()),
            chief_complaint="QUEIXA_DEMO_RESPIRATORIA",
            health_unit_id=unit_a.id,
            red_flag_answers={"RED_FLAG_DEMO_01": "sim", "RED_FLAG_DEMO_02": "nao"},
        ),
    )

    _login(client, prof_unit_a.phone, "SenhaForte#2026")
    queue_page = client.get("/professional/triages")
    assert queue_page.status_code == 200
    assert queue_page.text.index(f"#{sess_urgent.id}") < queue_page.text.index(f"#{sess_low.id}")

    detail_page = client.get(f"/professional/triages/{sess_low.id}")
    assert detail_page.status_code == 200
    csrf = _extract_csrf_token(detail_page.text)

    res_review = client.post(
        f"/professional/triages/{sess_low.id}",
        data={
            "csrf_token": csrf,
            "professional_priority_override": "MEDIA",
            "professional_notes": "Avaliação profissional demonstrativa: acompanhar em teleconsulta.",
        },
        follow_redirects=False,
    )
    assert res_review.status_code == 303

    db_session.expire_all()
    reloaded = TriageRepository.get_session_by_id(db_session, sess_low.id)
    assert reloaded.status == "REVIEWED"
    assert reloaded.result.priority_level == "BAIXA"
    assert reloaded.result.professional_priority_override == "MEDIA"
    assert reloaded.result.reviewed_by_professional_id == prof_unit_a.professional_profile.id
    assert reloaded.result.reviewed_at is not None

    _login(client, pat_a.phone, "SenhaForte#2026")
    hist = client.get("/triage/history")
    assert "Avaliada por profissional" in hist.text
    res_view = client.get(f"/triage/{sess_low.id}/result")
    assert "Avaliada por profissional" in res_view.text
    assert "Avaliação profissional demonstrativa" in res_view.text


def test_ct_tri_06_rejects_incomplete_and_out_of_scale_submissions(client, db_session):
    """CT-TRI-06: Valores fora de escala ou incompletos são bloqueados com HTTP 400 e mensagem clara."""
    _, unit_a, _, pat_a, _, _, _, _ = _seed_triage_actors(db_session)
    _login(client, pat_a.phone, "SenhaForte#2026")

    page = client.get("/triage/new")
    csrf = _extract_csrf_token(page.text)
    op_id = _extract_client_op_id(page.text)

    bad_step1 = client.post(
        "/triage/new",
        data={
            "csrf_token": csrf,
            "current_step": "1",
            "nav_action": "next",
            "client_operation_id": op_id,
            "chief_complaint": "QUEIXA_INEXISTENTE",
        },
    )
    assert bad_step1.status_code == 400
    assert "queixa principal válida" in bad_step1.text.lower()

    bad_step2 = client.post(
        "/triage/new",
        data={
            "csrf_token": csrf,
            "current_step": "2",
            "nav_action": "next",
            "client_operation_id": op_id,
            "chief_complaint": "QUEIXA_DEMO_GERAL",
            "rf_RED_FLAG_DEMO_01": "nao",
        },
    )
    assert bad_step2.status_code == 400
    assert "sinais de perigo" in bad_step2.text.lower()

    bad_step3 = client.post(
        "/triage/new",
        data={
            "csrf_token": csrf,
            "current_step": "3",
            "nav_action": "next",
            "client_operation_id": op_id,
            "chief_complaint": "QUEIXA_DEMO_GERAL",
            "rf_RED_FLAG_DEMO_01": "nao",
            "rf_RED_FLAG_DEMO_02": "nao",
            "selected_symptoms": ["SINTOMA_DEMO_01"],
            "duration_category": "MENOS_24H",
            "intensity_level": "EXTREMO_INVALIDO",
        },
    )
    assert bad_step3.status_code == 400
    assert "intensidade válida" in bad_step3.text.lower()
    assert db_session.query(TriageSession).count() == 0


def test_demo_academic_guardrail_and_unclassified_safe_state(db_session):
    """Fase 2 & 3: Com demo_academic_mode=False sem regras validadas, nunca atribui BAIXA (gera UNCLASSIFIED)."""
    _, unit_a, _, pat_a, _, _, _, _ = _seed_triage_actors(db_session)

    session_obj, eval_out = TriageService.submit_triage(
        db_session,
        actor=pat_a,
        data=TriageSubmissionInput(
            client_operation_id=str(uuid.uuid4()),
            chief_complaint="QUEIXA_DEMO_GERAL",
            health_unit_id=unit_a.id,
            red_flag_answers={"RED_FLAG_DEMO_01": "nao", "RED_FLAG_DEMO_02": "nao"},
            selected_symptoms=["SINTOMA_DEMO_01"],
            duration_category="MENOS_24H",
            intensity_level="LIGEIRO",
        ),
        demo_academic_mode=False,
    )

    assert eval_out.classified is False
    assert eval_out.priority_level is None
    assert eval_out.unclassified_reason == "NO_VALIDATED_RULES_IN_OPERATIONAL_MODE"
    assert session_obj.status == "UNCLASSIFIED"
    assert session_obj.result is None


def test_triage_security_isolation_idor_rbac_and_csrf(client, db_session):
    """Valida isolamento Paciente A vs B, bloqueio de profissional não verificado, outra unidade, Admin e CSRF."""
    admin, unit_a, _, pat_a, pat_b, prof_unit_a, prof_unit_b, prof_unverified = _seed_triage_actors(
        db_session
    )
    sess_a, _ = TriageService.submit_triage(
        db_session,
        actor=pat_a,
        data=TriageSubmissionInput(
            client_operation_id=str(uuid.uuid4()),
            chief_complaint="QUEIXA_DEMO_GERAL",
            health_unit_id=unit_a.id,
            red_flag_answers={"RED_FLAG_DEMO_01": "nao", "RED_FLAG_DEMO_02": "nao"},
            selected_symptoms=["SINTOMA_DEMO_01"],
            duration_category="MENOS_24H",
            intensity_level="LIGEIRO",
        ),
    )

    # 1. Paciente B não pode ver a triagem do Paciente A (403 + AuditLog)
    _login(client, pat_b.phone, "SenhaForte#2026")
    assert client.get(f"/triage/{sess_a.id}/result").status_code == 403
    assert client.get(f"/professional/triages/{sess_a.id}").status_code == 403

    # 2. Paciente A não pode alterar a própria avaliação profissional (403) + CSRF em /triage/new
    _login(client, pat_a.phone, "SenhaForte#2026")
    assert client.get(f"/professional/triages/{sess_a.id}").status_code == 403
    assert client.post("/triage/new", data={"current_step": "1", "chief_complaint": "QUEIXA_DEMO_GERAL"}).status_code == 403

    # 3. Profissional NÃO verificado bloqueado (403)
    _login(client, prof_unverified.phone, "SenhaForte#2026")
    assert client.get("/professional/triages").status_code == 403
    assert client.get(f"/professional/triages/{sess_a.id}").status_code == 403

    # 4. Profissional verificado da Unidade B não vê nem acede à triagem da Unidade A (403)
    _login(client, prof_unit_b.phone, "SenhaForte#2026")
    queue_b = client.get("/professional/triages")
    assert queue_b.status_code == 200
    assert f"#{sess_a.id}" not in queue_b.text
    assert client.get(f"/professional/triages/{sess_a.id}").status_code == 403

    # 5. Administrador não acede a conteúdo clínico individual de triagens (403)
    _login(client, admin.phone, "AdminForte#2026")
    assert client.get(f"/triage/{sess_a.id}/result").status_code == 403
    assert client.get(f"/professional/triages/{sess_a.id}").status_code == 403

    # 6. Profissional autorizado sem CSRF em POST /professional/triages/{id} recebe 403
    _login(client, prof_unit_a.phone, "SenhaForte#2026")
    assert (
        client.post(
            f"/professional/triages/{sess_a.id}",
            data={"professional_notes": "Sem CSRF"},
        ).status_code
        == 403
    )

    denied_logs = db_session.query(AuditLog).filter_by(action="TRIAGE_ACCESS_DENIED", outcome="DENIED").all()
    assert len(denied_logs) >= 2


def test_triage_transactional_rollback_on_mid_failure(db_session, monkeypatch):
    """Falha intermédia ao persistir TriageResult executa rollback completo (zero sessão/respostas órfãs)."""
    _, unit_a, _, pat_a, _, _, _, _ = _seed_triage_actors(db_session)

    def _boom(_db, _result):
        raise RuntimeError("Falha simulada ao gravar TriageResult")

    monkeypatch.setattr(TriageRepository, "create_result", _boom)

    with pytest.raises(RuntimeError, match="Falha simulada"):
        TriageService.submit_triage(
            db_session,
            actor=pat_a,
            data=TriageSubmissionInput(
                client_operation_id=str(uuid.uuid4()),
                chief_complaint="QUEIXA_DEMO_GERAL",
                health_unit_id=unit_a.id,
                red_flag_answers={"RED_FLAG_DEMO_01": "nao", "RED_FLAG_DEMO_02": "nao"},
                selected_symptoms=["SINTOMA_DEMO_01"],
                duration_category="MENOS_24H",
                intensity_level="LIGEIRO",
            ),
        )

    assert db_session.query(TriageSession).count() == 0
    assert db_session.query(TriageAnswer).count() == 0
    assert db_session.query(TriageResult).count() == 0
