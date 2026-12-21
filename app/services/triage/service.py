"""Serviço de domínio do Módulo A — Triagem de Sintomas (CP04).

Orquestra:
- Sementeira controlada de regras sintéticas DEMO_ACADEMICO (apenas quando demo_academic_mode=True).
- Versionamento imutável de regras sem mutar resultados anteriores (CT-TRI-04).
- Submissão transaccional atómica com idempotência por client_operation_id.
- Controlo rigoroso de autorização (Paciente titular vs. Profissional verificado na mesma unidade).
- Revisão profissional preservando a classificação automática original (CT-TRI-05).

Pontos de integração reservados para checkpoints futuros (NÃO implementados no CP04):
- CP05: Associação opcional de TriageSession a Appointment e expansão de relação assistencial.
- CP07: Publicação de evento desidentificado TRIAGEM para EpidemiologyService.
- CP08: Sincronização via SyncService usando client_operation_id e sync_origin='OFFLINE_SYNC'.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.base import utc_now
from app.models.triage import TriageAnswer, TriageResult, TriageRule, TriageSession
from app.models.user import User
from app.repositories.health_unit_repository import HealthUnitRepository
from app.repositories.triage_repository import TriageRepository
from app.schemas.triage import (
    TriageProfessionalReviewInput,
    TriageRuleVersionInput,
    TriageSubmissionInput,
)
from app.services.audit_service import AuditService
from app.services.exceptions import (
    ConflictDomainError,
    NotFoundDomainError,
    PermissionDomainError,
    ValidationDomainError,
)
from app.services.triage.catalog import DEMO_TRIAGE_RULES_SEED
from app.services.triage.engine import (
    RuleSnapshot,
    TriageAnswerDTO,
    TriageEngine,
    TriageEvaluationOutput,
)


class TriageService:
    """Casos de uso do Módulo A — Triagem de Sintomas."""

    @staticmethod
    def ensure_demo_rules(
        db: Session,
        *,
        demo_academic_mode: bool | None = None,
    ) -> int:
        """Garante a existência das regras DEMO_ACADEMICO apenas quando o modo académico está activo."""
        effective_demo = (
            settings.demo_academic_mode if demo_academic_mode is None else demo_academic_mode
        )
        if not effective_demo:
            return 0

        existing_any = TriageRepository.list_all_rules(db)
        if existing_any:
            return 0

        created = 0
        for item in DEMO_TRIAGE_RULES_SEED:
            rule = TriageRule(**item)
            TriageRepository.create_rule(db, rule)
            created += 1
        db.commit()
        return created

    @staticmethod
    def create_rule_version(
        db: Session,
        *,
        actor: User,
        data: TriageRuleVersionInput,
        ip_address: str | None = None,
    ) -> TriageRule:
        """Cria nova versão imutável de uma regra preservando integralmente versões anteriores (CT-TRI-04)."""
        if actor.role != "ADMIN" or not actor.is_active:
            raise PermissionDomainError("Apenas administradores activos podem versionar regras.")

        try:
            latest_version = TriageRepository.get_latest_version_number(db, data.code)
            next_version = latest_version + 1

            if data.is_active:
                TriageRepository.deactivate_rule_code(db, data.code)

            new_rule = TriageRule(
                code=data.code,
                version=next_version,
                name=data.name,
                rule_type=data.rule_type,
                condition_json=data.condition_json,
                priority_level=data.priority_level,
                guidance_template_pt=data.guidance_template_pt,
                validation_status=data.validation_status,
                is_active=data.is_active,
                created_by_user_id=actor.id,
            )
            TriageRepository.create_rule(db, new_rule)

            AuditService.record_event(
                db,
                action="TRIAGE_RULE_VERSION_CREATED",
                entity_type="TriageRule",
                entity_id=new_rule.id,
                outcome="SUCCESS",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={
                    "code": new_rule.code,
                    "version": new_rule.version,
                    "validation_status": new_rule.validation_status,
                    "is_active": new_rule.is_active,
                },
                ip_address=ip_address,
            )
            db.commit()
            db.refresh(new_rule)
            return new_rule
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def has_eligible_rules(
        db: Session,
        *,
        demo_academic_mode: bool | None = None,
    ) -> bool:
        effective_demo = (
            settings.demo_academic_mode if demo_academic_mode is None else demo_academic_mode
        )
        active_rules = [
            RuleSnapshot.from_orm_rule(rule) for rule in TriageRepository.list_active_rules(db)
        ]
        return len(
            TriageEngine.filter_eligible_rules(active_rules, demo_academic_mode=effective_demo)
        ) > 0

    @staticmethod
    def check_red_flags_step(
        db: Session,
        *,
        chief_complaint: str,
        red_flag_answers: dict[str, str],
        demo_academic_mode: bool | None = None,
    ) -> TriageEvaluationOutput:
        """Avalia no servidor se a Etapa 2 activou alguma regra de sinal de perigo."""
        effective_demo = (
            settings.demo_academic_mode if demo_academic_mode is None else demo_academic_mode
        )
        answer_dtos = [
            TriageAnswerDTO(
                step_number=2,
                question_code=code,
                answer_value=val,
                is_red_flag_answer=True,
            )
            for code, val in sorted(red_flag_answers.items())
        ]
        rule_snapshots = [
            RuleSnapshot.from_orm_rule(rule) for rule in TriageRepository.list_active_rules(db)
        ]
        return TriageEngine.evaluate(
            chief_complaint=chief_complaint,
            answers=answer_dtos,
            rules=rule_snapshots,
            demo_academic_mode=effective_demo,
        )

    @staticmethod
    def submit_triage(
        db: Session,
        *,
        actor: User,
        data: TriageSubmissionInput,
        ip_address: str | None = None,
        demo_academic_mode: bool | None = None,
    ) -> tuple[TriageSession, TriageEvaluationOutput]:
        """Persiste sessão, respostas, resultado determinístico e auditoria numa transacção atómica."""
        if actor.role != "PATIENT" or actor.patient_profile is None:
            raise PermissionDomainError("Apenas pacientes autenticados podem submeter triagens.")

        patient = actor.patient_profile
        effective_demo = (
            settings.demo_academic_mode if demo_academic_mode is None else demo_academic_mode
        )

        # Idempotência por client_operation_id (previne duplicação em submissões repetidas)
        existing = TriageRepository.get_session_by_client_operation_id(
            db, data.client_operation_id
        )
        if existing is not None:
            if existing.patient_id != patient.id:
                raise ConflictDomainError("Identificador de operação já utilizado por outra conta.")
            loaded = TriageRepository.get_session_by_id(db, existing.id) or existing
            eval_out = TriageService._build_evaluation_summary_from_session(
                loaded, demo_academic_mode=effective_demo
            )
            return loaded, eval_out

        resolved_unit_id = (
            data.health_unit_id
            if data.health_unit_id is not None
            else patient.default_health_unit_id
        )
        if resolved_unit_id is not None:
            unit = HealthUnitRepository.get_by_id(db, resolved_unit_id)
            if unit is None or not unit.is_active:
                raise ValidationDomainError("Unidade sanitária seleccionada inválida ou inactiva.")

        answer_dtos: list[TriageAnswerDTO] = [
            TriageAnswerDTO(
                step_number=1,
                question_code="CHIEF_COMPLAINT",
                answer_value=data.chief_complaint,
                is_red_flag_answer=False,
            )
        ]
        for code, val in sorted(data.red_flag_answers.items()):
            answer_dtos.append(
                TriageAnswerDTO(
                    step_number=2,
                    question_code=code,
                    answer_value=val,
                    is_red_flag_answer=True,
                )
            )
        for sym_code in data.selected_symptoms:
            answer_dtos.append(
                TriageAnswerDTO(
                    step_number=3,
                    question_code=sym_code,
                    answer_value="sim",
                    duration_category=data.duration_category,
                    intensity_level=data.intensity_level,
                    is_red_flag_answer=False,
                )
            )

        active_rules = [
            RuleSnapshot.from_orm_rule(rule) for rule in TriageRepository.list_active_rules(db)
        ]
        evaluation = TriageEngine.evaluate(
            chief_complaint=data.chief_complaint,
            answers=answer_dtos,
            rules=active_rules,
            demo_academic_mode=effective_demo,
        )

        now = utc_now()
        session_status = "COMPLETED" if evaluation.classified else "UNCLASSIFIED"

        try:
            session_obj = TriageSession(
                client_operation_id=data.client_operation_id,
                patient_id=patient.id,
                health_unit_id=resolved_unit_id,
                chief_complaint=data.chief_complaint,
                status=session_status,
                sync_origin=data.sync_origin,
                started_at=now,
                completed_at=now if evaluation.classified else None,
                version=1,
            )
            TriageRepository.create_session(db, session_obj)

            answer_models = [
                TriageAnswer(
                    triage_session_id=session_obj.id,
                    step_number=dto.step_number,
                    question_code=dto.question_code,
                    answer_value=dto.answer_value,
                    duration_category=dto.duration_category,
                    intensity_level=dto.intensity_level,
                    is_red_flag_answer=dto.is_red_flag_answer,
                    created_at=now,
                )
                for dto in answer_dtos
            ]
            TriageRepository.create_answers(db, answer_models)

            if evaluation.classified and evaluation.priority_level is not None:
                result_obj = TriageResult(
                    triage_session_id=session_obj.id,
                    matched_rule_id=evaluation.matched_rule_id,
                    rule_snapshot_version=evaluation.rule_snapshot_version or "UNKNOWN",
                    priority_level=evaluation.priority_level,
                    has_red_flags=evaluation.has_red_flags,
                    guidance_text=evaluation.guidance_text,
                    non_diagnostic_disclaimer_shown=True,
                )
                TriageRepository.create_result(db, result_obj)

            AuditService.record_event(
                db,
                action="TRIAGE_SUBMITTED",
                entity_type="TriageSession",
                entity_id=session_obj.id,
                outcome="SUCCESS",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={
                    "status": session_status,
                    "priority_level": evaluation.priority_level,
                    "rule_snapshot_version": evaluation.rule_snapshot_version,
                    "has_red_flags": evaluation.has_red_flags,
                    "demo_academic": evaluation.is_demo_academic,
                },
                ip_address=ip_address,
            )

            db.commit()
        except Exception:
            db.rollback()
            raise

        loaded_session = TriageRepository.get_session_by_id(db, session_obj.id) or session_obj
        return loaded_session, evaluation

    @staticmethod
    def _build_evaluation_summary_from_session(
        session_obj: TriageSession,
        *,
        demo_academic_mode: bool,
    ) -> TriageEvaluationOutput:
        triggered = sorted(
            ans.question_code
            for ans in session_obj.answers
            if ans.is_red_flag_answer and ans.answer_value.strip().lower() == "sim"
        )
        if session_obj.result is not None:
            res = session_obj.result
            return TriageEvaluationOutput(
                classified=True,
                priority_level=res.priority_level,
                has_red_flags=res.has_red_flags,
                matched_rule_id=res.matched_rule_id,
                matched_rule_code=res.matched_rule.code if res.matched_rule else None,
                matched_rule_version=res.matched_rule.version if res.matched_rule else None,
                rule_snapshot_version=res.rule_snapshot_version,
                guidance_text=res.guidance_text,
                technical_explanation=f"Resultado persistido pela regra {res.rule_snapshot_version}.",
                is_demo_academic=res.is_demo_academic,
                contributing_rules=[res.rule_snapshot_version],
                triggered_red_flags=triggered,
            )
        return TriageEvaluationOutput(
            classified=False,
            priority_level=None,
            has_red_flags=bool(triggered),
            matched_rule_id=None,
            matched_rule_code=None,
            matched_rule_version=None,
            rule_snapshot_version=None,
            guidance_text=(
                "Avaliação automática não concluída (sem regra elegível aplicada). "
                "Nenhuma prioridade clínica foi inventada."
            ),
            technical_explanation="Sessão em estado seguro UNCLASSIFIED sem TriageResult.",
            is_demo_academic=demo_academic_mode,
            triggered_red_flags=triggered,
            unclassified_reason="UNCLASSIFIED",
        )

    @staticmethod
    def is_professional_authorized_for_session(actor: User, session_obj: TriageSession) -> bool:
        """Valida relação assistencial documentada (docs/06 secção 2.2: mesma unidade sanitária).

        Ponto de extensão CP05: acrescentar verificação de Appointment associado ao paciente.
        """
        if actor.role != "PROFESSIONAL" or not actor.is_active:
            return False
        prof = actor.professional_profile
        if prof is None or not prof.is_verified:
            return False
        if session_obj.health_unit_id is None:
            return False
        return session_obj.health_unit_id == prof.health_unit_id

    @staticmethod
    def get_session_for_patient(
        db: Session,
        *,
        actor: User,
        session_id: int,
        ip_address: str | None = None,
    ) -> TriageSession:
        """Consulta protegida contra IDOR para resultado de triagem do paciente."""
        session_obj = TriageRepository.get_session_by_id(db, session_id)
        if session_obj is None:
            raise NotFoundDomainError("Sessão de triagem não encontrada.")

        is_owner = (
            actor.role == "PATIENT"
            and actor.patient_profile is not None
            and session_obj.patient_id == actor.patient_profile.id
        )
        if not is_owner:
            AuditService.record_event(
                db,
                action="TRIAGE_ACCESS_DENIED",
                entity_type="TriageSession",
                entity_id=session_id,
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError("Sem permissão para consultar esta triagem.")

        return session_obj

    @staticmethod
    def list_history_for_patient(db: Session, *, actor: User) -> list[TriageSession]:
        if actor.role != "PATIENT" or actor.patient_profile is None:
            raise PermissionDomainError("Apenas pacientes podem consultar o próprio histórico.")
        return TriageRepository.list_sessions_for_patient(db, actor.patient_profile.id)

    @staticmethod
    def list_queue_for_professional(
        db: Session,
        *,
        actor: User,
        only_pending: bool = False,
        priority_filter: str | None = None,
    ) -> list[TriageSession]:
        if actor.role != "PROFESSIONAL" or actor.professional_profile is None or not actor.professional_profile.is_verified:
            raise PermissionDomainError("Acesso restrito a profissionais de saúde verificados.")
        return TriageRepository.list_sessions_for_health_unit(
            db,
            actor.professional_profile.health_unit_id,
            only_pending=only_pending,
            priority_filter=priority_filter,
        )

    @staticmethod
    def get_session_for_professional(
        db: Session,
        *,
        actor: User,
        session_id: int,
        ip_address: str | None = None,
    ) -> TriageSession:
        session_obj = TriageRepository.get_session_by_id(db, session_id)
        if session_obj is None:
            raise NotFoundDomainError("Sessão de triagem não encontrada.")

        if not TriageService.is_professional_authorized_for_session(actor, session_obj):
            AuditService.record_event(
                db,
                action="TRIAGE_ACCESS_DENIED",
                entity_type="TriageSession",
                entity_id=session_id,
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError(
                "Sem relação assistencial autorizada para aceder a esta triagem."
            )

        return session_obj

    @staticmethod
    def review_session_by_professional(
        db: Session,
        *,
        actor: User,
        session_id: int,
        data: TriageProfessionalReviewInput,
        ip_address: str | None = None,
    ) -> TriageSession:
        """Regista avaliação profissional preservando intacta a classificação automática original (CT-TRI-05)."""
        session_obj = TriageService.get_session_for_professional(
            db,
            actor=actor,
            session_id=session_id,
            ip_address=ip_address,
        )
        if session_obj.result is None:
            raise ValidationDomainError(
                "Esta sessão encontra-se sem classificação automática (UNCLASSIFIED) e não possui "
                "resultado determinístico para revisão."
            )

        prof = actor.professional_profile
        assert prof is not None

        now = utc_now()
        result_obj = session_obj.result
        # Preserva estritamente result_obj.priority_level (nunca mutado!)
        result_obj.reviewed_by_professional_id = prof.id
        result_obj.reviewed_at = now
        result_obj.professional_priority_override = data.professional_priority_override
        result_obj.professional_notes = data.professional_notes

        session_obj.status = "REVIEWED"
        session_obj.version += 1

        AuditService.record_event(
            db,
            action="TRIAGE_REVIEWED",
            entity_type="TriageSession",
            entity_id=session_obj.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={
                "automatic_priority": result_obj.priority_level,
                "professional_override": result_obj.professional_priority_override,
                "rule_snapshot_version": result_obj.rule_snapshot_version,
            },
            ip_address=ip_address,
        )
        db.commit()
        return TriageRepository.get_session_by_id(db, session_obj.id) or session_obj
