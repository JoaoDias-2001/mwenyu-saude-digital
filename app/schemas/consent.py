from datetime import datetime
from pydantic import BaseModel, ConfigDict, field_validator

from app.models.consent import CONSENT_TYPES


class ConsentUpdateInput(BaseModel):
    consent_type: str
    granted: bool

    @field_validator("consent_type")
    @classmethod
    def validate_type(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned not in CONSENT_TYPES:
            raise ValueError("Tipo de consentimento inválido.")
        return cleaned


class ConsentRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    consent_type: str
    policy_version: str
    granted: bool
    recorded_at: datetime