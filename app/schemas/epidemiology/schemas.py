from datetime import date, datetime
import re
from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.epidemiology import (
    EPIDEMIO_AGE_GROUPS,
    EPIDEMIO_OCCURRENCE_ORIGINS,
    EPIDEMIO_ORIGINS,
    EPIDEMIO_SEX_VALUES,
)

CONDITION_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{1,39}$")


class EpidemiologyConditionCreateInput(BaseModel):
    code: str = Field(min_length=2, max_length=40)
    name: str = Field(min_length=3, max_length=150)
    category: str = Field(min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    triage_complaint_code: str | None = Field(default=None, max_length=60)

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not CONDITION_CODE_RE.match(cleaned):
            raise ValueError(
                "O código da condição deve ter 2 a 40 caracteres (letras maiúsculas, números, '_' ou '-')."
            )
        return cleaned

    @field_validator("name", "category")
    @classmethod
    def strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Campo obrigatório demasiado curto.")
        return cleaned

    @field_validator("description", "triage_complaint_code")
    @classmethod
    def strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class EpidemiologyConditionVersionInput(BaseModel):
    name: str = Field(min_length=3, max_length=150)
    category: str = Field(min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    triage_complaint_code: str | None = Field(default=None, max_length=60)

    @field_validator("name", "category")
    @classmethod
    def strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Campo obrigatório demasiado curto.")
        return cleaned

    @field_validator("description", "triage_complaint_code")
    @classmethod
    def strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class EpidemiologyOccurrenceCreateInput(BaseModel):
    condition_id: int = Field(gt=0)
    classification_origin: str
    event_date: date
    province: str = Field(min_length=2, max_length=80)
    municipality: str = Field(min_length=2, max_length=80)
    commune: str | None = Field(default=None, max_length=80)
    age_group: str = Field(default="NAO_INFORMADO")
    sex: str = Field(default="NAO_INFORMADO")
    health_unit_id: int | None = Field(default=None, gt=0)
    confirmation_basis: str | None = Field(default=None, max_length=255)
    client_operation_id: str | None = Field(default=None, max_length=64)

    @field_validator("classification_origin")
    @classmethod
    def validate_origin(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned not in EPIDEMIO_OCCURRENCE_ORIGINS:
            raise ValueError(
                "A classificação da ocorrência deve ser SUSPECT ou CONFIRMED (triagens são originadas no CP04)."
            )
        return cleaned

    @field_validator("age_group")
    @classmethod
    def validate_age_group(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned not in EPIDEMIO_AGE_GROUPS:
            raise ValueError("Faixa etária provisória inválida.")
        return cleaned

    @field_validator("sex")
    @classmethod
    def validate_sex(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned not in EPIDEMIO_SEX_VALUES:
            raise ValueError("Valor de sexo inválido.")
        return cleaned

    @field_validator("province", "municipality")
    @classmethod
    def strip_geo(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Indique uma província e município válidos.")
        return cleaned

    @field_validator("commune", "confirmation_basis", "client_operation_id")
    @classmethod
    def strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def validate_confirmed_basis(self) -> "EpidemiologyOccurrenceCreateInput":
        if self.classification_origin == "CONFIRMED":
            if not self.confirmation_basis or len(self.confirmation_basis) < 5:
                raise ValueError(
                    "Registos com origem CONFIRMED exigem indicação da base de confirmação (mínimo 5 caracteres)."
                )
        return self


class EpidemiologyAccessGrantInput(BaseModel):
    user_id: int = Field(gt=0)
    can_view_dashboard: bool = True
    can_export_reports: bool = False
    can_manage_taxonomy: bool = False
    is_active: bool = True
    notes: str | None = Field(default=None, max_length=255)

    @field_validator("notes")
    @classmethod
    def strip_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class EpidemiologyFilterInput(BaseModel):
    date_from: date
    date_to: date
    province: str | None = Field(default=None, max_length=80)
    municipality: str | None = Field(default=None, max_length=80)
    commune: str | None = Field(default=None, max_length=80)
    condition_code: str | None = Field(default=None, max_length=40)
    origin: str | None = Field(default=None, max_length=20)
    age_group: str | None = Field(default=None, max_length=20)

    @field_validator("province", "municipality", "commune", "condition_code")
    @classmethod
    def strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("origin")
    @classmethod
    def validate_origin(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip().upper()
        if cleaned not in EPIDEMIO_ORIGINS:
            raise ValueError("Origem de registo inválida (use TRIAGE, SUSPECT ou CONFIRMED).")
        return cleaned

    @field_validator("age_group")
    @classmethod
    def validate_age_group(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip().upper()
        if cleaned not in EPIDEMIO_AGE_GROUPS:
            raise ValueError("Grupo etário inválido.")
        return cleaned

    @model_validator(mode="after")
    def validate_filter_rules(self) -> "EpidemiologyFilterInput":
        if self.date_to < self.date_from:
            raise ValueError("A data final deve ser igual ou posterior à data inicial.")
        span_days = (self.date_to - self.date_from).days
        if span_days > 366:
            raise ValueError("O período máximo de consulta agregada é de 366 dias.")
        if self.municipality and not self.province:
            raise ValueError("Seleccione a província antes de filtrar por município.")
        if self.commune and not self.municipality:
            raise ValueError("Seleccione o município antes de filtrar por comuna.")

        # Prevenir combinações de filtros excessivamente estreitas (anti-reidentificação)
        narrow_dimensions = sum(
            1
            for flag in (
                bool(self.commune),
                bool(self.age_group),
                bool(self.condition_code),
                bool(self.origin),
                span_days < 7,
            )
            if flag
        )
        if self.commune and narrow_dimensions >= 3:
            raise ValueError(
                "Combinação de filtros demasiado granular para protecção estatística. "
                "Alargue o nível geográfico (município/província) ou reduza filtros simultâneos."
            )
        return self


# ---------------------------------------------------------------------------
# Modelos de Saída Protegidos (NUNCA incluem contagens brutas em células suprimidas)
# ---------------------------------------------------------------------------


class IndicatorProvenance(BaseModel):
    source: str
    period_from: date
    period_to: date
    inclusion_criteria: str
    exclusion_criteria: str
    formula: str
    taxonomy_version: str
    validation_status: str
    generated_at_utc: datetime


class ProtectedCell(BaseModel):
    key: str
    label: str
    count: int | None
    display: str
    suppressed: bool
    suppression_reason: str | None = None


class ProtectedBreakdown(BaseModel):
    dimension: str
    title: str
    granularity_note: str | None = None
    items: list[ProtectedCell]
    total_count: int | None
    total_display: str
    total_suppressed: bool
    has_suppressed_cells: bool


class ProtectedIndicatorCard(BaseModel):
    code: str
    title: str
    unit_label: str
    count: int | None
    display: str
    suppressed: bool
    suppression_reason: str | None = None
    provenance: IndicatorProvenance


class ProtectedTrendComparison(BaseModel):
    title: str
    current_period_label: str
    previous_period_label: str
    current_display: str
    previous_display: str
    current_count: int | None
    previous_count: int | None
    direction: str  # UP, DOWN, STABLE, INSUFFICIENT_DATA
    descriptive_note: str
    is_descriptive_academic: bool = True


class EpidemiologyDashboardResponse(BaseModel):
    demo_academic_mode: bool
    pv03_notice: str
    suppression_threshold: int
    suppression_threshold_provisional_note: str
    period_from: date
    period_to: date
    generated_at_utc: datetime
    applied_filters: dict[str, str | None]

    indicator_cards: list[ProtectedIndicatorCard]
    origin_breakdown: ProtectedBreakdown
    condition_breakdown: ProtectedBreakdown
    age_group_breakdown: ProtectedBreakdown
    geographic_breakdown: ProtectedBreakdown
    temporal_series: ProtectedBreakdown
    vaccination_by_source: ProtectedBreakdown
    vaccination_by_vaccine: ProtectedBreakdown
    vaccination_coverage_notice: str
    trend_comparison: ProtectedTrendComparison
