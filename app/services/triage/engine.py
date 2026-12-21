"""Motor Determinístico de Triagem de Sintomas (TriageEngine — CP04 / ADR-004).

Totalmente independente da camada HTTP/FastAPI e determinístico:
as mesmas respostas + o mesmo conjunto versionado de regras produzem sempre o mesmo resultado.
Nunca emite diagnósticos médicos, nunca prescreve terapêutica e nunca atribui BAIXA
arbitrariamente na ausência de regra elegível.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any, Iterable

NON_DIAGNOSTIC_DISCLAIMER_PT = (
    "Este resultado é uma demonstração académica de classificação automatizada e não "
    "constitui diagnóstico médico nem substitui uma avaliação por um profissional de saúde."
)

PRIORITY_RANK: dict[str, int] = {
    "URGENTE": 1,
    "ALTA": 2,
    "MEDIA": 3,
    "BAIXA": 4,
}

RULE_TYPE_RANK: dict[str, int] = {
    "RED_FLAG": 1,
    "SYMPTOM_MATRIX": 2,
    "SCORE_THRESHOLD": 3,
}

INTENSITY_SCORE: dict[str, int] = {
    "LIGEIRO": 1,
    "MODERADO": 2,
    "INTENSO": 3,
}

DURATION_SCORE: dict[str, int] = {
    "MENOS_24H": 1,
    "1_A_3_DIAS": 2,
    "MAIS_3_DIAS": 3,
}

AFFIRMATIVE_VALUES = {"sim", "true", "yes", "1"}


@dataclass(frozen=True)
class TriageAnswerDTO:
    """Representação estruturada de uma resposta submetida para avaliação."""

    step_number: int
    question_code: str
    answer_value: str
    duration_category: str | None = None
    intensity_level: str | None = None
    is_red_flag_answer: bool = False


@dataclass(frozen=True)
class RuleSnapshot:
    """Instantâneo imutável de uma regra versionada de triagem."""

    id: int | None
    code: str
    version: int
    name: str
    rule_type: str
    condition_json: str
    priority_level: str
    guidance_template_pt: str
    validation_status: str
    is_active: bool = True

    @property
    def snapshot_version(self) -> str:
        return f"{self.code}@v{self.version}:{self.validation_status}"

    @classmethod
    def from_orm_rule(cls, rule: Any) -> "RuleSnapshot":
        return cls(
            id=getattr(rule, "id", None),
            code=str(rule.code),
            version=int(rule.version),
            name=str(rule.name),
            rule_type=str(rule.rule_type),
            condition_json=str(rule.condition_json),
            priority_level=str(rule.priority_level),
            guidance_template_pt=str(rule.guidance_template_pt),
            validation_status=str(rule.validation_status),
            is_active=bool(rule.is_active),
        )


@dataclass(frozen=True)
class TriageEvaluationOutput:
    """Saída determinística e auditável do TriageEngine."""

    classified: bool
    priority_level: str | None
    has_red_flags: bool
    matched_rule_id: int | None
    matched_rule_code: str | None
    matched_rule_version: int | None
    rule_snapshot_version: str | None
    guidance_text: str
    technical_explanation: str
    is_demo_academic: bool
    contributing_rules: list[str] = field(default_factory=list)
    triggered_red_flags: list[str] = field(default_factory=list)
    deterministic_score: int = 0
    unclassified_reason: str | None = None


class TriageEngine:
    """Avaliador determinístico de regras de triagem configuráveis e versionadas."""

    @staticmethod
    def filter_eligible_rules(
        rules: Iterable[RuleSnapshot],
        *,
        demo_academic_mode: bool,
    ) -> list[RuleSnapshot]:
        """Filtra regras activas respeitando estritamente a política DEMO_ACADEMICO (Fase 3)."""
        eligible: list[RuleSnapshot] = []
        for rule in rules:
            if not rule.is_active:
                continue
            if rule.validation_status == "VALIDADO_CLINICAMENTE":
                eligible.append(rule)
            elif demo_academic_mode and rule.validation_status == "DEMO_ACADEMICO":
                eligible.append(rule)
        eligible.sort(
            key=lambda r: (
                RULE_TYPE_RANK.get(r.rule_type, 99),
                PRIORITY_RANK.get(r.priority_level, 99),
                r.code,
                -r.version,
            )
        )
        return eligible

    @staticmethod
    def _extract_features(
        chief_complaint: str,
        answers: Iterable[TriageAnswerDTO],
    ) -> dict[str, Any]:
        triggered_red_flags: list[str] = []
        selected_symptoms: list[str] = []
        durations: list[str] = []
        intensities: list[str] = []

        for ans in answers:
            val_lower = ans.answer_value.strip().lower()
            if ans.is_red_flag_answer and val_lower in AFFIRMATIVE_VALUES:
                triggered_red_flags.append(ans.question_code)
            elif ans.step_number == 3 and val_lower in AFFIRMATIVE_VALUES:
                selected_symptoms.append(ans.question_code)
                if ans.duration_category:
                    durations.append(ans.duration_category)
                if ans.intensity_level:
                    intensities.append(ans.intensity_level)

        triggered_red_flags.sort()
        selected_symptoms.sort()

        max_intensity_score = max((INTENSITY_SCORE.get(i, 0) for i in intensities), default=0)
        max_duration_score = max((DURATION_SCORE.get(d, 0) for d in durations), default=0)
        deterministic_score = (
            len(selected_symptoms) + max_intensity_score + max_duration_score
            if selected_symptoms
            else 0
        )

        return {
            "chief_complaint": chief_complaint.strip(),
            "triggered_red_flags": triggered_red_flags,
            "selected_symptoms": selected_symptoms,
            "durations": set(durations),
            "intensities": set(intensities),
            "deterministic_score": deterministic_score,
        }

    @staticmethod
    def _matches_rule(rule: RuleSnapshot, features: dict[str, Any]) -> bool:
        try:
            cond = json.loads(rule.condition_json)
        except (ValueError, TypeError):
            return False
        if not isinstance(cond, dict):
            return False

        allowed_complaints = cond.get("chief_complaints")
        if allowed_complaints and features["chief_complaint"] not in allowed_complaints:
            return False

        red_flags: list[str] = features["triggered_red_flags"]

        if rule.rule_type == "RED_FLAG":
            expected_flags = cond.get("any_red_flags")
            if expected_flags == "*":
                return len(red_flags) > 0
            if isinstance(expected_flags, list) and expected_flags:
                return any(code in red_flags for code in expected_flags)
            return False

        if cond.get("requires_red_flags") is False and red_flags:
            return False
        if cond.get("requires_red_flags") is True and not red_flags:
            return False

        selected_symptoms: list[str] = features["selected_symptoms"]
        if not selected_symptoms:
            return False

        min_symptoms = int(cond.get("min_symptoms", 1))
        if len(selected_symptoms) < min_symptoms:
            return False

        required_symptoms = cond.get("required_symptoms")
        if isinstance(required_symptoms, list):
            if not all(code in selected_symptoms for code in required_symptoms):
                return False

        any_symptoms = cond.get("any_symptoms")
        if isinstance(any_symptoms, list) and any_symptoms:
            if not any(code in selected_symptoms for code in any_symptoms):
                return False

        intensity_in = cond.get("intensity_in")
        if isinstance(intensity_in, list) and intensity_in:
            if not any(i in intensity_in for i in features["intensities"]):
                return False

        duration_in = cond.get("duration_in")
        if isinstance(duration_in, list) and duration_in:
            if not any(d in duration_in for d in features["durations"]):
                return False

        if rule.rule_type == "SCORE_THRESHOLD":
            score = int(features["deterministic_score"])
            min_score = cond.get("min_score")
            max_score = cond.get("max_score")
            if min_score is not None and score < int(min_score):
                return False
            if max_score is not None and score > int(max_score):
                return False

        return True

    @classmethod
    def evaluate(
        cls,
        *,
        chief_complaint: str,
        answers: Iterable[TriageAnswerDTO],
        rules: Iterable[RuleSnapshot],
        demo_academic_mode: bool = True,
    ) -> TriageEvaluationOutput:
        """Executa avaliação determinística respeitando precedência de sinais de perigo e modo académico."""
        eligible_rules = cls.filter_eligible_rules(rules, demo_academic_mode=demo_academic_mode)
        features = cls._extract_features(chief_complaint, answers)
        triggered_red_flags: list[str] = features["triggered_red_flags"]
        score: int = features["deterministic_score"]

        if not eligible_rules:
            reason = (
                "NO_VALIDATED_RULES_IN_OPERATIONAL_MODE"
                if not demo_academic_mode
                else "NO_ACTIVE_RULES"
            )
            return TriageEvaluationOutput(
                classified=False,
                priority_level=None,
                has_red_flags=bool(triggered_red_flags),
                matched_rule_id=None,
                matched_rule_code=None,
                matched_rule_version=None,
                rule_snapshot_version=None,
                guidance_text=(
                    "Não foi possível concluir a classificação automática porque não existem "
                    "regras elegíveis activas para o modo actual. Nenhuma prioridade foi atribuída "
                    "arbitrariamente. Procure avaliação directa por um profissional de saúde."
                ),
                technical_explanation=(
                    f"Avaliação não concluída ({reason}): 0 regras elegíveis "
                    f"(demo_academic_mode={demo_academic_mode})."
                ),
                is_demo_academic=demo_academic_mode,
                contributing_rules=[],
                triggered_red_flags=triggered_red_flags,
                deterministic_score=score,
                unclassified_reason=reason,
            )

        # 1. Precedência absoluta de sinais de perigo (RED_FLAG -> URGENTE)
        red_flag_matches = [
            rule
            for rule in eligible_rules
            if rule.rule_type == "RED_FLAG" and cls._matches_rule(rule, features)
        ]

        if red_flag_matches:
            primary_rule = red_flag_matches[0]
            contributing = [r.snapshot_version for r in red_flag_matches]
            explanation = (
                f"Precedência de sinal de perigo aplicada: regra {primary_rule.snapshot_version} "
                f"activada pelos sinais {', '.join(triggered_red_flags)}."
            )
            return TriageEvaluationOutput(
                classified=True,
                priority_level="URGENTE",
                has_red_flags=True,
                matched_rule_id=primary_rule.id,
                matched_rule_code=primary_rule.code,
                matched_rule_version=primary_rule.version,
                rule_snapshot_version=primary_rule.snapshot_version,
                guidance_text=primary_rule.guidance_template_pt,
                technical_explanation=explanation,
                is_demo_academic=(primary_rule.validation_status == "DEMO_ACADEMICO"),
                contributing_rules=contributing,
                triggered_red_flags=triggered_red_flags,
                deterministic_score=score,
                unclassified_reason=None,
            )

        # 2. Avaliação de regras secundárias (SYMPTOM_MATRIX e SCORE_THRESHOLD)
        secondary_matches = [
            rule
            for rule in eligible_rules
            if rule.rule_type in {"SYMPTOM_MATRIX", "SCORE_THRESHOLD"}
            and cls._matches_rule(rule, features)
        ]

        if secondary_matches:
            secondary_matches.sort(
                key=lambda r: (
                    PRIORITY_RANK.get(r.priority_level, 99),
                    RULE_TYPE_RANK.get(r.rule_type, 99),
                    r.code,
                    -r.version,
                )
            )
            primary_rule = secondary_matches[0]
            contributing = [r.snapshot_version for r in secondary_matches]
            explanation = (
                f"Regra determinística seleccionada: {primary_rule.snapshot_version} "
                f"(prioridade {primary_rule.priority_level}, pontuação={score}, "
                f"regras contribuintes={len(contributing)})."
            )
            return TriageEvaluationOutput(
                classified=True,
                priority_level=primary_rule.priority_level,
                has_red_flags=False,
                matched_rule_id=primary_rule.id,
                matched_rule_code=primary_rule.code,
                matched_rule_version=primary_rule.version,
                rule_snapshot_version=primary_rule.snapshot_version,
                guidance_text=primary_rule.guidance_template_pt,
                technical_explanation=explanation,
                is_demo_academic=(primary_rule.validation_status == "DEMO_ACADEMICO"),
                contributing_rules=contributing,
                triggered_red_flags=[],
                deterministic_score=score,
                unclassified_reason=None,
            )

        # 3. Protecção contra classificação indevida: NUNCA atribuir BAIXA arbitrariamente
        return TriageEvaluationOutput(
            classified=False,
            priority_level=None,
            has_red_flags=bool(triggered_red_flags),
            matched_rule_id=None,
            matched_rule_code=None,
            matched_rule_version=None,
            rule_snapshot_version=None,
            guidance_text=(
                "Não foi possível enquadrar automaticamente as respostas nas regras activas. "
                "Por segurança, não foi atribuída nenhuma prioridade automática. "
                "Solicite avaliação por um profissional de saúde."
            ),
            technical_explanation=(
                f"Avaliação não concluída (NO_MATCHING_RULE): nenhuma das {len(eligible_rules)} "
                f"regras elegíveis correspondeu às respostas (pontuação={score})."
            ),
            is_demo_academic=demo_academic_mode,
            contributing_rules=[],
            triggered_red_flags=triggered_red_flags,
            deterministic_score=score,
            unclassified_reason="NO_MATCHING_RULE",
        )
