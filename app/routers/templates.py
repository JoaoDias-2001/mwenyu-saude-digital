from datetime import date, datetime
from pathlib import Path
from typing import Any
from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from app.core.config import settings
from app.models.session import UserSession
from app.models.user import User
from app.services.appointments.timezone_utils import format_luanda, to_luanda

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _filter_luanda_dt(value: datetime | None) -> str:
    if value is None:
        return "—"
    return format_luanda(value)


def _filter_luanda_date(value: datetime | None) -> str:
    if value is None:
        return ""
    return to_luanda(value).strftime("%Y-%m-%d")


def _filter_luanda_time(value: datetime | None) -> str:
    if value is None:
        return ""
    return to_luanda(value).strftime("%H:%M")


def _filter_pt_date(value: date | datetime | None) -> str:
    if value is None:
        return "—"
    if isinstance(value, datetime):
        return to_luanda(value).strftime("%d/%m/%Y")
    return value.strftime("%d/%m/%Y")


templates.env.filters["luanda_dt"] = _filter_luanda_dt
templates.env.filters["luanda_date"] = _filter_luanda_date
templates.env.filters["luanda_time"] = _filter_luanda_time
templates.env.filters["pt_date"] = _filter_pt_date


def is_htmx_request(request: Request) -> bool:
    """Detecta pedidos parciais HTMX pelo cabeçalho HX-Request."""
    return request.headers.get("HX-Request", "").lower() == "true"


def extract_validation_error(exc: ValidationError) -> str:
    """Extrai a primeira mensagem legível em Português de Portugal de um erro Pydantic."""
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


def build_navigation_items(user: User | None) -> list[dict[str, str]]:
    """Devolve exclusivamente os destinos autorizados para o perfil autenticado (máx. 5)."""
    if user is None:
        return []

    if user.role == "PATIENT":
        return [
            {"label": "Início", "short": "Início", "href": "/patient/dashboard", "icon": "home"},
            {"label": "Nova Triagem", "short": "Triagem", "href": "/triage/new", "icon": "clipboard"},
            {"label": "Teleconsultas", "short": "Consultas", "href": "/appointments", "icon": "stethoscope"},
            {"label": "Carteira Vacinal", "short": "Vacinas", "href": "/vaccination/wallet", "icon": "shield"},
            {"label": "Meu Perfil", "short": "Perfil", "href": "/profile", "icon": "user"},
        ]

    if user.role == "PROFESSIONAL":
        is_verified = bool(user.professional_profile and user.professional_profile.is_verified)
        if is_verified:
            return [
                {"label": "Painel Clínico", "short": "Painel", "href": "/professional/dashboard", "icon": "stethoscope"},
                {"label": "Triagens", "short": "Triagens", "href": "/professional/triages", "icon": "clipboard"},
                {"label": "Consultas", "short": "Consultas", "href": "/professional/appointments", "icon": "clock"},
                {"label": "Vacinação", "short": "Vacinas", "href": "/professional/vaccinations", "icon": "shield"},
                {"label": "Meu Perfil", "short": "Perfil", "href": "/profile", "icon": "user"},
            ]
        return [
            {"label": "Meu Perfil", "short": "Perfil", "href": "/profile", "icon": "user"},
            {"label": "Consentimentos", "short": "Consents.", "href": "/profile/consents", "icon": "shield"},
            {"label": "Modo Offline", "short": "Offline", "href": "/offline", "icon": "wifi"},
        ]

    if user.role == "ADMIN":
        return [
            {"label": "Painel", "short": "Painel", "href": "/admin/dashboard", "icon": "grid"},
            {"label": "Utilizadores", "short": "Contas", "href": "/admin/users", "icon": "users"},
            {"label": "Profissionais", "short": "Profs.", "href": "/admin/professionals", "icon": "check"},
            {"label": "Unidades", "short": "Unidades", "href": "/admin/health-units", "icon": "building"},
            {"label": "Auditoria", "short": "Auditoria", "href": "/admin/audit-logs", "icon": "clipboard"},
        ]

    return []


ROLE_LABELS_PT = {
    "PATIENT": "Paciente",
    "PROFESSIONAL": "Profissional de Saúde",
    "ADMIN": "Administrador",
}


def render_template(
    request: Request,
    name: str,
    context: dict[str, Any] | None = None,
    *,
    session: UserSession | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    """Renderiza template Jinja2 injectando metadados, navegação por perfil e token CSRF."""
    user = session.user if session is not None else None
    ctx: dict[str, Any] = {
        "app_name": settings.app_name,
        "app_version": settings.app_version,
        "demo_academic_mode": settings.demo_academic_mode,
        "current_user": user,
        "current_role_label": ROLE_LABELS_PT.get(user.role, user.role) if user else None,
        "csrf_token": session.csrf_token if session is not None else None,
        "nav_items": build_navigation_items(user),
        "current_path": request.url.path,
    }
    if context:
        ctx.update(context)
    return templates.TemplateResponse(
        request=request,
        name=name,
        context=ctx,
        status_code=status_code,
    )
