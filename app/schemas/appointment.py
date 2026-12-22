from datetime import datetime
from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.appointment import CONSULTATION_TYPES


class AvailabilityCreateInput(BaseModel):
    starts_at: datetime
    ends_at: datetime
    slot_duration_minutes: int = Field(default=30, ge=15, le=120)
    health_unit_id: int | None = Field(default=None, gt=0)
    notes: str | None = Field(default=None, max_length=255)

    @field_validator("notes")
    @classmethod
    def strip_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def validate_window(self) -> "AvailabilityCreateInput":
        if self.ends_at <= self.starts_at:
            raise ValueError("A hora de término deve ser posterior à hora de início.")
        total_minutes = int((self.ends_at - self.starts_at).total_seconds() // 60)
        if total_minutes < self.slot_duration_minutes:
            raise ValueError(
                "O período de disponibilidade deve comportar pelo menos uma consulta completa."
            )
        return self


class AvailabilityUpdateInput(AvailabilityCreateInput):
    is_active: bool = True


class AppointmentCreateInput(BaseModel):
    professional_id: int = Field(gt=0)
    scheduled_start_at: datetime
    consultation_type: str = Field(default="TELECONSULTA")
    reason_summary: str | None = Field(default=None, max_length=255)
    triage_session_id: int | None = Field(default=None, gt=0)
    client_operation_id: str | None = Field(default=None, max_length=64)

    @field_validator("consultation_type")
    @classmethod
    def validate_type(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned not in CONSULTATION_TYPES:
            raise ValueError("Tipo de consulta inválido.")
        return cleaned

    @field_validator("reason_summary", "client_operation_id")
    @classmethod
    def strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class AppointmentCancelInput(BaseModel):
    cancellation_reason: str | None = Field(default=None, max_length=255)

    @field_validator("cancellation_reason")
    @classmethod
    def strip_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class AppointmentRescheduleInput(BaseModel):
    new_scheduled_start_at: datetime
    reason: str | None = Field(default=None, max_length=255)

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class AppointmentObservationsInput(BaseModel):
    professional_observations: str | None = Field(default=None, max_length=4000)

    @field_validator("professional_observations")
    @classmethod
    def strip_obs(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class VideoLinkUpdateInput(BaseModel):
    video_meeting_url: str | None = Field(default=None, max_length=500)
    video_unavailable: bool = False

    @field_validator("video_meeting_url")
    @classmethod
    def strip_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ConsultationMessageCreateInput(BaseModel):
    body: str = Field(min_length=1, max_length=2000)

    @field_validator("body")
    @classmethod
    def strip_body(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("A mensagem não pode estar vazia.")
        return cleaned