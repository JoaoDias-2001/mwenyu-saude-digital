from dataclasses import dataclass
import ipaddress
import re
import secrets
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.appointment import Appointment
from app.models.base import utc_now
from app.models.user import User
from app.repositories.appointment_repository import AppointmentRepository
from app.schemas.appointment import VideoLinkUpdateInput
from app.services.audit_service import AuditService
from app.services.exceptions import (
    NotFoundDomainError,
    PermissionDomainError,
    ValidationDomainError,
)

_WHITESPACE_OR_CONTROL_RE = re.compile(r"[\s\x00-\x1f\x7f]")
_VALID_HOSTNAME_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")

VIDEO_EDITABLE_STATUSES = ("REQUESTED", "CONFIRMED", "IN_PROGRESS")
VIDEO_VISIBLE_STATUSES = ("CONFIRMED", "IN_PROGRESS")


@dataclass(frozen=True)
class ValidatedVideoLink:
    normalized_url: str
    provider_domain: str
    matched_allowed_domain: str


class TelemedicineService:
    """Validação estrita e gestão segura de ligações de videoconferência (ADR-006 + Aditamento CP05)."""

    @staticmethod
    def _normalized_allowed_domains() -> list[str]:
        normalized: list[str] = []
        for domain in settings.allowed_video_domain_list:
            clean = domain.strip().lower().rstrip(".")
            if clean:
                normalized.append(clean)
        return normalized

    @classmethod
    def validate_video_url(cls, raw_url: str) -> ValidatedVideoLink:
        """Valida URL HTTPS sem efectuar pedidos externos, respeitando ALLOWED_VIDEO_DOMAINS."""
        if not raw_url or not isinstance(raw_url, str):
            raise ValidationDomainError("Indique uma ligação HTTPS de videoconferência válida.")

        candidate = raw_url.strip()
        if len(candidate) > 500 or _WHITESPACE_OR_CONTROL_RE.search(candidate):
            raise ValidationDomainError("A ligação de videoconferência contém caracteres inválidos.")

        try:
            parsed = urlsplit(candidate)
        except ValueError as exc:
            raise ValidationDomainError("A ligação de videoconferência está malformada.") from exc

        scheme = (parsed.scheme or "").lower()
        if scheme != "https":
            raise ValidationDomainError(
                "Apenas são permitidas ligações seguras com o protocolo https://."
            )

        if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
            raise ValidationDomainError(
                "Ligações com credenciais embutidas não são permitidas."
            )

        try:
            port = parsed.port
        except ValueError as exc:
            raise ValidationDomainError("A porta indicada na ligação não é válida.") from exc

        if port is not None and port != 443:
            raise ValidationDomainError(
                "Apenas é permitida a porta HTTPS padrão (443) para videoconferência."
            )

        raw_host = parsed.hostname
        if not raw_host:
            raise ValidationDomainError("A ligação não contém um domínio válido.")

        host = raw_host.strip().lower()
        if host.endswith("."):
            host = host[:-1]

        if not host or ".." in host or host == "localhost":
            raise ValidationDomainError("O domínio indicado não é válido.")

        # Rejeitar endereços IP directos (IPv4 ou IPv6)
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise ValidationDomainError("Endereços IP directos não são permitidos.")

        labels = host.split(".")
        if len(labels) < 2 or any(not _VALID_HOSTNAME_LABEL_RE.match(lbl) for lbl in labels):
            raise ValidationDomainError("Formato de domínio inválido.")

        # Correspondência exacta ou subdomínio com fronteira rigorosa de ponto
        matched_allowed: str | None = None
        for allowed in cls._normalized_allowed_domains():
            if host == allowed or host.endswith(f".{allowed}"):
                matched_allowed = allowed
                break

        if matched_allowed is None:
            raise ValidationDomainError(
                "Domínio de videoconferência não autorizado pela lista branca institucional."
            )

        if not parsed.path or parsed.path.strip("/") == "":
            raise ValidationDomainError(
                "A ligação deve incluir o caminho da sala de teleconsulta."
            )

        normalized_url = urlunsplit(
            ("https", host, parsed.path, parsed.query, parsed.fragment)
        )
        return ValidatedVideoLink(
            normalized_url=normalized_url,
            provider_domain=host,
            matched_allowed_domain=matched_allowed,
        )

    @classmethod
    def generate_default_video_link(cls, appointment_code: str) -> ValidatedVideoLink:
        """Gera uma ligação Jitsi Meet (ou instância configurada) validada pela lista branca."""
        host = settings.default_video_provider_host.strip().lower().rstrip(".")
        slug = re.sub(r"[^a-zA-Z0-9-]", "", appointment_code).lower()
        room_name = f"mwenyu-{slug}-{secrets.token_hex(6)}"
        return cls.validate_video_url(f"https://{host}/{room_name}")

    @staticmethod
    def is_authorized_participant(appointment: Appointment, actor: User) -> bool:
        if not actor.is_active:
            return False
        if actor.role == "PATIENT":
            return (
                actor.patient_profile is not None
                and appointment.patient_id == actor.patient_profile.id
            )
        if actor.role == "PROFESSIONAL":
            return (
                actor.professional_profile is not None
                and actor.professional_profile.is_verified
                and appointment.professional_id == actor.professional_profile.id
            )
        return False

    @classmethod
    def is_embeddable_domain(cls, domain: str | None) -> bool:
        """Verifica se o domínio é autorizado para incorporação em iframe (subconjunto de ALLOWED_VIDEO_DOMAINS)."""
        if not settings.video_embed_enabled or not domain:
            return False
        clean_domain = domain.strip().lower().rstrip(".")
        for embed_allowed in settings.embeddable_video_domain_list:
            if clean_domain == embed_allowed or clean_domain.endswith(f".{embed_allowed}"):
                return True
        return False

    @classmethod
    def get_accessible_video_url(
        cls,
        appointment: Appointment,
        actor: User,
    ) -> str | None:
        """Expõe a ligação apenas a participantes autorizados e em estados operacionais activos."""
        if not cls.is_authorized_participant(appointment, actor):
            return None
        if appointment.status not in VIDEO_VISIBLE_STATUSES:
            return None
        if appointment.video_unavailable or not appointment.video_meeting_url:
            return None
        return appointment.video_meeting_url

    @classmethod
    def get_embeddable_video_url(
        cls,
        appointment: Appointment,
        actor: User,
    ) -> str | None:
        """Devolve a URL para incorporação segura em iframe apenas para domínios compatíveis (Aditamento ADR-006)."""
        accessible_url = cls.get_accessible_video_url(appointment, actor)
        if not accessible_url:
            return None
        try:
            validated = cls.validate_video_url(accessible_url)
        except ValidationDomainError:
            return None
        if not cls.is_embeddable_domain(validated.provider_domain):
            return None
        return validated.normalized_url

    @classmethod
    def update_appointment_video_link(
        cls,
        db: Session,
        *,
        actor: User,
        appointment_id: int,
        data: VideoLinkUpdateInput,
        ip_address: str | None = None,
    ) -> Appointment:
        """Associa/actualiza ligação externa ou sinaliza indisponibilidade de vídeo (apenas Profissional atribuído)."""
        appointment = AppointmentRepository.get_appointment_by_id(db, appointment_id)
        if appointment is None:
            raise NotFoundDomainError("Consulta não encontrada.")

        is_assigned_verified_prof = (
            actor.is_active
            and actor.role == "PROFESSIONAL"
            and actor.professional_profile is not None
            and actor.professional_profile.is_verified
            and appointment.professional_id == actor.professional_profile.id
        )
        if not is_assigned_verified_prof:
            AuditService.record_event(
                db,
                action="VIDEO_LINK_ACCESS_DENIED",
                entity_type="Appointment",
                entity_id=appointment.id,
                outcome="DENIED",
                actor_user_id=actor.id,
                actor_role=actor.role,
                ip_address=ip_address,
                commit=True,
            )
            raise PermissionDomainError(
                "Apenas o profissional verificado responsável pela consulta pode gerir a ligação de vídeo."
            )

        if appointment.status not in VIDEO_EDITABLE_STATUSES:
            raise ValidationDomainError(
                "Não é possível alterar a ligação de videoconferência neste estado da consulta."
            )

        now = utc_now()
        if data.video_unavailable:
            appointment.video_unavailable = True
            appointment.video_url_updated_by_user_id = actor.id
            appointment.video_url_updated_at = now
            AuditService.record_event(
                db,
                action="APPOINTMENT_VIDEO_UNAVAILABLE",
                entity_type="Appointment",
                entity_id=appointment.id,
                outcome="SUCCESS",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={"appointment_code": appointment.appointment_code},
                ip_address=ip_address,
            )
        else:
            if not data.video_meeting_url:
                raise ValidationDomainError(
                    "Indique uma ligação HTTPS autorizada ou assinale vídeo indisponível."
                )
            validated = cls.validate_video_url(data.video_meeting_url)
            appointment.video_meeting_url = validated.normalized_url
            appointment.video_provider = validated.provider_domain
            appointment.video_unavailable = False
            appointment.video_url_updated_by_user_id = actor.id
            appointment.video_url_updated_at = now
            AuditService.record_event(
                db,
                action="APPOINTMENT_VIDEO_LINK_UPDATED",
                entity_type="Appointment",
                entity_id=appointment.id,
                outcome="SUCCESS",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={
                    "appointment_code": appointment.appointment_code,
                    "provider": validated.provider_domain,
                },
                ip_address=ip_address,
            )

        db.commit()
        db.refresh(appointment)
        return appointment
