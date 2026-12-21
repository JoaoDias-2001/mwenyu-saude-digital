import json
from typing import Any
from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.repositories.audit_repository import AuditRepository

# Chaves bloqueadas para impedir fuga de credenciais ou dados clínicos em AuditLog
FORBIDDEN_METADATA_SUBSTRINGS = (
    "password",
    "passwd",
    "secret",
    "token",
    "cookie",
    "clinical",
    "diagnosis",
    "symptom",
)


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            key_lower = str(key).lower()
            if any(blocked in key_lower for blocked in FORBIDDEN_METADATA_SUBSTRINGS):
                cleaned[str(key)] = "[REDACTED]"
            else:
                cleaned[str(key)] = _sanitize_value(item)
        return cleaned
    if isinstance(value, list):
        return [_sanitize_value(item) for item in value]
    return value


def serialize_safe_metadata(metadata: dict[str, Any] | None) -> str | None:
    """Serializa metadados mínimos de auditoria removendo campos sensíveis."""
    if not metadata:
        return None
    sanitized = _sanitize_value(metadata)
    return json.dumps(sanitized, ensure_ascii=False, default=str)


class AuditService:
    """Registo centralizado e consulta somente leitura da trilha AuditLog."""

    @staticmethod
    def record_event(
        db: Session,
        *,
        action: str,
        entity_type: str,
        outcome: str = "SUCCESS",
        actor_user_id: int | None = None,
        actor_role: str | None = None,
        entity_id: str | int | None = None,
        metadata: dict[str, Any] | None = None,
        ip_address: str | None = None,
        commit: bool = False,
    ) -> AuditLog:
        entry = AuditLog(
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            outcome=outcome,
            metadata_json=serialize_safe_metadata(metadata),
            ip_address=ip_address,
        )
        AuditRepository.create(db, entry)
        if commit:
            db.commit()
        return entry

    @staticmethod
    def list_logs(
        db: Session,
        *,
        actor_user_id: int | None = None,
        action: str | None = None,
        entity_type: str | None = None,
        outcome: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[AuditLog]:
        safe_limit = max(1, min(limit, 500))
        safe_offset = max(0, offset)
        return AuditRepository.list_logs(
            db,
            actor_user_id=actor_user_id,
            action=action,
            entity_type=entity_type,
            outcome=outcome,
            limit=safe_limit,
            offset=safe_offset,
        )