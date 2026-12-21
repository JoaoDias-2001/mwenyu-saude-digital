from contextlib import asynccontextmanager
import logging
from pathlib import Path
from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles

from app.api.v1.auth import router as auth_api_router
from app.api.v1.health import router as health_router
from app.core.config import settings
from app.core.logging import configure_logging
from app.routers.admin import router as admin_router
from app.routers.auth import router as auth_router
from app.routers.profile import router as profile_router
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

NO_STORE_PREFIXES = (
    "/api/",
    "/auth",
    "/profile",
    "/patient",
    "/professional",
    "/admin",
)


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
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")

        is_debug_docs = settings.debug and request.url.path in {"/docs", "/openapi.json"}
        if not is_debug_docs:
            response.headers.setdefault("Content-Security-Policy", BASELINE_CSP)

        if request.url.path.startswith(NO_STORE_PREFIXES):
            response.headers.setdefault("Cache-Control", "no-store, private")
        return response

    if STATIC_DIR.exists():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    else:
        logger.warning("Directório de ficheiros estáticos não encontrado: %s", STATIC_DIR)

    application.include_router(health_router)
    application.include_router(auth_api_router)
    application.include_router(web_router)
    application.include_router(auth_router)
    application.include_router(profile_router)
    application.include_router(admin_router)

    return application


app = create_app()
