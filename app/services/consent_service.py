from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.consent import CONSENT_TYPES, ConsentRecord
from app.models.user import User
from app.repositories.consent_repository import ConsentRepository
from app.schemas.consent import ConsentUpdateInput
from app.services.audit_service import AuditService
from app.services.exceptions import ValidationDomainError


class ConsentService:
    """Gestão imutável (append-only) de consentimentos informados (RF-AUT-02)."""

    @staticmethod
    def list_history(db: Session, user_id: int) -> list[ConsentRecord]:
        return ConsentRepository.list_for_user(db, user_id)

    @staticmethod
    def get_current_states(db: Session, user_id: int) -> dict[str, bool]:
        history = ConsentRepository.list_for_user(db, user_id)
        states: dict[str, bool] = {consent_type: False for consent_type in CONSENT_TYPES}
        seen: set[str] = set()
        for record in history:
            if record.consent_type not in seen:
                states[record.consent_type] = record.granted
                seen.add(record.consent_type)
        return states

    @staticmethod
    def record_decision(
        db: Session,
        *,
        user: User,
        data: ConsentUpdateInput,
        ip_address: str | None = None,
    ) -> ConsentRecord:
        if data.consent_type not in CONSENT_TYPES:
            raise ValidationDomainError("Tipo de consentimento não suportado.")

        record = ConsentRecord(
            user_id=user.id,
            consent_type=data.consent_type,
            policy_version=settings.consent_policy_version,
            granted=data.granted,
            source_ip=ip_address,
        )
        ConsentRepository.create(db, record)

        AuditService.record_event(
            db,
            action="CONSENT_UPDATED",
            entity_type="ConsentRecord",
            entity_id=record.id,
            outcome="SUCCESS",
            actor_user_id=user.id,
            actor_role=user.role,
            metadata={
                "consent_type": record.consent_type,
                "granted": record.granted,
                "policy_version": record.policy_version,
            },
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(record)
        return record