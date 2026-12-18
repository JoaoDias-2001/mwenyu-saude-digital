from collections.abc import Generator
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings


def _configure_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    """Activa integridade referencial, modo WAL e timeout em cada ligação SQLite."""
    timeout_ms = int(settings.sqlite_busy_timeout_ms)
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute(f"PRAGMA busy_timeout={timeout_ms};")
    finally:
        cursor.close()


def build_engine(database_url: str | None = None) -> Engine:
    """Constrói o engine SQLAlchemy 2 configurado para o URL especificado."""
    url = database_url or settings.database_url
    is_sqlite = url.startswith("sqlite")
    connect_args = {"check_same_thread": False} if is_sqlite else {}

    eng = create_engine(
        url,
        connect_args=connect_args,
        future=True,
        pool_pre_ping=True,
    )

    if is_sqlite:
        event.listen(eng, "connect", _configure_sqlite_pragmas)

    return eng


engine = build_engine()

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
    class_=Session,
)


def get_db() -> Generator[Session, None, None]:
    """Dependência FastAPI para gestão transaccional da sessão de base de dados."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()