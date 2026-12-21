from datetime import date
from pathlib import Path
import re

from app.models import HealthUnit
from app.schemas.admin import ProfessionalVerificationInput
from app.schemas.auth import PatientRegisterInput, ProfessionalRegisterInput
from app.services.admin_service import AdminService
from app.services.auth_service import AuthService
from scripts.create_admin import create_admin_user

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = PROJECT_ROOT / "app" / "templates"
STATIC_DIR = PROJECT_ROOT / "app" / "static"


def _hex_to_luminance(hex_color: str) -> float:
    cleaned = hex_color.lstrip("#")
    r, g, b = (int(cleaned[i : i + 2], 16) / 255.0 for i in (0, 2, 4))

    def linear(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b)


def _contrast_ratio(fg: str, bg: str) -> float:
    l1 = _hex_to_luminance(fg)
    l2 = _hex_to_luminance(bg)
    lighter, darker = max(l1, l2), min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def _extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


def _seed_roles(db_session):
    admin = create_admin_user(
        db_session,
        full_name="Admin UX Demo",
        phone="+244928000001",
        password="AdminForte#2026",
    )
    unit = HealthUnit(
        code="HU-UX-01",
        name="Centro UX Luanda",
        unit_type="CENTRO_SAUDE",
        province="Luanda",
        municipality="Luanda",
    )
    db_session.add(unit)
    db_session.commit()

    patient = AuthService.register_patient(
        db_session,
        PatientRegisterInput(
            full_name="Paciente UX Demo",
            phone="+244928000002",
            password="SenhaForte#2026",
            date_of_birth=date(1998, 6, 15),
            sex="F",
            province="Luanda",
            municipality="Luanda",
            consent_data_processing=True,
        ),
    )
    prof_pending = AuthService.register_professional(
        db_session,
        ProfessionalRegisterInput(
            full_name="Profissional Pendente UX",
            phone="+244928000003",
            password="SenhaForte#2026",
            license_number="ORMED-UX-01",
            specialty="Enfermagem",
            health_unit_id=unit.id,
        ),
    )
    prof_verified = AuthService.register_professional(
        db_session,
        ProfessionalRegisterInput(
            full_name="Profissional Verificado UX",
            phone="+244928000004",
            password="SenhaForte#2026",
            license_number="ORMED-UX-02",
            specialty="Medicina Geral",
            health_unit_id=unit.id,
        ),
    )
    AdminService.set_professional_verification(
        db_session,
        actor=admin,
        profile_id=prof_verified.professional_profile.id,
        data=ProfessionalVerificationInput(is_verified=True),
    )
    return admin, patient, prof_pending, prof_verified


def _login(client, phone: str, password: str):
    client.cookies.clear()
    res = client.post(
        "/auth/login",
        data={"identifier": phone, "password": password},
        follow_redirects=False,
    )
    assert res.status_code == 303


def test_public_interfaces_accessibility_and_portuguese_semantics(client):
    """UI-PUB-01 a UI-PUB-04 & CT-UX-02/04: Semântica HTML5, lang pt-PT, skip-link e <h1> único."""
    for path in ("/", "/auth/login", "/auth/register", "/auth/register/professional", "/offline"):
        res = client.get(path)
        assert res.status_code == 200, f"Falha em {path}"
        html = res.text
        assert 'lang="pt-PT"' in html
        assert 'href="#conteudo-principal"' in html
        assert 'id="conteudo-principal"' in html
        assert len(re.findall(r"<h1\b", html)) == 1
        assert "Traceback" not in html


def test_role_based_navigation_and_dashboards_isolation(client, db_session):
    """Fase 4: Menus mostram apenas destinos autorizados; profissional pendente vê aviso claro."""
    admin, patient, prof_pending, prof_verified = _seed_roles(db_session)

    # 1. Paciente -> UI-PAT-01 sem links de admin/profissional
    _login(client, patient.phone, "SenhaForte#2026")
    pat_dash = client.get("/patient/dashboard")
    assert pat_dash.status_code == 200
    assert "mw-bottom-nav" in pat_dash.text
    assert "mw-sidebar" in pat_dash.text
    assert 'href="/admin/dashboard"' not in pat_dash.text
    assert 'href="/professional/dashboard"' not in pat_dash.text

    # 2. Profissional NÃO verificado -> aviso claro no perfil, sem link para /professional/dashboard
    _login(client, prof_pending.phone, "SenhaForte#2026")
    pending_profile = client.get("/profile")
    assert pending_profile.status_code == 200
    assert "pendente de verificação" in pending_profile.text.lower()
    assert 'href="/professional/dashboard"' not in pending_profile.text
    assert 'href="/admin/dashboard"' not in pending_profile.text
    # Tentativa directa continua bloqueada com página amigável PT-PT (403)
    denied = client.get("/professional/dashboard")
    assert denied.status_code == 403
    assert "Acesso não autorizado" in denied.text
    assert '{"detail":' not in denied.text

    # 3. Profissional VERIFICADO -> UI-PRO-01 sem links administrativos
    _login(client, prof_verified.phone, "SenhaForte#2026")
    pro_dash = client.get("/professional/dashboard")
    assert pro_dash.status_code == 200
    assert "Conta Verificada" in pro_dash.text
    assert 'href="/admin/dashboard"' not in pro_dash.text

    # 4. Administrador -> UI-ADM-01 com todos os links administrativos
    _login(client, admin.phone, "AdminForte#2026")
    adm_dash = client.get("/admin/dashboard")
    assert adm_dash.status_code == 200
    assert 'href="/admin/users"' in adm_dash.text
    assert 'href="/admin/professionals"' in adm_dash.text
    assert 'href="/admin/health-units"' in adm_dash.text
    assert 'href="/admin/audit-logs"' in adm_dash.text


