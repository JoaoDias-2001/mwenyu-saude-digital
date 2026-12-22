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

CP04_EXPECTED_TABLES = {
    "triage_rules",
    "triage_sessions",
    "triage_answers",
    "triage_results",
}

CP05_EXPECTED_TABLES = {
    "professional_availabilities",
    "appointments",
    "consultation_messages",
}


def test_alembic_upgrade_head_and_downgrade_base(tmp_path: Path):
    """Valida upgrade completo (CP01 -> CP02 -> CP04 -> CP05) e reversão passo a passo."""
    db_file = tmp_path / "alembic_test.db"
    db_url = f"sqlite:///{db_file}"

    alembic_cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    alembic_cfg.attributes["database_url"] = db_url

    # 1. Upgrade até ao head (CP05)
    command.upgrade(alembic_cfg, "head")

    engine = build_engine(db_url)
    try:
        with engine.connect() as conn:
            version = conn.execute(text("SELECT version_num FROM alembic_version;")).scalar()
            assert version == "20261222_0004"
            tables = set(inspect(conn).get_table_names())
            assert CP02_EXPECTED_TABLES.issubset(tables)
            assert CP04_EXPECTED_TABLES.issubset(tables)
            assert CP05_EXPECTED_TABLES.issubset(tables)
            assert conn.execute(text("PRAGMA integrity_check;")).scalar() == "ok"
    finally:
        engine.dispose()

    # 2. Downgrade incremental para o CP04
    command.downgrade(alembic_cfg, "20261221_0003")
    engine = build_engine(db_url)
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version;")).scalar() == "20261221_0003"
            tables_cp04 = set(inspect(conn).get_table_names())
            assert CP05_EXPECTED_TABLES.isdisjoint(tables_cp04)
            assert CP04_EXPECTED_TABLES.issubset(tables_cp04)
    finally:
        engine.dispose()

    # 3. Downgrade incremental para o CP02
    command.downgrade(alembic_cfg, "20261221_0002")
    engine = build_engine(db_url)
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version;")).scalar() == "20261221_0002"
            tables_cp02 = set(inspect(conn).get_table_names())
            assert CP04_EXPECTED_TABLES.isdisjoint(tables_cp02)
            assert CP02_EXPECTED_TABLES.issubset(tables_cp02)
    finally:
        engine.dispose()

    # 4. Downgrade incremental para o CP01 e base
    command.downgrade(alembic_cfg, "20261218_0001")
    engine = build_engine(db_url)
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version;")).scalar() == "20261218_0001"
            assert CP02_EXPECTED_TABLES.isdisjoint(set(inspect(conn).get_table_names()))
    finally:
        engine.dispose()

    command.downgrade(alembic_cfg, "base")
    engine = build_engine(db_url)
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version;")).scalar() is None
    finally:
        engine.dispose()