from __future__ import annotations

from collections import defaultdict, deque
from datetime import date, datetime
import hashlib
import json
import time
from typing import Any

from sqlalchemy.orm import Session

from app.core.security import ensure_utc
from app.models.base import utc_now
from app.models.sync import SyncOperationReceipt
from app.models.user import User
from app.repositories.sync.repository import SyncRepository
from app.schemas.appointment import (
    AppointmentCancelInput,
    AppointmentCreateInput,
    ConsultationMessageCreateInput,
)
from app.schemas.epidemiology import EpidemiologyOccurrenceCreateInput
from app.schemas.sync import (
    SyncOperationItemInput,
    SyncOperationResult,
    SyncPushRequest,
    SyncPushResponse,
    SyncReceiptSummaryItem,
    SyncStatusResponse,
)
from app.schemas.vaccination import (
    PatientDeclaredVaccinationInput,
    VaccinationRecordCreateInput,
)
from app.services.appointments.service import AppointmentService
from app.services.audit_service import AuditService
from app.services.epidemiology import EpidemiologyTaxonomyService
from app.services.exceptions import ValidationDomainError
from app.services.sync.conflict_service import SyncConflictService
from app.services.vaccination import VaccinationService

SUPPORTED_SCHEMA_VERSION = 1

# Lista branca explícita de operações offline autorizadas (NUNCA mutador genérico; nunca QR_VERIFY ou auth)
SUPPORTED_OFFLINE_OPERATIONS = (
    "APPOINTMENT_REQUEST",
    "APPOINTMENT_CANCEL",
    "CONSULTATION_MESSAGE_SEND",
    "VACCINATION_PATIENT_DECLARATION",
    "VACCINATION_DOSE_DRAFT",
    "EPIDEMIO_OCCURRENCE_CREATE",
)

# Rate limit leve por utilizador (60 lotes / 60s -> HTTP 429 com Retry-After)
_RATE_LIMIT_MAX_REQUESTS = 60
_RATE_LIMIT_WINDOW_SECONDS = 60.0
_RATE_BUCKETS: dict[int, deque[float]] = defaultdict(deque)


def reset_sync_rate_limiter() -> None:
    """Auxiliar para isolamento em testes automatizados."""
    _RATE_BUCKETS.clear()


def check_sync_rate_limit(user_id: int) -> int | None:
    """Devolve segundos para Retry-After se o limite foi excedido, ou None se permitido."""
    now_mono = time.monotonic()
    bucket = _RATE_BUCKETS[user_id]
    cutoff = now_mono - _RATE_LIMIT_WINDOW_SECONDS
    while bucket and bucket[0] < cutoff:
        bucket.popleft()
    if len(bucket) >= _RATE_LIMIT_MAX_REQUESTS:
        retry_after = max(1, int(_RATE_LIMIT_WINDOW_SECONDS - (now_mono - bucket[0])))
        return retry_after
    bucket.append(now_mono)
    return None


def compute_canonical_payload_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _parse_iso_datetime(raw: Any, field_name: str) -> datetime:
    if isinstance(raw, datetime):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        raise ValidationDomainError(f"Campo '{field_name}' obrigatório em formato ISO-8601.")
    cleaned = raw.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValidationDomainError(f"Campo '{field_name}' com formato de data/hora inválido.") from exc


def _parse_iso_date(raw: Any, field_name: str) -> date:
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        raise ValidationDomainError(f"Campo '{field_name}' obrigatório em formato AAAA-MM-DD.")
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as exc:
        raise ValidationDomainError(f"Campo '{field_name}' com formato de data inválido.") from exc


