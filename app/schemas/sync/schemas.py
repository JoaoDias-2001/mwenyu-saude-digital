from datetime import datetime
import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{4,128}$")
MAX_BATCH_SIZE = 25
MAX_OPERATION_PAYLOAD_BYTES = 16384


class SyncOperationItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation_id: str = Field(min_length=4, max_length=64)
    idempotency_key: str = Field(min_length=4, max_length=128)
    operation_type: str = Field(min_length=3, max_length=60)
    schema_version: int = Field(default=1, ge=1, le=100)
    entity_reference: str | None = Field(default=None, max_length=64)
    depends_on: list[str] = Field(default_factory=list, max_length=10)
    created_at_client: datetime | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("operation_id", "idempotency_key")
    @classmethod
    def validate_safe_identifier(cls, value: str) -> str:
        cleaned = value.strip()
        if not SAFE_ID_RE.match(cleaned):
            raise ValueError(
                "Identificador de operação inválido (use apenas letras, dígitos, '.', '_', ':' ou '-')."
            )
        return cleaned

    @field_validator("operation_type")
    @classmethod
    def normalize_op_type(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("payload")
    @classmethod
    def validate_payload_size(cls, value: dict[str, Any]) -> dict[str, Any]:
        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
        if len(encoded) > MAX_OPERATION_PAYLOAD_BYTES:
            raise ValueError(
                f"O payload da operação excede o limite de {MAX_OPERATION_PAYLOAD_BYTES} bytes."
            )
        return value


class SyncPushRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operations: list[SyncOperationItemInput] = Field(min_length=1, max_length=MAX_BATCH_SIZE)


class SyncOperationResult(BaseModel):
    operation_id: str
    idempotency_key: str
    operation_type: str
    status: str  # SYNCED, CONFLICT, REJECTED, NEEDS_REVIEW
    http_status: int
    replayed: bool = False
    entity_type: str | None = None
    entity_id: str | None = None
    result_code: str
    result_message: str
    conflict_reason: str | None = None
    processed_at_utc: datetime


class SyncPushResponse(BaseModel):
    server_time_utc: datetime
    processed_count: int
    synced_count: int
    conflict_count: int
    rejected_count: int
    needs_review_count: int
    results: list[SyncOperationResult]


class SyncReceiptSummaryItem(BaseModel):
    operation_id: str
    idempotency_key: str
    operation_type: str
    status: str
    http_status: int
    entity_type: str | None = None
    entity_id: str | None = None
    result_code: str
    result_message: str
    conflict_reason: str | None = None
    processed_at_utc: datetime


class SyncStatusResponse(BaseModel):
    server_time_utc: datetime
    user_id: int
    user_role: str
    supported_operations: list[str]
    counts: dict[str, int]
    last_synced_at_utc: datetime | None
    recent_receipts: list[SyncReceiptSummaryItem]


class SyncPingResponse(BaseModel):
    status: str
    server_time_utc: datetime
    app_version: str
    demo_academic_mode: bool
    user_id: int
    user_role: str
