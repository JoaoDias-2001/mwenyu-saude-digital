import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings, settings
from app.core.database import get_db
from app.main import create_app
from fastapi.testclient import TestClient


def test_health_endpoint_returns_ok_and_sqlite_pragmas(client):
    """Valida HTTP 200, integridade referencial (FK=ON), modo WAL e headers de segurança."""
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["app_name"] == settings.app_name
    assert payload["database"]["status"] == "ok"
    assert payload["database"]["foreign_keys_enabled"] is True
    assert payload["database"]["journal_mode"].lower() == "wal"

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert "no-store" in response.headers["cache-control"]


def test_health_endpoint_returns_503_when_database_fails():
    """Valida tratamento seguro (HTTP 503) quando a ligação à base de dados falha."""
    class BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise RuntimeError("Falha simulada de base de dados")

    app = create_app()

    def override_broken_db():
        yield BrokenSession()

    app.dependency_overrides[get_db] = override_broken_db
    with TestClient(app) as broken_client:
        response = broken_client.get("/api/v1/health")

    assert response.status_code == 503
    assert response.json()["detail"] == "Base de dados indisponível."


def test_sqlite_enforces_foreign_keys_and_passes_integrity_check(db_session):
    """Confirma activação real de chaves estrangeiras e integridade do ficheiro SQLite."""
    db_session.execute(text("CREATE TABLE _cp01_parent (id INTEGER PRIMARY KEY);"))
    db_session.execute(
        text(
            "CREATE TABLE _cp01_child ("
            "id INTEGER PRIMARY KEY, "
            "parent_id INTEGER NOT NULL REFERENCES _cp01_parent(id)"
            ");"
        )
    )
    db_session.commit()

    with pytest.raises(IntegrityError):
        db_session.execute(text("INSERT INTO _cp01_child (id, parent_id) VALUES (1, 999);"))
        db_session.commit()

    db_session.rollback()
    integrity = db_session.execute(text("PRAGMA integrity_check;")).scalar()
    assert integrity == "ok"


def test_home_page_renders_portuguese_html_with_security_headers(client):
    """Valida renderização HTML5/Jinja2 em Português de Portugal e CSP."""
    response = client.get("/")

    assert response.status_code == 200
    assert 'lang="pt-PT"' in response.text
    assert "MWENYU Saúde Digital" in response.text
    assert "default-src 'self'" in response.headers["content-security-policy"]


def test_resolved_technical_decisions_defaults_isolated_from_env():
    """Valida os valores padrão de PV-04 e PV-05 de forma isolada do .env local."""
    isolated = Settings(_env_file=None)
    assert isolated.qr_allow_third_party_pin is False
    assert isolated.qr_default_ttl_hours == 24
    assert "meet.jit.si" in isolated.allowed_video_domain_list


def test_production_settings_reject_insecure_defaults():
    """Garante que o modo produção bloqueia segredo de desenvolvimento ou cookie inseguro."""
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env="production")

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_env="production",
            debug=False,
            cookie_secure=True,
            secret_key="dev-secret-key-substituir-em-producao-min-32-chars",
        )