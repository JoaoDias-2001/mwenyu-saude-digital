from datetime import date, datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.auth import normalize_angola_phone, normalize_optional_email


class ProfileUpdateInput(BaseModel):
    full_name: str = Field(min_length=3, max_length=150)
    email: str | None = None
    province: str | None = Field(default=None, max_length=80)
    municipality: str | None = Field(default=None, max_length=80)
    commune: str | None = Field(default=None, max_length=80)
    default_health_unit_id: int | None = None
    emergency_contact_name: str | None = Field(default=None, max_length=120)
    emergency_contact_phone: str | None = None
    specialty: str | None = Field(default=None, max_length=100)

    @field_validator("full_name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("O nome completo deve ter pelo menos 3 caracteres.")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        return normalize_optional_email(value)

    @field_validator("emergency_contact_phone")
    @classmethod
    def validate_emergency_phone(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return normalize_angola_phone(value)

    @field_validator("province", "municipality", "commune", "emergency_contact_name", "specialty")
    @classmethod
    def strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class UserSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    phone: str
    email: str | None
    role: str
    is_active: bool
    last_login_at: datetime | None


class PatientProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    patient_code: str
    date_of_birth: date
    sex: str
    province: str
    municipality: str
    commune: str | None
    default_health_unit_id: int | None
    emergency_contact_name: str | None
    emergency_contact_phone: str | None


class ProfessionalProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    license_number: str
    specialty: str
    health_unit_id: int
    is_verified: bool
    verified_at: datetime | None