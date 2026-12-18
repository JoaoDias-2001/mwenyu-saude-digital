from pathlib import Path
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.core.database import build_engine

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_alembic_upgrade_head_and_downgrade_base(tmp_path: Path):
    """Valida execução real de migrações Alembic (upgrade head e downgrade base) em SQLite isolado."""
    db_file = tmp_path / "alembic_test.db"
    db_url = f"sqlite:///{db_file}"

    alembic_cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    alembic_cfg.attributes["database_url"] = db_url

    command.upgrade(alembic_cfg, "head")

    engine = build_engine(db_url)
    try:
        with engine.connect() as conn:
            version = conn.execute(text("SELECT version_num FROM alembic_version;")).scalar()
            assert version == "20261218_0001"
    finally:
        engine.dispose()

    command.downgrade(alembic_cfg, "base")

    engine = build_engine(db_url)
    try:
        with engine.connect() as conn:
            version_after = conn.execute(text("SELECT version_num FROM alembic_version;")).scalar()
            assert version_after is None
    finally:
        engine.dispose()