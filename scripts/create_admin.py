"""CLI auxiliar para criar uma conta de Administrador no MWENYU Saúde Digital."""

from __future__ import annotations

import argparse
from getpass import getpass
import sys
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.auth import (
    normalize_angola_phone,
    normalize_optional_email,
    validate_password_strength,
)
from app.services.audit_service import AuditService
from app.services.exceptions import ConflictDomainError, ValidationDomainError


def create_admin_user(
    db: Session,
    *,
    full_name: str,
    phone: str,
    password: str,
    email: str | None = None,
) -> User:
    """Cria e persiste uma conta ADMIN validada e auditada."""
    cleaned_name = full_name.strip()
    if len(cleaned_name) < 3:
        raise ValidationDomainError("O nome completo deve ter pelo menos 3 caracteres.")

    try:
        normalized_phone = normalize_angola_phone(phone)
        normalized_email = normalize_optional_email(email)
        validate_password_strength(password)
    except ValueError as exc:
        raise ValidationDomainError(str(exc)) from exc

    if UserRepository.get_by_phone(db, normalized_phone) is not None:
        raise ConflictDomainError("Já existe um utilizador com este número de telefone.")
    if normalized_email and UserRepository.get_by_email(db, normalized_email) is not None:
        raise ConflictDomainError("Já existe um utilizador com este email.")

    admin = User(
        full_name=cleaned_name,
        phone=normalized_phone,
        email=normalized_email,
        password_hash=hash_password(password),
        role="ADMIN",
        is_active=True,
    )
    UserRepository.create_user(db, admin)
    AuditService.record_event(
        db,
        action="ADMIN_BOOTSTRAPPED",
        entity_type="User",
        entity_id=admin.id,
        outcome="SUCCESS",
        actor_user_id=admin.id,
        actor_role="ADMIN",
        metadata={"source": "cli_create_admin"},
    )
    db.commit()
    db.refresh(admin)
    return admin


def main() -> int:
    parser = argparse.ArgumentParser(description="Criar conta de Administrador MWENYU.")
    parser.add_argument("--full-name", required=True, help="Nome completo do administrador.")
    parser.add_argument("--phone", required=True, help="Telefone angolano (+244XXXXXXXXX).")
    parser.add_argument("--email", default=None, help="Email institucional opcional.")
    parser.add_argument("--password", default=None, help="Palavra-passe (ou será pedida via prompt).")
    args = parser.parse_args()

    password = args.password or getpass("Palavra-passe do administrador: ")

    db = SessionLocal()
    try:
        admin = create_admin_user(
            db,
            full_name=args.full_name,
            phone=args.phone,
            email=args.email,
            password=password,
        )
        print(f"Administrador criado com sucesso: id={admin.id}, telefone={admin.phone}")
        return 0
    except Exception as exc:
        db.rollback()
        print(f"Erro ao criar administrador: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())