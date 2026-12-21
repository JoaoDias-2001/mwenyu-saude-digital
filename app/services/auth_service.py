from datetime import timedelta
import re
import secrets
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import (
    ensure_utc,
    generate_csrf_token,
    generate_opaque_token,
    hash_password,
    hash_token_sha256,
    password_needs_rehash,
    verify_password,
)
from app.models.base import utc_now
from app.models.consent import ConsentRecord
from app.models.session import UserSession
from app.models.user import PatientProfile, ProfessionalProfile, User
from app.repositories.consent_repository import ConsentRepository
from app.repositories.health_unit_repository import HealthUnitRepository
from app.repositories.session_repository import SessionRepository
from app.repositories.user_repository import UserRepository
from app.schemas.auth import (
    ChangePasswordInput,
    LoginInput,
    PatientRegisterInput,
    ProfessionalRegisterInput,
)
from app.services.audit_service import AuditService
from app.services.exceptions import (
    AccountLockedError,
    AuthenticationError,
    ConflictDomainError,
    ValidationDomainError,
)


def _generate_unique_patient_code(db: Session) -> str:
    for _ in range(20):
        candidate = f"MW-PAT-{secrets.token_hex(3).upper()}"
        if UserRepository.get_patient_by_code(db, candidate) is None:
            return candidate
    raise ConflictDomainError("Não foi possível gerar código único de paciente.")