def test_htmx_partial_updates_preserve_csrf_and_graceful_degradation(client, db_session):
    """Fase 5: Pedidos HTMX devolvem fragmentos parciais; pedidos normais mantêm fluxo HTTP completo."""
    admin, patient, _, _ = _seed_roles(db_session)

    # 1. Filtros HTMX em /admin/users e /admin/audit-logs
    _login(client, admin.phone, "AdminForte#2026")
    res_users_partial = client.get(
        "/admin/users",
        params={"role": "PATIENT"},
        headers={"HX-Request": "true"},
    )
    assert res_users_partial.status_code == 200
    assert "<!DOCTYPE html>" not in res_users_partial.text
    assert "Paciente UX Demo" in res_users_partial.text

    res_audit_partial = client.get(
        "/admin/audit-logs",
        params={"outcome": "SUCCESS"},
        headers={"HX-Request": "true"},
    )
    assert res_audit_partial.status_code == 200
    assert "<!DOCTYPE html>" not in res_audit_partial.text
    assert "Eventos Registados" in res_audit_partial.text

    # 2. Consentimento via HTMX com X-CSRF-Token devolve fragmento actualizado
    _login(client, patient.phone, "SenhaForte#2026")
    page = client.get("/profile/consents")
    csrf = _extract_csrf_token(page.text)
    res_consent_htmx = client.post(
        "/profile/consents",
        data={"consent_type": "OFFLINE_LOCAL_CACHE", "granted": "true"},
        headers={"HX-Request": "true", "X-CSRF-Token": csrf},
    )
    assert res_consent_htmx.status_code == 200
    assert "<!DOCTYPE html>" not in res_consent_htmx.text
    assert "Decisão de consentimento registada com sucesso." in res_consent_htmx.text


def test_friendly_404_page_for_web_and_json_for_api(client):
    """CT-UX-04: Erros web mostram página PT-PT amigável; /api/* preserva JSON."""
    web_404 = client.get("/rota-inexistente-teste")
    assert web_404.status_code == 404
    assert "Página não encontrada" in web_404.text
    assert 'lang="pt-PT"' in web_404.text

    api_404 = client.get("/api/v1/rota-inexistente")
    assert api_404.status_code == 404
    assert "detail" in api_404.json()


def test_templates_have_zero_cdn_and_zero_inline_scripts_or_styles():
    """Fase 5 & Segurança CSP: Proíbe CDNs externos e scripts/estilos inline nos templates."""
    cdn_patterns = ("cdn.jsdelivr", "unpkg.com", "cdnjs.cloudflare", "fonts.googleapis", "http://", "https://")
    for tpl in TEMPLATES_DIR.rglob("*.html"):
        content = tpl.read_text(encoding="utf-8")
        for forbidden in cdn_patterns:
            assert forbidden not in content, f"Referência externa '{forbidden}' encontrada em {tpl}"
        assert not re.search(r"<script(?![^>]*\bsrc=)", content, re.IGNORECASE), (
            f"Script inline proibido pela CSP encontrado em {tpl}"
        )
        assert not re.search(r'\sstyle\s*=', content, re.IGNORECASE), (
            f"Atributo style inline proibido pela CSP encontrado em {tpl}"
        )


def test_local_vendor_assets_exist_and_are_served_by_fastapi(client):
    """Fase 5: Confirma que Bootstrap 5, HTMX, CSS, JS e ícone são servidos localmente (200 OK)."""
    required_paths = (
        "vendor/bootstrap/bootstrap.min.css",
        "vendor/bootstrap/bootstrap.bundle.min.js",
        "vendor/htmx/htmx.min.js",
        "css/app.css",
        "js/ui.js",
        "img/mwenyu-icon.svg",
    )
    for rel in required_paths:
        disk_path = STATIC_DIR / rel
        assert disk_path.exists() and disk_path.stat().st_size > 100, (
            f"Asset local em falta: {disk_path}. Execute 'python -m scripts.fetch_vendor_assets'."
        )
        res = client.get(f"/static/{rel}")
        assert res.status_code == 200, f"Asset /static/{rel} não devolveu HTTP 200."


def test_wcag_22_aa_color_contrast_ratios_on_official_palette():
    """CT-UX-03: Auditoria matemática WCAG 2.2 AA (>= 4.5:1) sobre a paleta oficial de docs/07."""
    text_pairs = [
        ("#1A2421", "#FFFFFF"),  # Texto principal sobre superfície
        ("#1A2421", "#F7F9F8"),  # Texto principal sobre fundo base
        ("#4A5A55", "#FFFFFF"),  # Texto secundário sobre superfície
        ("#4A5A55", "#F7F9F8"),  # Texto secundário sobre fundo base
        ("#FFFFFF", "#0F6B5B"),  # Texto branco sobre primária
        ("#FFFFFF", "#0B4F43"),  # Texto branco sobre primária hover
        ("#FFFFFF", "#1D4E89"),  # Texto branco sobre secundária
        ("#1D4E89", "#FFFFFF"),  # Link secundário sobre superfície
        ("#196F3D", "#E7F5EC"),  # Badge sucesso
        ("#8A5100", "#FFF5E4"),  # Badge aviso
        ("#B44300", "#FFF0E6"),  # Badge prioridade alta
        ("#B01C2E", "#FDECEF"),  # Badge perigo/erro
        ("#3D5266", "#EBF1F6"),  # Badge offline
        ("#FFFFFF", "#3D5266"),  # Banner offline
    ]
    for fg, bg in text_pairs:
        ratio = _contrast_ratio(fg, bg)
        assert ratio >= 4.5, f"Contraste WCAG AA insuficiente ({ratio:.2f}:1) para {fg} sobre {bg}"
