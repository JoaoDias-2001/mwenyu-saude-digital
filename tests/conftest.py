from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.database import build_engine, get_db
from app.main import create_app
import app.models  # noqa: F401
from app.models.base import Base


@pytest.fixture
def db_session(tmp_path: Path):
    """Cria uma base de dados SQLite isolada em ficheiro temporário (modo WAL + FK)."""
    db_file = tmp_path / "test_mwenyu.db"
    test_engine = build_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(bind=test_engine)

    TestingSessionLocal = sessionmaker(
        bind=test_engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )

    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        test_engine.dispose()


@pytest.fixture
def client(db_session):
    """Cliente HTTP de testes com injecção da base de dados isolada."""
    app = create_app()

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()