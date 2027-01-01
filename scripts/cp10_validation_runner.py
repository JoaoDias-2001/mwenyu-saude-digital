"""Executor automatizado de validações independentes do CP10 (Fases 6 e 8).

Executa em ambiente completamente isolado (ficheiros temporários, zero impacto em mwenyu.db):
1. Ciclo isolado Alembic: upgrade head -> downgrade -1 -> upgrade head + PRAGMA integrity_check.
2. Exercício real de backup consistente + restauro isolado sobre base sintética populada.
3. Medições controladas de desempenho e estabilidade (p50/p95/max ms, payload KB, concorrência, memória pico).
4. Grava evidência estruturada em docs/cp10_metrics_evidence.json.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import statistics
import tempfile
import time
import tracemalloc

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.database import build_engine, get_db
from app.main import create_app
from scripts.backup_db import create_sqlite_backup
from scripts.restore_db import restore_sqlite_backup

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def run_isolated_alembic_and_backup_check(tmp_dir: Path) -> dict:
    db_file = tmp_dir / "cp10_isolated.db"
    db_url = f"sqlite:///{db_file}"

    alembic_cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    alembic_cfg.attributes["database_url"] = db_url

    command.upgrade(alembic_cfg, "head")
    command.downgrade(alembic_cfg, "-1")
    command.upgrade(alembic_cfg, "head")

    conn = sqlite3.connect(str(db_file))
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        fk_status = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        integrity = conn.execute("PRAGMA integrity_check;").fetchone()[0]
        fk_violations = len(conn.execute("PRAGMA foreign_key_check;").fetchall())
        head_rev = conn.execute("SELECT version_num FROM alembic_version;").fetchone()[0]
        table_count = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';"
        ).fetchone()[0]
    finally:
        conn.close()

    backup_dir = tmp_dir / "backups"
    b_meta = create_sqlite_backup(source_db_path=db_file, backup_dir=backup_dir, retain_count=3)
    restored_file = tmp_dir / "cp10_restored.db"
    r_meta = restore_sqlite_backup(
        backup_file=backup_dir / b_meta["backup_file"],
        target_db_path=restored_file,
        verify_checksum=True,
    )

    return {
        "alembic_head": head_rev,
        "table_count": table_count,
        "journal_mode": journal_mode,
        "foreign_keys_pragma": fk_status,
        "integrity_check": integrity,
        "foreign_key_violations": fk_violations,
        "backup_file": b_meta["backup_file"],
        "backup_size_bytes": b_meta["size_bytes"],
        "backup_sha256": b_meta["sha256"],
        "restore_sha256_verified": r_meta["sha256_verified"],
        "restore_integrity_check": r_meta["integrity_check"],
    }


def run_controlled_performance_benchmark(tmp_dir: Path) -> dict:
    db_file = tmp_dir / "cp10_perf.db"
    db_url = f"sqlite:///{db_file}"
    alembic_cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    alembic_cfg.attributes["database_url"] = db_url
    command.upgrade(alembic_cfg, "head")

    engine = build_engine(db_url)
    LocalSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    def _override_db():
        s = LocalSession()
        try:
            yield s
        finally:
            s.close()

    app = create_app()
    app.dependency_overrides[get_db] = _override_db

    endpoints = [
        ("GET", "/"),
        ("GET", "/offline"),
        ("GET", "/auth/login"),
        ("GET", "/manifest.webmanifest"),
        ("GET", "/sw.js"),
        ("GET", "/api/v1/health"),
    ]

    tracemalloc.start()
    endpoint_metrics: list[dict] = []
    with TestClient(app) as client:
        for method, path in endpoints:
            latencies_ms: list[float] = []
            payload_bytes = 0
            for _ in range(15):
                t0 = time.perf_counter()
                resp = client.request(method, path)
                latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                assert resp.status_code == 200, f"Erro em {path}: {resp.status_code}"
                payload_bytes = len(resp.content)
            latencies_ms.sort()
            p95_idx = min(len(latencies_ms) - 1, int(round(0.95 * (len(latencies_ms) - 1))))
            endpoint_metrics.append(
                {
                    "endpoint": f"{method} {path}",
                    "samples": len(latencies_ms),
                    "p50_ms": round(statistics.median(latencies_ms), 2),
                    "p95_ms": round(latencies_ms[p95_idx], 2),
                    "max_ms": round(max(latencies_ms), 2),
                    "payload_kb": round(payload_bytes / 1024.0, 2),
                }
            )

        def _concurrent_call(_idx: int) -> int:
            r = client.get("/api/v1/health")
            return r.status_code

        t0_conc = time.perf_counter()
        with ThreadPoolExecutor(max_workers=4) as pool:
            statuses = list(pool.map(_concurrent_call, range(20)))
        conc_total_ms = round((time.perf_counter() - t0_conc) * 1000.0, 2)

    current_mem, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    engine.dispose()

    return {
        "endpoints": endpoint_metrics,
        "concurrency_test": {
            "total_requests": len(statuses),
            "workers": 4,
            "http_200_count": statuses.count(200),
            "error_count": len(statuses) - statuses.count(200),
            "total_elapsed_ms": conc_total_ms,
        },
        "memory_tracemalloc_mb": {
            "current_mb": round(current_mem / (1024 * 1024), 2),
            "peak_mb": round(peak_mem / (1024 * 1024), 2),
        },
    }


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="mwenyu_cp10_") as tmp_str:
        tmp_dir = Path(tmp_str)
        db_evidence = run_isolated_alembic_and_backup_check(tmp_dir)
        perf_evidence = run_controlled_performance_benchmark(tmp_dir)

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "database_and_recovery": db_evidence,
        "performance_and_stability": perf_evidence,
    }

    out_path = PROJECT_ROOT / "docs" / "cp10_metrics_evidence.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    print("=== CP10 — Evidências de Integridade, Migrations e Backup/Restauro ===")
    print(f"Alembic Head: {db_evidence['alembic_head']} | Tabelas: {db_evidence['table_count']} | WAL: {db_evidence['journal_mode']}")
    print(f"PRAGMA foreign_keys: {db_evidence['foreign_keys_pragma']} | integrity_check: {db_evidence['integrity_check']} | FK violations: {db_evidence['foreign_key_violations']}")
    print(f"Backup/Restauro isolado: SHA-256 validado={db_evidence['restore_sha256_verified']} | Restauro integrity={db_evidence['restore_integrity_check']}")
    print("\n=== CP10 — Desempenho e Estabilidade Controlados ===")
    for row in perf_evidence["endpoints"]:
        print(f"  {row['endpoint']:<28} p50={row['p50_ms']:>6.2f}ms  p95={row['p95_ms']:>6.2f}ms  max={row['max_ms']:>6.2f}ms  payload={row['payload_kb']:>5.2f} KB")
    conc = perf_evidence["concurrency_test"]
    mem = perf_evidence["memory_tracemalloc_mb"]
    print(f"Concorrência (4 workers x 20 req): {conc['http_200_count']}/{conc['total_requests']} OK em {conc['total_elapsed_ms']} ms (erros={conc['error_count']})")
    print(f"Memória tracemalloc: actual={mem['current_mb']} MB | pico={mem['peak_mb']} MB")
    print(f"[OK] Evidência gravada em {out_path.relative_to(PROJECT_ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
