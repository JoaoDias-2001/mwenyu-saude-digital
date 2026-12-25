import base64
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import parse_qs, quote, urlsplit

import qrcode
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import ensure_utc, generate_opaque_token, hash_token_sha256
from app.models.base import utc_now
from app.models.user import User
from app.models.vaccination import QRAccessToken, VaccinationRecord
from app.repositories.vaccination_repository import VaccinationRepository
from app.services.audit_service import AuditService
from app.services.exceptions import (
    NotFoundDomainError,
    PermissionDomainError,
    ValidationDomainError,
)


@dataclass(frozen=True)
class GeneratedQRResult:
    """Resultado transitório de geração de QR (raw_token nunca é persistido nem registado em logs)."""

    token_record: QRAccessToken
    raw_token: str
    verify_url: str
    qr_svg_data_uri: str


@dataclass(frozen=True)
class VerifiedWalletRecordItem:
    record_code: str
    vaccine_code: str
    vaccine_name: str
    vaccine_version: int
    validation_status: str
    dose_number: int
    dose_label: str
    administered_date: object
    health_unit_name: str | None
    record_source: str
    verification_status: str
    next_due_date: object
    next_due_date_source: str
    is_demo_academic: bool


@dataclass(frozen=True)
class VerifiedWalletView:
    """Vista de menor privilégio devolvida na verificação QR (sem contactos nem notas clínicas)."""

    patient_code: str
    patient_full_name: str
    province: str
    municipality: str
    verified_at: datetime
    token_expires_at: datetime
    records: list[VerifiedWalletRecordItem]
    confirmed_count: int
    corrected_count: int
    declared_count: int
    has_demo_records: bool


