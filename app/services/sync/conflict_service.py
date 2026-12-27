from dataclasses import dataclass

from pydantic import ValidationError

from app.routers.templates import extract_validation_error
from app.services.exceptions import (
    ConflictDomainError,
    NotFoundDomainError,
    PermissionDomainError,
    ValidationDomainError,
)


@dataclass(frozen=True)
class SyncFailureClassification:
    status: str  # CONFLICT, REJECTED, NEEDS_REVIEW
    http_status: int
    result_code: str
    result_message: str
    conflict_reason: str | None = None


class SyncConflictService:
    """Classificação determinística de conflitos e rejeições por tipo de operação (Fase 8).

    Nunca aplica last-write-wins em dados clínicos; divergências inseguras vão para CONFLICT
    ou NEEDS_REVIEW para decisão explícita do utilizador.
    """

    @staticmethod
    def classify_idempotency_mismatch() -> SyncFailureClassification:
        return SyncFailureClassification(
            status="CONFLICT",
            http_status=409,
            result_code="IDEMPOTENCY_KEY_PAYLOAD_MISMATCH",
            result_message=(
                "A chave de idempotência já foi utilizada anteriormente com um conteúdo diferente."
            ),
            conflict_reason="Chave de idempotência reutilizada com payload divergente.",
        )

    @staticmethod
    def classify_dependency_not_satisfied(missing_dep: str) -> SyncFailureClassification:
        return SyncFailureClassification(
            status="NEEDS_REVIEW",
            http_status=409,
            result_code="DEPENDENCY_NOT_SATISFIED",
            result_message=(
                "Esta operação depende de uma operação anterior que não foi sincronizada com sucesso."
            ),
            conflict_reason=f"Dependência não satisfeita: {missing_dep}.",
        )

    @staticmethod
    def classify_unsupported_schema(schema_version: int) -> SyncFailureClassification:
        return SyncFailureClassification(
            status="REJECTED",
            http_status=422,
            result_code="UNSUPPORTED_SCHEMA_VERSION",
            result_message=(
                f"Versão de schema ({schema_version}) incompatível com o contrato actual do servidor."
            ),
        )

    @staticmethod
    def classify_unsupported_operation(operation_type: str) -> SyncFailureClassification:
        return SyncFailureClassification(
            status="REJECTED",
            http_status=422,
            result_code="UNSUPPORTED_OFFLINE_OPERATION",
            result_message=(
                f"A operação '{operation_type}' não é autorizada para sincronização offline."
            ),
        )

    @staticmethod
    def classify_exception(
        operation_type: str,
        exc: Exception,
    ) -> SyncFailureClassification:
        if isinstance(exc, PermissionDomainError):
            return SyncFailureClassification(
                status="REJECTED",
                http_status=403,
                result_code="PERMISSION_DENIED",
                result_message=str(exc),
            )

        if isinstance(exc, NotFoundDomainError):
            return SyncFailureClassification(
                status="REJECTED",
                http_status=404,
                result_code="ENTITY_NOT_FOUND",
                result_message=str(exc),
            )

        if isinstance(exc, ConflictDomainError):
            if operation_type == "APPOINTMENT_REQUEST":
                return SyncFailureClassification(
                    status="CONFLICT",
                    http_status=409,
                    result_code="APPOINTMENT_SLOT_UNAVAILABLE",
                    result_message=(
                        "O horário escolhido já não se encontra disponível. "
                        "A marcação não foi confirmada; seleccione outro horário."
                    ),
                    conflict_reason=str(exc),
                )
            if operation_type in ("VACCINATION_DOSE_DRAFT", "VACCINATION_PATIENT_DECLARATION"):
                return SyncFailureClassification(
                    status="CONFLICT",
                    http_status=409,
                    result_code="VACCINATION_DUPLICATE_OR_CONFLICT",
                    result_message=(
                        "Foi detectado um conflito ou duplicação face a um registo vacinal existente. "
                        "Os registos confirmados não são sobrescritos automaticamente."
                    ),
                    conflict_reason=str(exc),
                )
            return SyncFailureClassification(
                status="CONFLICT",
                http_status=409,
                result_code="DOMAIN_CONFLICT",
                result_message=str(exc),
                conflict_reason=str(exc),
            )

        if isinstance(exc, ValidationDomainError):
            msg = str(exc)
            if operation_type == "APPOINTMENT_CANCEL" and (
                "cancelar" in msg.lower() or "estado" in msg.lower()
            ):
                return SyncFailureClassification(
                    status="NEEDS_REVIEW",
                    http_status=409,
                    result_code="APPOINTMENT_STATE_DIVERGED",
                    result_message=(
                        "O estado da consulta mudou no servidor antes da sincronização. "
                        "Reverifique a consulta."
                    ),
                    conflict_reason=msg,
                )
            return SyncFailureClassification(
                status="REJECTED",
                http_status=422,
                result_code="VALIDATION_ERROR",
                result_message=msg,
            )

        if isinstance(exc, ValidationError):
            return SyncFailureClassification(
                status="REJECTED",
                http_status=422,
                result_code="SCHEMA_VALIDATION_ERROR",
                result_message=extract_validation_error(exc),
            )

        return SyncFailureClassification(
            status="REJECTED",
            http_status=422,
            result_code="INVALID_OPERATION_DATA",
            result_message="Não foi possível validar os dados desta operação no servidor.",
        )
