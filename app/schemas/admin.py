from pydantic import BaseModel, Field, field_validator

from app.models.audit import AUDIT_OUTCOMES
from app.models.health_unit import HEALTH_UNIT_TYPES


class HealthUnitCreateInput(BaseModel):
    code: str = Field(min_length=2, max_length=30)
    name: str = Field(min_length=3, max_length=150)
    unit_type: str
    province: str = Field(min_length=2, max_length=80)
    municipality: str = Field(min_length=2, max_length=80)
    commune: str | None = Field(default=None, max_length=80)
    address: str | None = Field(default=None, max_length=255)
    contact_phone: str | None = Field(default=None, max_length=30)

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) < 2:
            raise ValueError("Código da unidade sanitária inválido.")
        return cleaned

    @field_validator("name", "province", "municipality")
    @classmethod
    def strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Campo obrigatório inválido.")
        return cleaned

    @field_validator("commune", "address", "contact_phone")
    @classmethod
    def strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("unit_type")
    @classmethod
    def validate_unit_type(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned not in HEALTH_UNIT_TYPES:
            raise ValueError("Tipologia de unidade sanitária inválida.")
        return cleaned


class HealthUnitUpdateInput(BaseModel):
    name: str = Field(min_length=3, max_length=150)
    unit_type: str
    province: str = Field(min_length=2, max_length=80)
    municipality: str = Field(min_length=2, max_length=80)
    commune: str | None = Field(default=None, max_length=80)
    address: str | None = Field(default=None, max_length=255)
    contact_phone: str | None = Field(default=None, max_length=30)
    is_active: bool = True

    @field_validator("name", "province", "municipality")
    @classmethod
    def strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Campo obrigatório inválido.")
        return cleaned

    @field_validator("commune", "address", "contact_phone")
    @classmethod
    def strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("unit_type")
    @classmethod
    def validate_unit_type(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned not in HEALTH_UNIT_TYPES:
            raise ValueError("Tipologia de unidade sanitária inválida.")
        return cleaned


class UserStatusUpdateInput(BaseModel):
    is_active: bool


class ProfessionalVerificationInput(BaseModel):
    is_verified: bool


class AuditLogFilterParams(BaseModel):
    actor_user_id: int | None = None
    action: str | None = None
    entity_type: str | None = None
    outcome: str | None = None
    limit: int = Field(default=100, ge=1, le=500)
    offset: int = Field(default=0, ge=0)

    @field_validator("action", "entity_type")
    @classmethod
    def strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("outcome")
    @classmethod
    def validate_outcome(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip().upper()
        if cleaned not in AUDIT_OUTCOMES:
            raise ValueError("Resultado de auditoria inválido.")
        return cleaned