def build_qr_svg_data_uri(payload: str) -> str:
    """Gera QR Code vectorial SVG local em base64 (compatível com CSP img-src 'self' data:, zero CDNs)."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=3,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    size = len(matrix)
    rects = []
    for y, row in enumerate(matrix):
        for x, cell in enumerate(row):
            if cell:
                rects.append(f'<rect x="{x}" y="{y}" width="1" height="1"/>')
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
        f'width="240" height="240" shape-rendering="crispEdges">'
        f'<rect width="100%" height="100%" fill="#FFFFFF"/>'
        f'<g fill="#1A2421">{"".join(rects)}</g>'
        f"</svg>"
    )
    encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def extract_token_from_input(raw_input: str) -> str:
    """Aceita tanto o token opaco directo como a URL completa lida pelo scanner QR."""
    cleaned = (raw_input or "").strip()
    if not cleaned:
        raise ValidationDomainError("Código QR inválido, expirado ou revogado.")

    if "://" in cleaned or cleaned.startswith("/"):
        parsed = urlsplit(cleaned)
        qs = parse_qs(parsed.query)
        tokens = qs.get("token")
        if tokens and tokens[0].strip():
            return tokens[0].strip()
        raise ValidationDomainError("Código QR inválido, expirado ou revogado.")

    return cleaned


class QRVerificationService:
    """Gestão segura de QRAccessToken conforme PV-04 / ADR-008 (apenas Profissionais verificados)."""

    @staticmethod
    def _assert_third_party_pin_disabled() -> None:
        if settings.qr_allow_third_party_pin:
            raise PermissionDomainError(
                "Modo de verificação por terceiros com PIN encontra-se desactivado (ADR-008)."
            )

    @classmethod
    def generate_wallet_token(
        cls,
        db: Session,
        *,
        actor: User,
        verify_base_url: str,
        ttl_hours: int | None = None,
        revoke_previous: bool = True,
        ip_address: str | None = None,
        now_utc: datetime | None = None,
    ) -> GeneratedQRResult:
        """Gera token opaco de 256 bits para o próprio paciente e guarda apenas o hash SHA-256."""
        cls._assert_third_party_pin_disabled()

        if actor.role != "PATIENT" or not actor.is_active or actor.patient_profile is None:
            AuditService.record_event(
                db,
                action="ACCESS_DENIED",
                entity_type="QRAccessToken",
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError(
                "Apenas o paciente autenticado pode gerar o código QR da própria carteira vacinal."
            )

        now = ensure_utc(now_utc) if now_utc is not None else utc_now()
        effective_ttl = ttl_hours if ttl_hours is not None else settings.qr_default_ttl_hours
        if effective_ttl < 1 or effective_ttl > 168:
            raise ValidationDomainError("A validade do código QR deve situar-se entre 1 e 168 horas.")

        patient = actor.patient_profile
        raw_token = generate_opaque_token(32)  # 256 bits de entropia
        token_hash = hash_token_sha256(raw_token)

        revoked_previous_count = 0
        try:
            if revoke_previous:
                revoked_previous_count = VaccinationRepository.revoke_active_tokens_for_patient(
                    db,
                    patient_id=patient.id,
                    revoked_by_user_id=actor.id,
                    now=now,
                )

            token_record = QRAccessToken(
                patient_id=patient.id,
                created_by_user_id=actor.id,
                token_hash=token_hash,
                scope="VACCINATION_WALLET",
                expires_at=now + timedelta(hours=effective_ttl),
                created_at=now,
            )
            VaccinationRepository.create_qr_token(db, token_record)

            # Nunca registar raw_token nem token_hash em AuditLog
            AuditService.record_event(
                db,
                action="QR_TOKEN_GENERATED",
                entity_type="QRAccessToken",
                entity_id=token_record.id,
                outcome="SUCCESS",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={
                    "scope": token_record.scope,
                    "ttl_hours": effective_ttl,
                    "revoked_previous_count": revoked_previous_count,
                },
                ip_address=ip_address,
            )
            db.commit()
        except Exception:
            db.rollback()
            raise

        db.refresh(token_record)
        base_clean = verify_base_url.rstrip("/")
        verify_url = f"{base_clean}?token={quote(raw_token, safe='')}"
        qr_svg_data_uri = build_qr_svg_data_uri(verify_url)
        return GeneratedQRResult(
            token_record=token_record,
            raw_token=raw_token,
            verify_url=verify_url,
            qr_svg_data_uri=qr_svg_data_uri,
        )

    @classmethod
    def revoke_token(
        cls,
        db: Session,
        *,
        actor: User,
        token_id: int,
        ip_address: str | None = None,
        now_utc: datetime | None = None,
    ) -> QRAccessToken:
        """Revoga imediatamente um token pertencente ao paciente autenticado."""
        if actor.role != "PATIENT" or not actor.is_active or actor.patient_profile is None:
            raise PermissionDomainError("Apenas o paciente titular pode revogar o seu código QR.")

        token_record = VaccinationRepository.get_qr_token_by_id(db, token_id)
        if token_record is None:
            raise NotFoundDomainError("Código QR não encontrado.")

        if token_record.patient_id != actor.patient_profile.id:
            AuditService.record_event(
                db,
                action="IDOR_ACCESS_DENIED",
                entity_type="QRAccessToken",
                entity_id=token_record.id,
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError("Não tem permissão para revogar códigos QR de outro paciente.")

        if token_record.revoked_at is None:
            now = ensure_utc(now_utc) if now_utc is not None else utc_now()
            token_record.revoked_at = now
            token_record.revoked_by_user_id = actor.id
            AuditService.record_event(
                db,
                action="QR_TOKEN_REVOKED",
                entity_type="QRAccessToken",
                entity_id=token_record.id,
                outcome="SUCCESS",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={"scope": token_record.scope},
                ip_address=ip_address,
            )
            db.commit()
            db.refresh(token_record)

        return token_record

    @staticmethod
    def list_patient_tokens(db: Session, *, actor: User) -> list[QRAccessToken]:
        if actor.role != "PATIENT" or not actor.is_active or actor.patient_profile is None:
            raise PermissionDomainError("Acesso restrito ao paciente titular.")
        return VaccinationRepository.list_qr_tokens_for_patient(db, actor.patient_profile.id)

    @classmethod
    def verify_token(
        cls,
        db: Session,
        *,
        actor: User,
        raw_input: str,
        ip_address: str | None = None,
        now_utc: datetime | None = None,
    ) -> VerifiedWalletView:
        """Verifica token QR exclusivamente para Profissionais verificados e regista QR_VERIFY (CT-QR-02..06)."""
        cls._assert_third_party_pin_disabled()

        is_verified_prof = (
            actor.is_active
            and actor.role == "PROFESSIONAL"
            and actor.professional_profile is not None
            and actor.professional_profile.is_verified
        )
        if not is_verified_prof:
            AuditService.record_event(
                db,
                action="QR_VERIFY",
                entity_type="QRAccessToken",
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={"reason": "unauthorized_actor"},
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError(
                "A verificação por QR Code é exclusiva para profissionais de saúde autenticados e verificados."
            )

        now = ensure_utc(now_utc) if now_utc is not None else utc_now()

        try:
            extracted_token = extract_token_from_input(raw_input)
        except ValidationDomainError:
            AuditService.record_event(
                db,
                action="QR_VERIFY",
                entity_type="QRAccessToken",
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={"reason": "malformed_input"},
                ip_address=ip_address,
                commit=True,
            )
            raise ValidationDomainError("Código QR inválido, expirado ou revogado.")

        if len(extracted_token) < 16 or len(extracted_token) > 256:
            AuditService.record_event(
                db,
                action="QR_VERIFY",
                entity_type="QRAccessToken",
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={"reason": "invalid_token_length"},
                ip_address=ip_address,
                commit=True,
            )
            raise ValidationDomainError("Código QR inválido, expirado ou revogado.")

        token_hash = hash_token_sha256(extracted_token)
        token_record = VaccinationRepository.get_qr_token_by_hash(db, token_hash)

        if token_record is None:
            AuditService.record_event(
                db,
                action="QR_VERIFY",
                entity_type="QRAccessToken",
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={"reason": "not_found"},
                ip_address=ip_address,
                commit=True,
            )
            raise ValidationDomainError("Código QR inválido, expirado ou revogado.")

        if token_record.revoked_at is not None:
            AuditService.record_event(
                db,
                action="QR_VERIFY",
                entity_type="QRAccessToken",
                entity_id=token_record.id,
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={"reason": "revoked"},
                ip_address=ip_address,
                commit=True,
            )
            raise ValidationDomainError("Código QR inválido, expirado ou revogado.")

        if now >= ensure_utc(token_record.expires_at):
            AuditService.record_event(
                db,
                action="QR_VERIFY",
                entity_type="QRAccessToken",
                entity_id=token_record.id,
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={"reason": "expired"},
                ip_address=ip_address,
                commit=True,
            )
            raise ValidationDomainError("Código QR inválido, expirado ou revogado.")

        patient = token_record.patient
        if patient is None or patient.user is None or not patient.user.is_active:
            AuditService.record_event(
                db,
                action="QR_VERIFY",
                entity_type="QRAccessToken",
                entity_id=token_record.id,
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={"reason": "inactive_subject"},
                ip_address=ip_address,
                commit=True,
            )
            raise ValidationDomainError("Código QR inválido, expirado ou revogado.")

        records: list[VaccinationRecord] = VaccinationRepository.list_records_for_patient(
            db, patient.id
        )

        token_record.verification_count += 1
        token_record.last_verified_at = now

        # Evento obrigatório QR_VERIFY sem armazenar o token original (CT-QR-05 & CT-QR-06)
        AuditService.record_event(
            db,
            action="QR_VERIFY",
            entity_type="QRAccessToken",
            entity_id=token_record.id,
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={
                "patient_id": patient.id,
                "scope": token_record.scope,
                "records_returned": len(records),
            },
            ip_address=ip_address,
        )
        db.commit()

        items = [
            VerifiedWalletRecordItem(
                record_code=rec.record_code,
                vaccine_code=rec.vaccine_code_snapshot,
                vaccine_name=rec.vaccine_name_snapshot,
                vaccine_version=rec.vaccine_version_snapshot,
                validation_status=rec.vaccine_validation_status_snapshot,
                dose_number=rec.dose_number,
                dose_label=rec.dose_label or f"{rec.dose_number}.ª Dose",
                administered_date=rec.administered_date,
                health_unit_name=rec.health_unit.name if rec.health_unit else None,
                record_source=rec.record_source,
                verification_status=rec.verification_status,
                next_due_date=rec.next_due_date,
                next_due_date_source=rec.next_due_date_source,
                is_demo_academic=rec.is_demo_academic,
            )
            for rec in records
        ]

        return VerifiedWalletView(
            patient_code=patient.patient_code,
            patient_full_name=patient.user.full_name,
            province=patient.province,
            municipality=patient.municipality,
            verified_at=now,
            token_expires_at=ensure_utc(token_record.expires_at),
            records=items,
            confirmed_count=sum(1 for r in items if r.verification_status == "CONFIRMED"),
            corrected_count=sum(1 for r in items if r.verification_status == "CORRECTED"),
            declared_count=sum(1 for r in items if r.verification_status == "DECLARED_UNVERIFIED"),
            has_demo_records=any(r.is_demo_academic for r in items),
        )
