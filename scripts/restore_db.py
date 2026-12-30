"""Restauração verificada de backup SQLite do MWENYU Saúde Digital (CP09 — Fase 10).

Validações obrigatórias antes e após a restauração:
1. Verifica o digest SHA-256 (.sha256) antes de aceitar o ficheiro de backup.
2. Verifica PRAGMA integrity_check e PRAGMA foreign_key_check.
3. Restaura usando SQLite Online Backup API para o destino (idealmente isolado primeiro).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sqlite3

from scripts.backup_db import compute_file_sha256, verify_sqlite_integrity


def restore_sqlite_backup(
    *,
    backup_file: Path,
    target_db_path: Path,
    verify_checksum: bool = True,
) -> dict:
    if not backup_file.exists():
        raise FileNotFoundError(f"Ficheiro de backup não encontrado: {backup_file}")

    actual_sha256 = compute_file_sha256(backup_file)
    if verify_checksum:
        sha_file = backup_file.with_suffix(".db.sha256")
        if not sha_file.exists():
            raise FileNotFoundError(
                f"Ficheiro de verificação SHA-256 ausente: {sha_file.name}"
            )
        expected_line = sha_file.read_text(encoding="utf-8").strip()
        expected_sha256 = expected_line.split()[0].strip().lower()
        if actual_sha256.lower() != expected_sha256:
            raise ValueError(
                "Falha de integridade criptográfica (SHA-256 divergente). Restauração abortada."
            )

    src_integrity, src_fk, src_alembic = verify_sqlite_integrity(backup_file)
    if src_integrity != "ok" or src_fk != 0:
        raise RuntimeError(
            f"Backup corrompido (integrity={src_integrity}, fk_violations={src_fk})."
        )

    target_db_path.parent.mkdir(parents=True, exist_ok=True)
    # Limpar ficheiros WAL/SHM antigos caso o destino esteja a ser substituído
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(target_db_path) + suffix)
        if sidecar.exists():
            sidecar.unlink()

    src_conn = sqlite3.connect(f"file:{backup_file}?mode=ro", uri=True)
    dst_conn = sqlite3.connect(str(target_db_path))
    try:
        src_conn.backup(dst_conn)
        dst_conn.commit()
    finally:
        dst_conn.close()
        src_conn.close()

    dst_integrity, dst_fk, dst_alembic = verify_sqlite_integrity(target_db_path)
    if dst_integrity != "ok" or dst_fk != 0:
        raise RuntimeError("Falha de integridade na base restaurada.")

    return {
        "backup_file": str(backup_file),
        "target_db_path": str(target_db_path),
        "sha256_verified": verify_checksum,
        "sha256": actual_sha256,
        "integrity_check": dst_integrity,
        "foreign_key_violations": dst_fk,
        "alembic_version": dst_alembic or src_alembic,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Restaura e valida um backup SQLite do MWENYU.")
    parser.add_argument("--backup", required=True, help="Caminho para o ficheiro mwenyu_backup_*.db")
    parser.add_argument("--target", required=True, help="Caminho da base de dados de destino")
    parser.add_argument("--skip-checksum", action="store_true", help="Ignorar validação do ficheiro .sha256")
    args = parser.parse_args(argv)

    result = restore_sqlite_backup(
        backup_file=Path(args.backup).resolve(),
        target_db_path=Path(args.target).resolve(),
        verify_checksum=not args.skip_checksum,
    )
    print(f"[OK] Base de dados restaurada em: {result['target_db_path']}")
    print(f"     SHA-256 validado: {result['sha256_verified']} ({result['sha256'][:16]}...)")
    print(f"     Integridade: {result['integrity_check']} | FK violations: {result['foreign_key_violations']} | Alembic: {result['alembic_version']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
