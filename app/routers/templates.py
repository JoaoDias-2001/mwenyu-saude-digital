from pathlib import Path
from typing import Any
from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from app.core.config import settings
from app.models.session import UserSession

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def extract_validation_error(exc: ValidationError) -> str:
    """Extrai a primeira mensagem legível em português de um erro Pydantic."""
    errors = exc.errors()
    if not errors:
        return "Verifique os dados preenchidos e tente novamente."
    msg = str(errors[0].get("msg", "Dados inválidos."))
    if msg.startswith("Value error, "):
        msg = msg[len("Value error, ") :]
    return msg


def parse_optional_int(raw: str | None) -> int | None:
    """Converte campos de formulário/query vazios para None e inteiros válidos para int."""
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    try:
        return int(cleaned)
    except ValueError:
        return None


def parse_checkbox(raw: str | bool | None) -> bool:
    """Interpreta valores de checkbox HTML (true/on/1/yes)."""
    if isinstance(raw, bool):
        return raw
    if raw is None:
        return False
    return raw.strip().lower() in {"1", "true", "on", "yes", "sim"}


def render_template(
    request: Request,
    name: str,
    context: dict[str, Any] | None = None,
    *,
    session: UserSession | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    """Renderiza template Jinja2 injectando metadados globais, utilizador e token CSRF."""
    ctx: dict[str, Any] = {
        "app_name": settings.app_name,
        "app_version": settings.app_version,
        "demo_academic_mode": settings.demo_academic_mode,
        "current_user": session.user if session is not None else None,
        "csrf_token": session.csrf_token if session is not None else None,
    }
    if context:
        ctx.update(context)
    return templates.TemplateResponse(
        request=request,
        name=name,
        context=ctx,
        status_code=status_code,
    )
