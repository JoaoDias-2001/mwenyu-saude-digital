from pathlib import Path
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from app.core.database import build_engine

PROJECT_ROOT = Path(__file__).resolve().parent.parent

CP02_EXPECTED_TABLES = {
    "health_units",
    "users",
    "patient_profiles",
    "professional_profiles",
    "consent_records",
    "audit_logs",
    "user_sessions",
}


def test_alembic_upgrade_head_and_downgrade_base(tmp_path: Path):
    """Valida upgrade completo (CP01 -> CP02), reversão para CP01 e reversão para base."""
    db_file = tmp_path / "alembic_test.db"
    db_url = f"sqlite:///{db_file}"

    alembic_cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    alembic_cfg.attributes["database_url"] = db_url

    # 1. Upgrade até ao head (CP02)
    command.upgrade(alembic_cfg, "head")

    engine = build_engine(db_url)
    try:
        with engine.connect() as conn:
            version = conn.execute(text("SELECT version_num FROM alembic_version;")).scalar()
            assert version == "20261221_0002"
            tables = set(inspect(conn).get_table_names())
            assert CP02_EXPECTED_TABLES.issubset(tables)
            assert conn.execute(text("PRAGMA integrity_check;")).scalar() == "ok"
    finally:
        engine.dispose()

    # 2. Downgrade incremental para o CP01
    command.downgrade(alembic_cfg, "20261218_0001")

    engine = build_engine(db_url)
    try:
        with engine.connect() as conn:
            version_cp01 = conn.execute(text("SELECT version_num FROM alembic_version;")).scalar()
            assert version_cp01 == "20261218_0001"
            tables_after_cp02_down = set(inspect(conn).get_table_names())
            assert CP02_EXPECTED_TABLES.isdisjoint(tables_after_cp02_down)
    finally:
        engine.dispose()

    # 3. Downgrade completo até base
    command.downgrade(alembic_cfg, "base")

    engine = build_engine(db_url)
    try:
        with engine.connect() as conn:
            version_after = conn.execute(text("SELECT version_num FROM alembic_version;")).scalar()
            assert version_after is None
    finally:
        engine.dispose()