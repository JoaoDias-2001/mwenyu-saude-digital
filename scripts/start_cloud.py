"""Script de arranque para deploy na nuvem (Render / Docker / VPS)."""

from __future__ import annotations

import os
import subprocess
import sys


def _run_module(module: str, *args: str, allow_conflict: bool = False) -> None:
    cmd = [sys.executable, "-m", module, *args]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.stdout:
        print(result.stdout.strip())
    if result.returncode != 0:
        stderr_text = (result.stderr or "").strip()
        if allow_conflict and "Já existe" in stderr_text:
            print(f"[INFO] {module}: registo inicial já existente.")
            return
        if stderr_text:
            print(stderr_text, file=sys.stderr)
        raise SystemExit(result.returncode)


def main() -> int:
    _run_module("alembic", "upgrade", "head")
    _run_module("scripts.seed_demo_triage_rules")
    _run_module("scripts.seed_demo_vaccines")
    _run_module("scripts.seed_demo_epidemiology")

    admin_phone = os.getenv("BOOTSTRAP_ADMIN_PHONE", "").strip()
    admin_password = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "").strip()
    if admin_phone and admin_password:
        admin_name = os.getenv("BOOTSTRAP_ADMIN_NAME", "Admin Demo MWENYU").strip()
        admin_email = os.getenv("BOOTSTRAP_ADMIN_EMAIL", "admin@mwenyu.local").strip()
        _run_module(
            "scripts.create_admin",
            "--full-name",
            admin_name,
            "--phone",
            admin_phone,
            "--email",
            admin_email,
            "--password",
            admin_password,
            allow_conflict=True,
        )

    # Segurança por defeito: loopback localmente; na nuvem (Render/Docker) configurar HOST explicitamente
    bind_host = os.getenv("HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = os.getenv("PORT", "8000").strip() or "8000"
    forwarded_ips = os.getenv("FORWARDED_ALLOW_IPS", "127.0.0.1").strip() or "127.0.0.1"

    os.execvp(
        sys.executable,
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            bind_host,
            "--port",
            port,
            "--proxy-headers",
            "--forwarded-allow-ips",
            forwarded_ips,
        ],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