def _receipt_to_result(receipt: SyncOperationReceipt, *, replayed: bool) -> SyncOperationResult:
    return SyncOperationResult(
        operation_id=receipt.operation_id,
        idempotency_key=receipt.idempotency_key,
        operation_type=receipt.operation_type,
        status=receipt.status,
        http_status=receipt.http_status,
        replayed=replayed,
        entity_type=receipt.entity_type,
        entity_id=receipt.entity_id,
        result_code="ALREADY_SYNCED" if (replayed and receipt.status == "SYNCED") else receipt.result_code,
        result_message=receipt.result_message,
        conflict_reason=receipt.conflict_reason,
        processed_at_utc=ensure_utc(receipt.processed_at),
    )


class SyncService:
    """Orquestrador server-authoritative da sincronização offline (Fases 5, 7 e 8)."""

    @staticmethod
    def _dispatch_domain_handler(
        db: Session,
        *,
        actor: User,
        item: SyncOperationItemInput,
        ip_address: str | None,
    ) -> tuple[str, str, str, str]:
        """Executa handler específico com revalidação integral de RBAC, titularidade e regras de domínio.

        Devolve (entity_type, entity_id, result_code, result_message).
        """
        op_type = item.operation_type
        payload = item.payload

        if op_type == "APPOINTMENT_REQUEST":
            parsed_start = _parse_iso_datetime(payload.get("scheduled_start_at"), "scheduled_start_at")
            data = AppointmentCreateInput(
                professional_id=int(payload["professional_id"]),
                scheduled_start_at=parsed_start,
                consultation_type=str(payload.get("consultation_type", "TELECONSULTA")),
                reason_summary=payload.get("reason_summary"),
                triage_session_id=payload.get("triage_session_id"),
                client_operation_id=item.idempotency_key[:64],
            )
            appointment = AppointmentService.create_appointment(
                db,
                actor=actor,
                data=data,
                ip_address=ip_address,
            )
            return (
                "Appointment",
                str(appointment.id),
                "APPOINTMENT_REQUESTED",
                (
                    f"Pedido de marcação {appointment.appointment_code} recebido em estado REQUESTED "
                    "(aguarda confirmação do profissional)."
                ),
            )

        if op_type == "APPOINTMENT_CANCEL":
            appointment_id = int(payload["appointment_id"])
            data = AppointmentCancelInput(
                cancellation_reason=payload.get("cancellation_reason"),
            )
            cancelled = AppointmentService.cancel_appointment(
                db,
                actor=actor,
                appointment_id=appointment_id,
                data=data,
                ip_address=ip_address,
            )
            return (
                "Appointment",
                str(cancelled.id),
                "APPOINTMENT_CANCELLED",
                f"Pedido de cancelamento da consulta {cancelled.appointment_code} confirmado.",
            )

        if op_type == "CONSULTATION_MESSAGE_SEND":
            appointment_id = int(payload["appointment_id"])
            data = ConsultationMessageCreateInput(body=str(payload.get("body", "")))
            message = AppointmentService.send_message(
                db,
                actor=actor,
                appointment_id=appointment_id,
                data=data,
                ip_address=ip_address,
            )
            return (
                "ConsultationMessage",
                str(message.id),
                "MESSAGE_DELIVERED",
                "Mensagem assíncrona entregue e confirmada no servidor.",
            )

        if op_type == "VACCINATION_PATIENT_DECLARATION":
            admin_date = _parse_iso_date(payload.get("administered_date"), "administered_date")
            data = PatientDeclaredVaccinationInput(
                vaccine_id=int(payload["vaccine_id"]),
                dose_number=int(payload["dose_number"]),
                dose_label=payload.get("dose_label"),
                administered_date=admin_date,
                notes=payload.get("notes"),
                client_operation_id=item.idempotency_key[:64],
            )
            record = VaccinationService.record_patient_declaration(
                db,
                actor=actor,
                data=data,
                ip_address=ip_address,
            )
            return (
                "VaccinationRecord",
                str(record.id),
                "DECLARATION_RECORDED_UNVERIFIED",
                (
                    f"Declaração pessoal {record.record_code} registada como NÃO VERIFICADA "
                    "(não equivale a dose oficialmente confirmada)."
                ),
            )

        if op_type == "VACCINATION_DOSE_DRAFT":
            admin_date = _parse_iso_date(payload.get("administered_date"), "administered_date")
            manual_next = (
                _parse_iso_date(payload["manual_next_due_date"], "manual_next_due_date")
                if payload.get("manual_next_due_date")
                else None
            )
            data = VaccinationRecordCreateInput(
                patient_id=int(payload["patient_id"]),
                vaccine_id=int(payload["vaccine_id"]),
                dose_number=int(payload["dose_number"]),
                dose_label=payload.get("dose_label"),
                administered_date=admin_date,
                batch_number=payload.get("batch_number"),
                health_unit_id=payload.get("health_unit_id"),
                manual_next_due_date=manual_next,
                next_due_date_justification=payload.get("next_due_date_justification"),
                notes=payload.get("notes"),
                client_operation_id=item.idempotency_key[:64],
            )
            record, _warnings = VaccinationService.record_professional_dose(
                db,
                actor=actor,
                data=data,
                ip_address=ip_address,
            )
            return (
                "VaccinationRecord",
                str(record.id),
                "VACCINATION_DOSE_CONFIRMED",
                f"Registo vacinal {record.record_code} validado e confirmado no servidor.",
            )

        if op_type == "EPIDEMIO_OCCURRENCE_CREATE":
            event_date = _parse_iso_date(payload.get("event_date"), "event_date")
            data = EpidemiologyOccurrenceCreateInput(
                condition_id=int(payload["condition_id"]),
                classification_origin=str(payload["classification_origin"]),
                event_date=event_date,
                province=str(payload["province"]),
                municipality=str(payload["municipality"]),
                commune=payload.get("commune"),
                age_group=str(payload.get("age_group", "NAO_INFORMADO")),
                sex=str(payload.get("sex", "NAO_INFORMADO")),
                health_unit_id=payload.get("health_unit_id"),
                confirmation_basis=payload.get("confirmation_basis"),
                client_operation_id=item.idempotency_key[:64],
            )
            occ = EpidemiologyTaxonomyService.register_occurrence(
                db,
                actor=actor,
                data=data,
                ip_address=ip_address,
            )
            return (
                "EpidemiologyOccurrence",
                str(occ.id),
                "OCCURRENCE_RECORDED",
                f"Ocorrência desidentificada {occ.occurrence_code} validada no servidor.",
            )

        raise ValidationDomainError(f"Operação offline não suportada: {op_type}")

    @classmethod
    def _persist_receipt(
        cls,
        db: Session,
        *,
        actor: User,
        item: SyncOperationItemInput,
        payload_hash: str,
        status: str,
        http_status: int,
        entity_type: str | None,
        entity_id: str | None,
        result_code: str,
        result_message: str,
        conflict_reason: str | None,
        ip_address: str | None,
    ) -> SyncOperationReceipt:
        now = utc_now()
        receipt = SyncOperationReceipt(
            user_id=actor.id,
            operation_id=item.operation_id,
            idempotency_key=item.idempotency_key,
            operation_type=item.operation_type,
            schema_version=item.schema_version,
            payload_hash=payload_hash,
            status=status,
            http_status=http_status,
            entity_type=entity_type,
            entity_id=entity_id,
            result_code=result_code,
            result_message=result_message[:255],
            conflict_reason=conflict_reason[:255] if conflict_reason else None,
            client_created_at=ensure_utc(item.created_at_client) if item.created_at_client else None,
            processed_at=now,
        )
        SyncRepository.create_receipt(db, receipt)

        audit_action = (
            "SYNC_OPERATION_SYNCED"
            if status == "SYNCED"
            else ("SYNC_OPERATION_CONFLICT" if status in ("CONFLICT", "NEEDS_REVIEW") else "SYNC_OPERATION_REJECTED")
        )
        AuditService.record_event(
            db,
            action=audit_action,
            entity_type="SyncOperationReceipt",
            entity_id=receipt.operation_id,
            outcome="SUCCESS" if status == "SYNCED" else "DENIED",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={
                "operation_type": item.operation_type,
                "status": status,
                "result_code": result_code,
                "target_entity_type": entity_type,
                "target_entity_id": entity_id,
            },
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(receipt)
        return receipt

    @classmethod
    def process_push_batch(
        cls,
        db: Session,
        *,
        actor: User,
        request_data: SyncPushRequest,
        ip_address: str | None = None,
    ) -> SyncPushResponse:
        """Processa lote de operações offline com idempotência, ordem de dependências e isolamento por utilizador."""
        results: list[SyncOperationResult] = []
        batch_succeeded_ops: set[str] = set()

        for item in request_data.operations:
            payload_hash = compute_canonical_payload_hash(item.payload)

            # 1. Verificação de idempotência isolada ao utilizador autenticado (CT-OFF-07 & CT-OFF-10)
            existing = SyncRepository.get_by_user_and_idempotency_key(
                db,
                user_id=actor.id,
                idempotency_key=item.idempotency_key,
            )
            if existing is not None:
                if existing.payload_hash != payload_hash or existing.operation_type != item.operation_type:
                    mismatch = SyncConflictService.classify_idempotency_mismatch()
                    AuditService.record_event(
                        db,
                        action="SYNC_IDEMPOTENCY_MISMATCH",
                        entity_type="SyncOperationReceipt",
                        entity_id=item.operation_id,
                        outcome="DENIED",
                        actor_user_id=actor.id,
                        actor_role=actor.role,
                        metadata={"operation_type": item.operation_type},
                        ip_address=ip_address,
                        commit=True,
                    )
                    results.append(
                        SyncOperationResult(
                            operation_id=item.operation_id,
                            idempotency_key=item.idempotency_key,
                            operation_type=item.operation_type,
                            status=mismatch.status,
                            http_status=mismatch.http_status,
                            replayed=False,
                            entity_type=existing.entity_type,
                            entity_id=existing.entity_id,
                            result_code=mismatch.result_code,
                            result_message=mismatch.result_message,
                            conflict_reason=mismatch.conflict_reason,
                            processed_at_utc=utc_now(),
                        )
                    )
                    continue

                if existing.status == "SYNCED":
                    batch_succeeded_ops.add(existing.operation_id)
                    batch_succeeded_ops.add(item.operation_id)
                results.append(_receipt_to_result(existing, replayed=True))
                continue

            # 2. Validação de versão do schema
            if item.schema_version != SUPPORTED_SCHEMA_VERSION:
                failure = SyncConflictService.classify_unsupported_schema(item.schema_version)
                receipt = cls._persist_receipt(
                    db,
                    actor=actor,
                    item=item,
                    payload_hash=payload_hash,
                    status=failure.status,
                    http_status=failure.http_status,
                    entity_type=None,
                    entity_id=None,
                    result_code=failure.result_code,
                    result_message=failure.result_message,
                    conflict_reason=failure.conflict_reason,
                    ip_address=ip_address,
                )
                results.append(_receipt_to_result(receipt, replayed=False))
                continue

            # 3. Validação da lista branca de operações offline permitidas
            if item.operation_type not in SUPPORTED_OFFLINE_OPERATIONS:
                failure = SyncConflictService.classify_unsupported_operation(item.operation_type)
                receipt = cls._persist_receipt(
                    db,
                    actor=actor,
                    item=item,
                    payload_hash=payload_hash,
                    status=failure.status,
                    http_status=failure.http_status,
                    entity_type=None,
                    entity_id=None,
                    result_code=failure.result_code,
                    result_message=failure.result_message,
                    conflict_reason=failure.conflict_reason,
                    ip_address=ip_address,
                )
                results.append(_receipt_to_result(receipt, replayed=False))
                continue

            # 4. Validação de dependências (depends_on)
            unsatisfied_dep: str | None = None
            for dep_op_id in item.depends_on:
                if dep_op_id in batch_succeeded_ops:
                    continue
                prev_dep = SyncRepository.get_by_user_and_operation_id(
                    db, user_id=actor.id, operation_id=dep_op_id
                )
                if prev_dep is None or prev_dep.status != "SYNCED":
                    unsatisfied_dep = dep_op_id
                    break

            if unsatisfied_dep is not None:
                failure = SyncConflictService.classify_dependency_not_satisfied(unsatisfied_dep)
                # Não gravar recibo definitivo para dependência pendente: permite retentativa assim que o pai sincronizar
                results.append(
                    SyncOperationResult(
                        operation_id=item.operation_id,
                        idempotency_key=item.idempotency_key,
                        operation_type=item.operation_type,
                        status=failure.status,
                        http_status=failure.http_status,
                        replayed=False,
                        result_code=failure.result_code,
                        result_message=failure.result_message,
                        conflict_reason=failure.conflict_reason,
                        processed_at_utc=utc_now(),
                    )
                )
                continue

            # 5. Execução do handler de domínio + gravação de recibo com rollback em caso de erro
            try:
                entity_type, entity_id, result_code, result_message = cls._dispatch_domain_handler(
                    db,
                    actor=actor,
                    item=item,
                    ip_address=ip_address,
                )
                receipt = cls._persist_receipt(
                    db,
                    actor=actor,
                    item=item,
                    payload_hash=payload_hash,
                    status="SYNCED",
                    http_status=200,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    result_code=result_code,
                    result_message=result_message,
                    conflict_reason=None,
                    ip_address=ip_address,
                )
                batch_succeeded_ops.add(item.operation_id)
                results.append(_receipt_to_result(receipt, replayed=False))
            except Exception as exc:
                db.rollback()
                failure = SyncConflictService.classify_exception(item.operation_type, exc)
                receipt = cls._persist_receipt(
                    db,
                    actor=actor,
                    item=item,
                    payload_hash=payload_hash,
                    status=failure.status,
                    http_status=failure.http_status,
                    entity_type=None,
                    entity_id=None,
                    result_code=failure.result_code,
                    result_message=failure.result_message,
                    conflict_reason=failure.conflict_reason,
                    ip_address=ip_address,
                )
                results.append(_receipt_to_result(receipt, replayed=False))

        return SyncPushResponse(
            server_time_utc=utc_now(),
            processed_count=len(results),
            synced_count=sum(1 for r in results if r.status == "SYNCED"),
            conflict_count=sum(1 for r in results if r.status == "CONFLICT"),
            rejected_count=sum(1 for r in results if r.status == "REJECTED"),
            needs_review_count=sum(1 for r in results if r.status == "NEEDS_REVIEW"),
            results=results,
        )

    @staticmethod
    def get_status_for_user(db: Session, *, actor: User) -> SyncStatusResponse:
        counts = SyncRepository.count_by_status_for_user(db, user_id=actor.id)
        last_synced = SyncRepository.get_last_synced_at_for_user(db, user_id=actor.id)
        recent = SyncRepository.list_recent_for_user(db, user_id=actor.id, limit=25)
        return SyncStatusResponse(
            server_time_utc=utc_now(),
            user_id=actor.id,
            user_role=actor.role,
            supported_operations=list(SUPPORTED_OFFLINE_OPERATIONS),
            counts=counts,
            last_synced_at_utc=ensure_utc(last_synced) if last_synced is not None else None,
            recent_receipts=[
                SyncReceiptSummaryItem(
                    operation_id=r.operation_id,
                    idempotency_key=r.idempotency_key,
                    operation_type=r.operation_type,
                    status=r.status,
                    http_status=r.http_status,
                    entity_type=r.entity_type,
                    entity_id=r.entity_id,
                    result_code=r.result_code,
                    result_message=r.result_message,
                    conflict_reason=r.conflict_reason,
                    processed_at_utc=ensure_utc(r.processed_at),
                )
                for r in recent
            ],
        )
