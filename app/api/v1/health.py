import logging
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.schemas.common import DatabaseHealth, HealthResponse

logger = logging.getLogger("mwenyu.health")
router = APIRouter(prefix="/api/v1", tags=["Sistema"])


@router.get("/health", response_model=HealthResponse, status_code=status.HTTP_200_OK)
def health_check(db: Session = Depends(get_db)) -> HealthResponse:
    """Verifica disponibilidade da aplicação e pragmas críticos do SQLite."""
    try:
        db.execute(text("SELECT 1"))
        fk_status = bool(db.execute(text("PRAGMA foreign_keys;")).scalar())
        journal_mode = str(db.execute(text("PRAGMA journal_mode;")).scalar() or "unknown")
    except Exception as exc:
        logger.exception("Falha na verificação de saúde da base de dados.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Base de dados indisponível.",
        ) from exc

    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        demo_academic_mode=settings.demo_academic_mode,
        database=DatabaseHealth(
            status="ok",
            foreign_keys_enabled=fk_status,
            journal_mode=journal_mode,
        ),
    )