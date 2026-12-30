import logging
import re
import sys

_REDACTION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Query parameters sensíveis (ex.: /professional/qr/verify?token=...)
    (
        re.compile(r"([?&](?:token|csrf_token|password|secret|api_key|access_token)=)([^&\s\"']+)", re.IGNORECASE),
        r"\1[REDACTED]",
    ),
    # Cookie de sessão
    (
        re.compile(r"(mwenyu_session=)([^;\s\"']+)", re.IGNORECASE),
        r"\1[REDACTED]",
    ),
    # Cabeçalhos Authorization Bearer / Basic
    (
        re.compile(r"(Authorization['\":\s]+(?:Bearer|Basic)\s+)([^\s\"',;]+)", re.IGNORECASE),
        r"\1[REDACTED]",
    ),
    # Cabeçalho CSRF
    (
        re.compile(r"(X-CSRF-Token['\":\s]+)([^\s\"',;]+)", re.IGNORECASE),
        r"\1[REDACTED]",
    ),
    # Campos de palavra-passe ou segredos em JSON/chave=valor
    (
        re.compile(
            r"([\"']?(?:password|password_hash|secret_key|raw_token|qr_token)[\"']?\s*[:=]\s*[\"']?)([^\"',\s}]+)",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
]


def redact_sensitive_text(text: str) -> str:
    """Remove tokens QR, cookies de sessão, CSRF e credenciais de mensagens de log (CT-SEC-18)."""
    if not text:
        return text
    sanitized = text
    for pattern, replacement in _REDACTION_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


class SensitiveDataRedactionFilter(logging.Filter):
    """Filtro transversal de redacção aplicado aos registos de aplicação e acesso."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            redacted = redact_sensitive_text(rendered)
            if redacted != rendered:
                record.msg = redacted
                record.args = None
        except Exception:
            if isinstance(record.msg, str):
                record.msg = redact_sensitive_text(record.msg)
        return True


def configure_logging(debug: bool = False) -> None:
    """Configura logging estruturado com redacção obrigatória de segredos e tokens."""
    level = logging.DEBUG if debug else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
        force=True,
    )

    redaction_filter = SensitiveDataRedactionFilter()
    root_logger = logging.getLogger()
    for handler in root_logger.handlers:
        handler.addFilter(redaction_filter)

    for logger_name in ("mwenyu", "uvicorn", "uvicorn.access", "uvicorn.error", "fastapi"):
        target_logger = logging.getLogger(logger_name)
        target_logger.addFilter(redaction_filter)
        for handler in target_logger.handlers:
            handler.addFilter(redaction_filter)

    logging.getLogger("python_multipart").setLevel(logging.WARNING)
