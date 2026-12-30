from contextlib import asynccontextmanager
import logging
from pathlib import Path
import re
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.auth import router as auth_api_router
from app.api.v1.epidemiology import router as epidemiology_api_router
from app.api.v1.health import router as health_router
from app.api.v1.sync import router as sync_api_router
from app.core.config import Settings, settings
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
    "base-uri 'self'; "
    "form-action 'self'"
)

BASELINE_PERMISSIONS_POLICY = (
    "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()"
)

QR_SCANNER_PERMISSIONS_POLICY = (
    "camera=(self), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()"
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


def build_consultation_csp(cfg: Settings | None = None) -> str:
    """Constrói CSP com frame-src restrito exclusivamente às rotas de sala de teleconsulta (Aditamento ADR-006)."""
    active_cfg = cfg or settings
    if not active_cfg.video_embed_enabled:
        return BASELINE_CSP
    embed_origins = [f"https://{domain}" for domain in active_cfg.embeddable_video_domain_list]
    if not embed_origins:
        return BASELINE_CSP
    frame_src = " ".join(["'self'", *embed_origins])
    return f"{BASELINE_CSP}; frame-src {frame_src}"


def build_consultation_permissions_policy(cfg: Settings | None = None) -> str:
    """Restringe câmara/microfone estritamente à sala de teleconsulta e origens incorporáveis."""
    active_cfg = cfg or settings
    if not active_cfg.video_embed_enabled:
        return BASELINE_PERMISSIONS_POLICY
    embed_origins = [f'"https://{domain}"' for domain in active_cfg.embeddable_video_domain_list]
    allow_list = " ".join(["self", *embed_origins])
    return (
        f"camera=({allow_list}), microphone=({allow_list}), "
        "geolocation=(), payment=(), usb=(), interest-cohort=()"
    )


def _is_https_request(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    forwarded_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    return forwarded_proto == "https"


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    """Fábrica da aplicação FastAPI (monólito modular com endurecimento CP09)."""
    cfg = custom_settings or settings

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        configure_logging(debug=cfg.debug)
        logger.info(
            "A iniciar %s v%s (ambiente=%s)",
            cfg.app_name,
            cfg.app_version,
            cfg.app_env,
        )
        yield
        logger.info("A encerrar %s", cfg.app_name)

    application = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        docs_url="/docs" if cfg.debug else None,
        openapi_url="/openapi.json" if cfg.debug else None,
        redoc_url=None,
        lifespan=lifespan,
    )

    # CORS restrito: apenas origens explícitas configuradas (nunca wildcard com credenciais)
    cors_origins = cfg.cors_allowed_origin_list
    if cors_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=[
                "Accept",
                "Content-Type",
                cfg.csrf_header_name,
                "HX-Request",
                "HX-Target",
                "HX-Current-URL",
            ],
            max_age=600,
        )

    @application.middleware("http")
    async def add_security_headers(request: Request, call_next) -> Response:
        response: Response = await call_next(request)
        path = request.url.path

        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")

        if path.startswith(STRICT_NO_REFERRER_PREFIXES):
            response.headers["Referrer-Policy"] = "no-referrer"
        else:
            response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")

        if CONSULTATION_ROOM_PATH_RE.match(path):
            response.headers.setdefault(
                "Permissions-Policy",
                build_consultation_permissions_policy(cfg),
            )
        elif path.startswith("/professional/qr"):
            response.headers.setdefault("Permissions-Policy", QR_SCANNER_PERMISSIONS_POLICY)
        else:
            response.headers.setdefault("Permissions-Policy", BASELINE_PERMISSIONS_POLICY)

        if cfg.hsts_enabled and _is_https_request(request):
            response.headers.setdefault(
                "Strict-Transport-Security",
                f"max-age={cfg.hsts_max_age_seconds}; includeSubDomains",
            )

        is_debug_docs = cfg.debug and path in {"/docs", "/openapi.json"}
        if not is_debug_docs:
            csp_policy = (
                build_consultation_csp(cfg)
                if CONSULTATION_ROOM_PATH_RE.match(path)
                else BASELINE_CSP
            )
            response.headers.setdefault("Content-Security-Policy", csp_policy)

        if path.startswith(NO_STORE_PREFIXES):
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

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, _exc: Exception) -> Response:
        """Impede exposição de stack traces ou detalhes internos em respostas HTTP 500 (Fase 5)."""
        logger.error("Erro interno não tratado em %s %s", request.method, request.url.path)
        if request.url.path.startswith("/api/"):
            return JSONResponse(
                status_code=500,
                content={"detail": "Erro interno temporário do serviço."},
                headers={"Cache-Control": "no-store, private"},
            )
        title, description, next_step = FRIENDLY_ERROR_MESSAGES[500]
        return render_template(
            request,
            "errors/error.html",
            {
                "status_code": 500,
                "error_title": title,
                "error_description": description,
                "error_next_step": next_step,
            },
            status_code=500,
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