class AuthService:
    """Casos de uso de registo, autenticação, sessões e alteração de palavra-passe."""

    @staticmethod
    def register_patient(
        db: Session,
        data: PatientRegisterInput,
        *,
        ip_address: str | None = None,
    ) -> User:
        if UserRepository.get_by_phone(db, data.phone) is not None:
            raise ConflictDomainError("Já existe uma conta registada com este número de telefone.")
        if data.email and UserRepository.get_by_email(db, data.email) is not None:
            raise ConflictDomainError("Já existe uma conta registada com este endereço de email.")

        if data.default_health_unit_id is not None:
            unit = HealthUnitRepository.get_by_id(db, data.default_health_unit_id)
            if unit is None or not unit.is_active:
                raise ValidationDomainError("Unidade sanitária de referência inválida ou inactiva.")

        user = User(
            full_name=data.full_name,
            phone=data.phone,
            email=data.email,
            password_hash=hash_password(data.password),
            role="PATIENT",
            is_active=True,
        )
        UserRepository.create_user(db, user)

        patient_profile = PatientProfile(
            user_id=user.id,
            patient_code=_generate_unique_patient_code(db),
            date_of_birth=data.date_of_birth,
            sex=data.sex,
            province=data.province,
            municipality=data.municipality,
            commune=data.commune,
            default_health_unit_id=data.default_health_unit_id,
            emergency_contact_name=data.emergency_contact_name,
            emergency_contact_phone=data.emergency_contact_phone,
        )
        UserRepository.create_patient_profile(db, patient_profile)

        consent = ConsentRecord(
            user_id=user.id,
            consent_type="DATA_PROCESSING",
            policy_version=settings.consent_policy_version,
            granted=True,
            source_ip=ip_address,
        )
        ConsentRepository.create(db, consent)

        AuditService.record_event(
            db,
            action="PATIENT_REGISTERED",
            entity_type="User",
            entity_id=user.id,
            outcome="SUCCESS",
            actor_user_id=user.id,
            actor_role=user.role,
            metadata={"patient_code": patient_profile.patient_code},
            ip_address=ip_address,
        )

        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def register_professional(
        db: Session,
        data: ProfessionalRegisterInput,
        *,
        ip_address: str | None = None,
    ) -> User:
        if UserRepository.get_by_phone(db, data.phone) is not None:
            raise ConflictDomainError("Já existe uma conta registada com este número de telefone.")
        if data.email and UserRepository.get_by_email(db, data.email) is not None:
            raise ConflictDomainError("Já existe uma conta registada com este endereço de email.")
        if UserRepository.get_professional_by_license(db, data.license_number) is not None:
            raise ConflictDomainError("Já existe um profissional registado com esta cédula.")

        unit = HealthUnitRepository.get_by_id(db, data.health_unit_id)
        if unit is None or not unit.is_active:
            raise ValidationDomainError("Unidade sanitária seleccionada inválida ou inactiva.")

        user = User(
            full_name=data.full_name,
            phone=data.phone,
            email=data.email,
            password_hash=hash_password(data.password),
            role="PROFESSIONAL",
            is_active=True,
        )
        UserRepository.create_user(db, user)

        prof_profile = ProfessionalProfile(
            user_id=user.id,
            license_number=data.license_number,
            specialty=data.specialty,
            health_unit_id=unit.id,
            is_verified=False,
        )
        UserRepository.create_professional_profile(db, prof_profile)

        AuditService.record_event(
            db,
            action="PROFESSIONAL_REGISTERED",
            entity_type="ProfessionalProfile",
            entity_id=prof_profile.id,
            outcome="SUCCESS",
            actor_user_id=user.id,
            actor_role=user.role,
            metadata={"health_unit_id": unit.id, "is_verified": False},
            ip_address=ip_address,
        )

        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def authenticate_user(
        db: Session,
        data: LoginInput,
        *,
        ip_address: str | None = None,
        user_agent: str | None = None,
        previous_raw_token: str | None = None,
    ) -> tuple[User, str, UserSession]:
        now = utc_now()
        raw_identifier = data.identifier.strip()
        normalized_email = raw_identifier.lower() if "@" in raw_identifier else None
        normalized_phone = None if normalized_email else re.sub(r"[\s\-()]+", "", raw_identifier)

        user = UserRepository.get_by_identifier(db, normalized_phone, normalized_email)

        if user is None:
            AuditService.record_event(
                db,
                action="LOGIN_FAILED",
                entity_type="User",
                outcome="DENIED",
                metadata={"reason": "unknown_identifier"},
                ip_address=ip_address,
                commit=True,
            )
            raise AuthenticationError("Credenciais inválidas.")

        # Verifica bloqueio temporário activo (CT-AUT-04)
        if user.locked_until is not None:
            locked_until_utc = ensure_utc(user.locked_until)
            if now < locked_until_utc:
                AuditService.record_event(
                    db,
                    action="LOGIN_LOCKED",
                    entity_type="User",
                    entity_id=user.id,
                    outcome="DENIED",
                    actor_user_id=user.id,
                    actor_role=user.role,
                    metadata={"locked_until": locked_until_utc.isoformat()},
                    ip_address=ip_address,
                    commit=True,
                )
                raise AccountLockedError(
                    "Conta temporariamente bloqueada devido a várias tentativas falhadas. Tente mais tarde."
                )
            # Período de bloqueio terminou: repõe contador
            user.locked_until = None
            user.failed_login_attempts = 0

        if not verify_password(user.password_hash, data.password):
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= settings.login_max_failed_attempts:
                user.locked_until = now + timedelta(minutes=settings.login_lockout_minutes)
                AuditService.record_event(
                    db,
                    action="LOGIN_LOCKED",
                    entity_type="User",
                    entity_id=user.id,
                    outcome="DENIED",
                    actor_user_id=user.id,
                    actor_role=user.role,
                    metadata={"failed_attempts": user.failed_login_attempts},
                    ip_address=ip_address,
                    commit=True,
                )
                raise AccountLockedError(
                    "Conta temporariamente bloqueada devido a várias tentativas falhadas. Tente mais tarde."
                )

            AuditService.record_event(
                db,
                action="LOGIN_FAILED",
                entity_type="User",
                entity_id=user.id,
                outcome="DENIED",
                actor_user_id=user.id,
                actor_role=user.role,
                metadata={"failed_attempts": user.failed_login_attempts},
                ip_address=ip_address,
                commit=True,
            )
            raise AuthenticationError("Credenciais inválidas.")

        if not user.is_active:
            AuditService.record_event(
                db,
                action="LOGIN_FAILED",
                entity_type="User",
                entity_id=user.id,
                outcome="DENIED",
                actor_user_id=user.id,
                actor_role=user.role,
                metadata={"reason": "account_inactive"},
                ip_address=ip_address,
                commit=True,
            )
            raise AuthenticationError("Conta desactivada. Contacte a administração.")

        # Rehash automático caso parâmetros Argon2id evoluam
        if password_needs_rehash(user.password_hash):
            user.password_hash = hash_password(data.password)

        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login_at = now

        # Rotação de sessão (CT-SEG-02): revoga eventual sessão anterior presente no cookie
        if previous_raw_token:
            prev_session = SessionRepository.get_by_token_hash(
                db, hash_token_sha256(previous_raw_token)
            )
            if prev_session is not None and prev_session.revoked_at is None:
                SessionRepository.revoke(db, prev_session, now)

        raw_token = generate_opaque_token()
        new_session = UserSession(
            user_id=user.id,
            session_token_hash=hash_token_sha256(raw_token),
            csrf_token=generate_csrf_token(),
            last_activity_at=now,
            expires_at=now + timedelta(seconds=settings.session_absolute_max_age_seconds),
            ip_address=ip_address,
            user_agent=user_agent[:255] if user_agent else None,
        )
        SessionRepository.create(db, new_session)

        AuditService.record_event(
            db,
            action="LOGIN_SUCCESS",
            entity_type="User",
            entity_id=user.id,
            outcome="SUCCESS",
            actor_user_id=user.id,
            actor_role=user.role,
            ip_address=ip_address,
        )

        db.commit()
        return user, raw_token, new_session

    @staticmethod
    def logout_session(
        db: Session,
        user_session: UserSession,
        *,
        ip_address: str | None = None,
    ) -> None:
        now = utc_now()
        SessionRepository.revoke(db, user_session, now)
        AuditService.record_event(
            db,
            action="LOGOUT",
            entity_type="UserSession",
            entity_id=user_session.id,
            outcome="SUCCESS",
            actor_user_id=user_session.user_id,
            actor_role=user_session.user.role if user_session.user else None,
            ip_address=ip_address,
        )
        db.commit()

    @staticmethod
    def change_password(
        db: Session,
        *,
        user: User,
        current_session: UserSession,
        data: ChangePasswordInput,
        ip_address: str | None = None,
    ) -> None:
        if not verify_password(user.password_hash, data.current_password):
            AuditService.record_event(
                db,
                action="PASSWORD_CHANGE_FAILED",
                entity_type="User",
                entity_id=user.id,
                outcome="DENIED",
                actor_user_id=user.id,
                actor_role=user.role,
                ip_address=ip_address,
                commit=True,
            )
            raise AuthenticationError("A palavra-passe actual está incorrecta.")

        if data.current_password == data.new_password:
            raise ValidationDomainError("A nova palavra-passe deve ser diferente da actual.")

        now = utc_now()
        user.password_hash = hash_password(data.new_password)
        revoked_count = SessionRepository.revoke_all_for_user(
            db,
            user.id,
            now,
            exclude_session_id=current_session.id,
        )

        AuditService.record_event(
            db,
            action="PASSWORD_CHANGED",
            entity_type="User",
            entity_id=user.id,
            outcome="SUCCESS",
            actor_user_id=user.id,
            actor_role=user.role,
            metadata={"other_sessions_revoked": revoked_count},
            ip_address=ip_address,
        )
        db.commit()