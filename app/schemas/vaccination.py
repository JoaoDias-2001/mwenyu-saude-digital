from datetime import date
import re
from pydantic import BaseModel, Field, field_validator, model_validator

VACCINE_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{1,29}$")


class VaccineCatalogCreateInput(BaseModel):
    code: str = Field(min_length=2, max_length=30)
    name: str = Field(min_length=3, max_length=150)
    short_description: str | None = Field(default=None, max_length=500)
    expected_doses_count: int | None = Field(default=None, ge=1, le=10)
    interval_days_between_doses: int | None = Field(default=None, ge=1, le=3650)

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not VACCINE_CODE_RE.match(cleaned):
            raise ValueError(
                "O código da vacina deve conter 2 a 30 caracteres (letras maiúsculas, dígitos, '_' ou '-')."
            )
        return cleaned

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("O nome da vacina deve ter pelo menos 3 caracteres.")
        return cleaned

    @field_validator("short_description")
    @classmethod
    def strip_desc(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def validate_schedule_consistency(self) -> "VaccineCatalogCreateInput":
        if self.expected_doses_count == 1 and self.interval_days_between_doses is not None:
            raise ValueError(
                "Não defina intervalo entre doses para vacinas configuradas com dose única."
            )
        return self


class VaccineCatalogVersionInput(BaseModel):
    name: str = Field(min_length=3, max_length=150)
    short_description: str | None = Field(default=None, max_length=500)
    expected_doses_count: int | None = Field(default=None, ge=1, le=10)
    interval_days_between_doses: int | None = Field(default=None, ge=1, le=3650)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("O nome da vacina deve ter pelo menos 3 caracteres.")
        return cleaned

    @field_validator("short_description")
    @classmethod
    def strip_desc(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def validate_schedule_consistency(self) -> "VaccineCatalogVersionInput":
        if self.expected_doses_count == 1 and self.interval_days_between_doses is not None:
            raise ValueError(
                "Não defina intervalo entre doses para vacinas configuradas com dose única."
            )
        return self


class VaccinationRecordCreateInput(BaseModel):
    patient_id: int = Field(gt=0)
    vaccine_id: int = Field(gt=0)
    dose_number: int = Field(ge=1, le=20)
    dose_label: str | None = Field(default=None, max_length=60)
    administered_date: date
    batch_number: str | None = Field(default=None, max_length=60)
    health_unit_id: int | None = Field(default=None, gt=0)
    manual_next_due_date: date | None = None
    next_due_date_justification: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=500)
    client_operation_id: str | None = Field(default=None, max_length=64)

    @field_validator(
        "dose_label",
        "batch_number",
        "next_due_date_justification",
        "notes",
        "client_operation_id",
    )
    @classmethod
    def strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def validate_manual_next_due(self) -> "VaccinationRecordCreateInput":
        if self.manual_next_due_date is not None:
            if self.manual_next_due_date <= self.administered_date:
                raise ValueError(
                    "A próxima data prevista manual deve ser posterior à data de administração."
                )
            if not self.next_due_date_justification or len(self.next_due_date_justification) < 5:
                raise ValueError(
                    "Indique uma justificação (mínimo 5 caracteres) ao definir manualmente a próxima data prevista."
                )
        return self


class PatientDeclaredVaccinationInput(BaseModel):
    vaccine_id: int = Field(gt=0)
    dose_number: int = Field(ge=1, le=20)
    dose_label: str | None = Field(default=None, max_length=60)
    administered_date: date
    notes: str | None = Field(default=None, max_length=500)
    client_operation_id: str | None = Field(default=None, max_length=64)

    @field_validator("dose_label", "notes", "client_operation_id")
    @classmethod
    def strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class VaccinationRecordCorrectionInput(BaseModel):
    dose_number: int = Field(ge=1, le=20)
    dose_label: str | None = Field(default=None, max_length=60)
    administered_date: date
    batch_number: str | None = Field(default=None, max_length=60)
    manual_next_due_date: date | None = None
    next_due_date_justification: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=500)
    reason: str = Field(min_length=5, max_length=255)

    @field_validator(
        "dose_label",
        "batch_number",
        "next_due_date_justification",
        "notes",
        "reason",
    )
    @classmethod
    def strip_fields(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def validate_correction(self) -> "VaccinationRecordCorrectionInput":
        if not self.reason or len(self.reason) < 5:
            raise ValueError("Indique o motivo da correcção (mínimo 5 caracteres).")
        if self.manual_next_due_date is not None:
            if self.manual_next_due_date <= self.administered_date:
                raise ValueError(
                    "A próxima data prevista deve ser posterior à data de administração."
                )
            if not self.next_due_date_justification or len(self.next_due_date_justification) < 5:
                raise ValueError(
                    "Indique uma justificação (mínimo 5 caracteres) para o ajuste manual da próxima data."
                )
        return self


class QRVerifyInput(BaseModel):
    token: str = Field(min_length=16, max_length=256)

    @field_validator("token")
    @classmethod
    def strip_token(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 16:
            raise ValueError("Token de verificação inválido.")
        return cleaned
