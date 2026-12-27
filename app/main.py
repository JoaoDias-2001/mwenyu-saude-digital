from contextlib import asynccontextmanager
import logging
from pathlib import Path
import re
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.auth import router as auth_api_router
from app.api.v1.epidemiology import router as epidemiology_api_router
from app.api.v1.health import router as health_router
from app.api.v1.sync import router as sync_api_router
from app.core.config import settings
from app.core.logging import configure_logging
from app.routers.admin import router as admin_router
from app.routers.appointments import router as appointments_router
from app.routers.auth import router as auth_router
from app.routers.epidemiology import router as epidemiology_router
from app.routers.profile import router as profile_router
from app.routers.templates import render_template
from app.routers.triage import router as triage_router
from app.routers.vaccination import router as vaccination_router
from app.routers.web import router as web_router

logger = logging.getLogger("mwenyu.main")
STATIC_DIR = Path(__file__).resolve().parent / "static"

BASELINE_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'"
)

CONSULTATION_ROOM_PATH_RE = re.compile(r"^/(?:professional/)?appointments/\d+$")

NO_STORE_PREFIXES = (
    "/api/",
    "/auth",
    "/profile",
    "/patient",
    "/professional",
    "/admin",
    "/triage",
    "/appointments",
    "/vaccination",
    "/epidemiology",
)

STRICT_NO_REFERRER_PREFIXES = (
    "/professional/qr",
    "/vaccination/qr",
)

FRIENDLY_ERROR_MESSAGES = {
    403: (
        "Acesso não autorizado",
        "Não tem permissão para aceder a esta área da plataforma.",
        "Volte ao seu painel ou inicie sessão com uma conta autorizada.",
    ),
    404: (
        "Página não encontrada",
        "O endereço que procurou não existe ou foi movido.",
        "Utilize a navegação principal ou regresse à página inicial.",
    ),
    405: (
        "Acção não permitida",
        "O método utilizado não é suportado neste endereço.",
        "Regresse à página anterior e utilize os botões disponíveis.",
    ),
    500: (
        "Erro temporário do serviço",
        "Ocorreu uma falha inesperada ao processar o seu pedido.",
        "Aguarde alguns instantes e tente novamente.",
    ),
}


def build_consultation_csp() -> str:
    """Constrói CSP com frame-src restrito exclusivamente às rotas de sala de teleconsulta (Aditamento ADR-006)."""
    if not settings.video_embed_enabled:
        return BASELINE_CSP
    embed_origins = [f"https://{domain}" for domain in settings.embeddable_video_domain_list]
    if not embed_origins:
        return BASELINE_CSP
    frame_src = " ".join(["'self'", *embed_origins])
    return f"{BASELINE_CSP}; frame-src {frame_src}"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging(debug=settings.debug)
    logger.info(
        "A iniciar %s v%s (ambiente=%s)",
        settings.app_name,
        settings.app_version,
        settings.app_env,
    )
    yield
    logger.info("A encerrar %s", settings.app_name)


def create_app() -> FastAPI:
    """Fábrica da aplicação FastAPI (monólito modular)."""
    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        docs_url="/docs" if settings.debug else None,
        redoc_url=None,
        lifespan=lifespan,
    )

    @application.middleware("http")
    async def add_security_headers(request: Request, call_next) -> Response:
        response: Response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")

        if request.url.path.startswith(STRICT_NO_REFERRER_PREFIXES):
            response.headers["Referrer-Policy"] = "no-referrer"
        else:
            response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")

        is_debug_docs = settings.debug and request.url.path in {"/docs", "/openapi.json"}
        if not is_debug_docs:
            csp_policy = (
                build_consultation_csp()
                if CONSULTATION_ROOM_PATH_RE.match(request.url.path)
                else BASELINE_CSP
            )
            response.headers.setdefault("Content-Security-Policy", csp_policy)

        if request.url.path.startswith(NO_STORE_PREFIXES):
            response.headers["Cache-Control"] = "no-store, private"
            response.headers.setdefault("Pragma", "no-cache")
        return response

    @application.exception_handler(StarletteHTTPException)
    @application.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> Response:
        if exc.status_code in {301, 302, 303, 307, 308}:
            return Response(status_code=exc.status_code, headers=dict(exc.headers or {}))
        if request.url.path.startswith("/api/"):
            return JSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.detail},
                headers=dict(exc.headers or {}),
            )

        title, description, next_step = FRIENDLY_ERROR_MESSAGES.get(
            exc.status_code,
            (
                "Não foi possível concluir o pedido",
                str(exc.detail) if exc.detail else "Verifique os dados e tente novamente.",
                "Regresse à página inicial ou tente novamente.",
            ),
        )
        detail_text = (
            str(exc.detail)
            if isinstance(exc.detail, str) and exc.status_code == 403
            else description
        )
        return render_template(
            request,
            "errors/error.html",
            {
                "status_code": exc.status_code,
                "error_title": title,
                "error_description": detail_text,
                "error_next_step": next_step,
            },
            status_code=exc.status_code,
        )

    if STATIC_DIR.exists():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    else:
        logger.warning("Directório de ficheiros estáticos não encontrado: %s", STATIC_DIR)

    application.include_router(health_router)
    application.include_router(epidemiology_api_router)
    application.include_router(sync_api_router)
    application.include_router(auth_api_router)
    application.include_router(web_router)
    application.include_router(auth_router)
    application.include_router(profile_router)
    application.include_router(triage_router)
    application.include_router(appointments_router)
    application.include_router(vaccination_router)
    application.include_router(epidemiology_router)
    application.include_router(admin_router)

    return application


app = create_app()
