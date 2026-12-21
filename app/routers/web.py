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
    """Página inicial pública da plataforma MWENYU Saúde Digital."""
    return render_template(request, "index.html", session=session)
