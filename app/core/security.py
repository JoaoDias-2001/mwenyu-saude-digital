from datetime import datetime, timezone
import hashlib
import hmac
import secrets
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Response

from app.core.config import settings

# Parâmetros Argon2id (RNF-SEG-01 / ADR-007)
_password_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=2,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)


def hash_password(plain_password: str) -> str:
    """Gera hash Argon2id seguro da palavra-passe."""
    return _password_hasher.hash(plain_password)


def verify_password(password_hash: str, plain_password: str) -> bool:
    """Verifica palavra-passe contra hash Argon2id sem lançar excepções em falhas."""
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    """Indica se o hash existente deve ser actualizado para os parâmetros correntes."""
    try:
        return _password_hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def generate_opaque_token(nbytes: int = 32) -> str:
    """Gera token criptograficamente seguro (256 bits por omissão)."""
    return secrets.token_urlsafe(nbytes)


def generate_csrf_token() -> str:
    """Gera token CSRF hexadecimal de 256 bits (64 caracteres)."""
    return secrets.token_hex(32)


def hash_token_sha256(raw_token: str) -> str:
    """Devolve o digest hexadecimal SHA-256 (64 caracteres) de um token opaco."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def constant_time_compare(value_a: str | None, value_b: str | None) -> bool:
    """Compara dois segredos em tempo constante para mitigar timing attacks."""
    if not value_a or not value_b:
        return False
    return hmac.compare_digest(value_a.encode("utf-8"), value_b.encode("utf-8"))


def ensure_utc(dt: datetime) -> datetime:
    """Normaliza datetimes (incluindo valores naive devolvidos pelo SQLite) para UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def set_session_cookie(response: Response, raw_token: str) -> None:
    """Define o cookie de sessão seguro (HttpOnly, SameSite=Lax, Secure configurável)."""
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
        max_age=settings.session_absolute_max_age_seconds,
    )


def clear_session_cookie(response: Response) -> None:
    """Remove o cookie de sessão do navegador."""
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )