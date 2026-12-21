from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from app.core.permissions import get_optional_session
from app.models.session import UserSession
from app.routers.templates import render_template

router = APIRouter(tags=["Web"])


@router.get("/", response_class=HTMLResponse)
def home(
    request: Request,
    session: UserSession | None = Depends(get_optional_session),
) -> HTMLResponse:
    """UI-PUB-01: Página inicial pública da plataforma MWENYU Saúde Digital."""
    return render_template(request, "index.html", session=session)


@router.get("/offline", response_class=HTMLResponse)
def offline_info(
    request: Request,
    session: UserSession | None = Depends(get_optional_session),
) -> HTMLResponse:
    """UI-PUB-04: Página informativa de estado offline (sincronização completa entra no CP08)."""
    return render_template(request, "public/offline.html", session=session)
