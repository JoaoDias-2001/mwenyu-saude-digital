from datetime import date
import re
from pydantic import BaseModel, Field, field_validator

from app.models.user import SEX_OPTIONS

PHONE_REGEX = re.compile(r"^\+244\d{9}$")
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_angola_phone(value: str) -> str:
    cleaned = re.sub(r"[\s\-()]+", "", value.strip())
    if not PHONE_REGEX.match(cleaned):
        raise ValueError("Indique um número angolano válido no formato +244 seguido de 9 dígitos.")
    return cleaned


def normalize_optional_email(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip().lower()
    if not cleaned:
        return None
    if len(cleaned) > 150 or not EMAIL_REGEX.match(cleaned):
        raise ValueError("Indique um endereço de email válido.")
    return cleaned


def validate_password_strength(value: str) -> str:
    if len(value) < 8 or len(value) > 128:
        raise ValueError("A palavra-passe deve ter entre 8 e 128 caracteres.")
    if not any(ch.isupper() for ch in value):
        raise ValueError("A palavra-passe deve incluir pelo menos uma letra maiúscula.")
    if not any(ch.islower() for ch in value):
        raise ValueError("A palavra-passe deve incluir pelo menos uma letra minúscula.")
    if not any(ch.isdigit() for ch in value):
        raise ValueError("A palavra-passe deve incluir pelo menos um algarismo.")
    return value


class PatientRegisterInput(BaseModel):
    full_name: str = Field(min_length=3, max_length=150)
    phone: str
    email: str | None = None
    password: str
    date_of_birth: date
    sex: str
    province: str = Field(min_length=2, max_length=80)
    municipality: str = Field(min_length=2, max_length=80)
    commune: str | None = Field(default=None, max_length=80)
    default_health_unit_id: int | None = None
    emergency_contact_name: str | None = Field(default=None, max_length=120)
    emergency_contact_phone: str | None = None
    consent_data_processing: bool = False

    @field_validator("full_name", "province", "municipality")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Campo obrigatório demasiado curto.")
        return cleaned

    @field_validator("commune", "emergency_contact_name")
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        return normalize_angola_phone(value)

    @field_validator("emergency_contact_phone")
    @classmethod
    def validate_emergency_phone(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return normalize_angola_phone(value)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        return normalize_optional_email(value)

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        return validate_password_strength(value)

    @field_validator("date_of_birth")
    @classmethod
    def validate_dob(cls, value: date) -> date:
        today = date.today()
        if value > today or value < date(1900, 1, 1):
            raise ValueError("Indique uma data de nascimento válida.")
        return value

    @field_validator("sex")
    @classmethod
    def validate_sex(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned not in SEX_OPTIONS:
            raise ValueError("Valor de sexo inválido.")
        return cleaned

    @field_validator("consent_data_processing")
    @classmethod
    def require_consent(cls, value: bool) -> bool:
        if not value:
            raise ValueError(
                "É obrigatório aceitar o consentimento informado para tratamento de dados."
            )
        return value


class ProfessionalRegisterInput(BaseModel):
    full_name: str = Field(min_length=3, max_length=150)
    phone: str
    email: str | None = None
    password: str
    license_number: str = Field(min_length=3, max_length=60)
    specialty: str = Field(min_length=2, max_length=100)
    health_unit_id: int = Field(gt=0)

    @field_validator("full_name", "license_number", "specialty")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Campo obrigatório inválido.")
        return cleaned

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        return normalize_angola_phone(value)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        return normalize_optional_email(value)

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        return validate_password_strength(value)


class LoginInput(BaseModel):
    identifier: str = Field(min_length=3, max_length=150)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("identifier")
    @classmethod
    def strip_identifier(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Indique o número de telefone ou email.")
        return cleaned


class ChangePasswordInput(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, value: str) -> str:
        return validate_password_strength(value)