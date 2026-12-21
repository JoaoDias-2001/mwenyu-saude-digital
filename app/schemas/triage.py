from __future__ import annotations

import json
import uuid
from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.triage import (
    TRIAGE_DURATION_CATEGORIES,
    TRIAGE_INTENSITY_LEVELS,
    TRIAGE_PRIORITIES,
    TRIAGE_RULE_TYPES,
    TRIAGE_SYNC_ORIGINS,
    TRIAGE_VALIDATION_STATUSES,
)
from app.services.triage.catalog import (
    CHIEF_COMPLAINT_CODES,
    RED_FLAG_CODES,
    SYMPTOM_CODES,
)


class TriageStep1Input(BaseModel):
    chief_complaint: str
    health_unit_id: int | None = None

    @field_validator("chief_complaint")
    @classmethod
    def validate_chief_complaint(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned not in CHIEF_COMPLAINT_CODES:
            raise ValueError("Seleccione uma queixa principal válida da lista apresentada.")
        return cleaned


class TriageStep2Input(BaseModel):
    red_flag_answers: dict[str, str]

    @field_validator("red_flag_answers")
    @classmethod
    def validate_red_flags(cls, value: dict[str, str]) -> dict[str, str]:
        normalized: dict[str, str] = {}
        for code in sorted(RED_FLAG_CODES):
            raw = value.get(code)
            if raw is None or raw.strip().lower() not in {"sim", "nao"}:
                raise ValueError(
                    "Responda 'Sim' ou 'Não' a todas as perguntas de verificação de sinais de perigo."
                )
            normalized[code] = raw.strip().lower()
        for key in value:
            if key not in RED_FLAG_CODES:
                raise ValueError("Código de sinal de perigo não reconhecido.")
        return normalized


class TriageStep3Input(BaseModel):
    selected_symptoms: list[str]
    duration_category: str
    intensity_level: str

    @field_validator("selected_symptoms")
    @classmethod
    def validate_symptoms(cls, value: list[str]) -> list[str]:
        cleaned = sorted({item.strip() for item in value if item and item.strip()})
        if not cleaned:
            raise ValueError("Seleccione pelo menos um sintoma complementar para continuar.")
        invalid = [code for code in cleaned if code not in SYMPTOM_CODES]
        if invalid:
            raise ValueError("Foi indicado um sintoma fora das opções configuradas.")
        return cleaned

    @field_validator("duration_category")
    @classmethod
    def validate_duration(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned not in TRIAGE_DURATION_CATEGORIES:
            raise ValueError("Seleccione uma duração válida dentro da escala apresentada.")
        return cleaned

    @field_validator("intensity_level")
    @classmethod
    def validate_intensity(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned not in TRIAGE_INTENSITY_LEVELS:
            raise ValueError("Seleccione uma intensidade válida (Ligeiro, Moderado ou Intenso).")
        return cleaned


class TriageSubmissionInput(BaseModel):
    """Payload completo validado para criação determinística de uma sessão de triagem."""

    client_operation_id: str
    chief_complaint: str
    health_unit_id: int | None = None
    red_flag_answers: dict[str, str]
    selected_symptoms: list[str] = Field(default_factory=list)
    duration_category: str | None = None
    intensity_level: str | None = None
    sync_origin: str = "ONLINE"

    @field_validator("client_operation_id")
    @classmethod
    def validate_uuid(cls, value: str) -> str:
        cleaned = value.strip()
        try:
            parsed = uuid.UUID(cleaned)
        except ValueError as exc:
            raise ValueError("Identificador único da operação de triagem inválido.") from exc
        return str(parsed)

    @field_validator("chief_complaint")
    @classmethod
    def validate_chief_complaint(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned not in CHIEF_COMPLAINT_CODES:
            raise ValueError("Seleccione uma queixa principal válida.")
        return cleaned

    @field_validator("red_flag_answers")
    @classmethod
    def validate_red_flags(cls, value: dict[str, str]) -> dict[str, str]:
        return TriageStep2Input(red_flag_answers=value).red_flag_answers

    @field_validator("sync_origin")
    @classmethod
    def validate_sync_origin(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned not in TRIAGE_SYNC_ORIGINS:
            raise ValueError("Origem de sincronização inválida.")
        return cleaned

    @model_validator(mode="after")
    def validate_step3_when_no_red_flags(self) -> "TriageSubmissionInput":
        has_any_red_flag = any(v == "sim" for v in self.red_flag_answers.values())
        if not has_any_red_flag:
            step3 = TriageStep3Input(
                selected_symptoms=self.selected_symptoms,
                duration_category=self.duration_category or "",
                intensity_level=self.intensity_level or "",
            )
            self.selected_symptoms = step3.selected_symptoms
            self.duration_category = step3.duration_category
            self.intensity_level = step3.intensity_level
        else:
            cleaned_symptoms = sorted(
                {s.strip() for s in self.selected_symptoms if s and s.strip() in SYMPTOM_CODES}
            )
            self.selected_symptoms = cleaned_symptoms
            if self.duration_category and self.duration_category not in TRIAGE_DURATION_CATEGORIES:
                raise ValueError("Duração fora da escala permitida.")
            if self.intensity_level and self.intensity_level not in TRIAGE_INTENSITY_LEVELS:
                raise ValueError("Intensidade fora da escala permitida.")
        return self


class TriageProfessionalReviewInput(BaseModel):
    """Avaliação profissional de uma sessão de triagem (Fase 6 / CT-TRI-05)."""

    professional_notes: str = Field(min_length=3, max_length=2000)
    professional_priority_override: str | None = None

    @field_validator("professional_notes")
    @classmethod
    def strip_notes(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Registe observações profissionais claras (mínimo 3 caracteres).")
        return cleaned

    @field_validator("professional_priority_override")
    @classmethod
    def validate_override(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip().upper()
        if cleaned not in TRIAGE_PRIORITIES:
            raise ValueError("Prioridade de reclassificação profissional inválida.")
        return cleaned


class TriageRuleVersionInput(BaseModel):
    """Criação de nova versão imutável de uma regra de triagem (CT-TRI-04)."""

    code: str = Field(min_length=2, max_length=50)
    name: str = Field(min_length=3, max_length=150)
    rule_type: str
    condition_json: str
    priority_level: str
    guidance_template_pt: str = Field(min_length=10, max_length=2000)
    validation_status: str = "DEMO_ACADEMICO"
    is_active: bool = True

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("rule_type")
    @classmethod
    def validate_rule_type(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned not in TRIAGE_RULE_TYPES:
            raise ValueError("Tipo de regra de triagem inválido.")
        return cleaned

    @field_validator("priority_level")
    @classmethod
    def validate_priority(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned not in TRIAGE_PRIORITIES:
            raise ValueError("Nível de prioridade inválido.")
        return cleaned

    @field_validator("validation_status")
    @classmethod
    def validate_status(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned not in TRIAGE_VALIDATION_STATUSES:
            raise ValueError("Estado de validação da regra inválido.")
        return cleaned

    @field_validator("condition_json")
    @classmethod
    def validate_json(cls, value: str) -> str:
        try:
            parsed = json.loads(value)
        except ValueError as exc:
            raise ValueError("condition_json deve conter JSON válido.") from exc
        if not isinstance(parsed, dict):
            raise ValueError("condition_json deve ser um objecto JSON.")
        return json.dumps(parsed, ensure_ascii=False)
