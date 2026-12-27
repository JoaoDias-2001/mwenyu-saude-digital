from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse

from app.core.permissions import get_optional_session
from app.models.session import UserSession
from app.routers.templates import render_template

router = APIRouter(tags=["Web"])

PWA_STATIC_DIR = Path(__file__).resolve().parent.parent / "static" / "pwa"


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
    """UI-PUB-04: Centro de Continuidade Offline e Gestão da Fila de Sincronização (CP08)."""
    return render_template(request, "public/offline.html", session=session)


@router.get("/manifest.webmanifest")
def web_app_manifest() -> Response:
    """Serve o manifesto PWA (CT-OFF-01) na raiz da aplicação."""
    manifest_path = PWA_STATIC_DIR / "manifest.webmanifest"
    if not manifest_path.exists():
        raise HTTPException(status_code=404, detail="Manifesto PWA não encontrado.")
    return Response(
        content=manifest_path.read_bytes(),
        media_type="application/manifest+json; charset=utf-8",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@router.get("/sw.js")
def service_worker_script() -> Response:
    """Serve o Service Worker no âmbito raiz '/' com revalidação obrigatória (CT-OFF-02)."""
    sw_path = PWA_STATIC_DIR / "sw.js"
    if not sw_path.exists():
        raise HTTPException(status_code=404, detail="Service Worker não encontrado.")
    return Response(
        content=sw_path.read_bytes(),
        media_type="application/javascript; charset=utf-8",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Service-Worker-Allowed": "/",
        },
    )
