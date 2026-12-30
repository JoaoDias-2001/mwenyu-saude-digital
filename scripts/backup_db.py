"""Backup consistente da base de dados SQLite (Online Backup API, compatível com WAL).

Funcionalidades (CP09 — Fase 10):
- Copia atómica usando sqlite3.Connection.backup() (sem corrupção de ficheiros WAL).
- Verifica PRAGMA integrity_check e PRAGMA foreign_key_check no backup gerado.
- Calcula digest SHA-256 e grava manifesto de verificação (.sha256 e .meta.json).
- Aplica rotação controlada conforme BACKUP_RETENTION_COUNT sem apagar backups activos.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

from app.core.config import settings

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def resolve_sqlite_path(database_url: str) -> Path:
    prefix = "sqlite:///"
    if not database_url.startswith(prefix):
        raise ValueError(f"Apenas URLs sqlite:/// são suportadas neste script: {database_url}")
    raw_path = database_url[len(prefix) :]
    if raw_path == ":memory:":
        raise ValueError("Não é possível efectuar backup de uma base de dados :memory:.")
    p = Path(raw_path)
    return p if p.is_absolute() else (PROJECT_ROOT / p).resolve()


def compute_file_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_sqlite_integrity(db_path: Path) -> tuple[str, int, str | None]:
    conn = sqlite3.connect(str(db_path))
    try:
        integrity = conn.execute("PRAGMA integrity_check;").fetchone()[0]
        fk_violations = len(conn.execute("PRAGMA foreign_key_check;").fetchall())
        alembic_ver = None
        has_alembic = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='alembic_version';"
        ).fetchone()
        if has_alembic:
            row = conn.execute("SELECT version_num FROM alembic_version;").fetchone()
            alembic_ver = row[0] if row else None
        return str(integrity), fk_violations, alembic_ver
    finally:
        conn.close()


def create_sqlite_backup(
    *,
    source_db_path: Path,
    backup_dir: Path,
    retain_count: int | None = None,
) -> dict:
    if not source_db_path.exists():
        raise FileNotFoundError(f"Base de dados de origem não encontrada: {source_db_path}")

    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_file = backup_dir / f"mwenyu_backup_{ts}.db"

    src_conn = sqlite3.connect(f"file:{source_db_path}?mode=ro", uri=True)
    dst_conn = sqlite3.connect(str(backup_file))
    try:
        src_conn.backup(dst_conn)
        dst_conn.commit()
    finally:
        dst_conn.close()
        src_conn.close()

    integrity, fk_violations, alembic_version = verify_sqlite_integrity(backup_file)
    if integrity != "ok" or fk_violations != 0:
        backup_file.unlink(missing_ok=True)
        raise RuntimeError(
            f"Falha na verificação de integridade do backup (integrity={integrity}, fk_violations={fk_violations})."
        )

    sha256_hex = compute_file_sha256(backup_file)
    sha_file = backup_file.with_suffix(".db.sha256")
    sha_file.write_text(f"{sha256_hex}  {backup_file.name}\n", encoding="utf-8", newline="\n")

    meta = {
        "backup_file": backup_file.name,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "size_bytes": backup_file.stat().st_size,
        "sha256": sha256_hex,
        "integrity_check": integrity,
        "foreign_key_violations": fk_violations,
        "alembic_version": alembic_version,
    }
    meta_file = backup_file.with_suffix(".db.meta.json")
    meta_file.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    # Rotação controlada
    max_keep = retain_count if retain_count is not None else settings.backup_retention_count
    all_backups = sorted(backup_dir.glob("mwenyu_backup_*.db"))
    if max_keep > 0 and len(all_backups) > max_keep:
        for obsolete in all_backups[: len(all_backups) - max_keep]:
            obsolete.unlink(missing_ok=True)
            obsolete.with_suffix(".db.sha256").unlink(missing_ok=True)
            obsolete.with_suffix(".db.meta.json").unlink(missing_ok=True)

    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Executa backup consistente da base de dados SQLite MWENYU.")
    parser.add_argument("--source", type=str, default=None, help="Caminho da BD SQLite de origem.")
    parser.add_argument("--backup-dir", type=str, default=str(PROJECT_ROOT / "backups"), help="Directório de destino.")
    parser.add_argument("--retain", type=int, default=None, help="Número máximo de backups a reter.")
    args = parser.parse_args(argv)

    source_path = Path(args.source).resolve() if args.source else resolve_sqlite_path(settings.database_url)
    meta = create_sqlite_backup(
        source_db_path=source_path,
        backup_dir=Path(args.backup_dir).resolve(),
        retain_count=args.retain,
    )
    print(f"[OK] Backup consistente criado: {meta['backup_file']} ({meta['size_bytes']} bytes)")
    print(f"     SHA-256: {meta['sha256']}")
    print(f"     Integridade: {meta['integrity_check']} | FK violations: {meta['foreign_key_violations']} | Alembic: {meta['alembic_version']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
