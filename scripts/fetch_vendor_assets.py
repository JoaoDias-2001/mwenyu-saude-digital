"""Descarrega assets frontend localmente (zero CDNs em runtime) e gera VENDOR_MANIFEST.md."""

from __future__ import annotations

import hashlib
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VENDOR_DIR = PROJECT_ROOT / "app" / "static" / "vendor"

ASSETS = [
    {
        "name": "Bootstrap CSS",
        "version": "5.3.3",
        "license": "MIT",
        "rel_path": "bootstrap/bootstrap.min.css",
        "urls": [
            "https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css",
            "https://unpkg.com/bootstrap@5.3.3/dist/css/bootstrap.min.css",
        ],
    },
    {
        "name": "Bootstrap JS Bundle",
        "version": "5.3.3",
        "license": "MIT",
        "rel_path": "bootstrap/bootstrap.bundle.min.js",
        "urls": [
            "https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js",
            "https://unpkg.com/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js",
        ],
    },
    {
        "name": "HTMX",
        "version": "2.0.4",
        "license": "BSD-2-Clause (0BSD)",
        "rel_path": "htmx/htmx.min.js",
        "urls": [
            "https://cdn.jsdelivr.net/npm/htmx.org@2.0.4/dist/htmx.min.js",
            "https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js",
        ],
    },
    {
        "name": "Chart.js",
        "version": "4.4.7",
        "license": "MIT",
        "rel_path": "chartjs/chart.umd.min.js",
        "urls": [
            "https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js",
            "https://unpkg.com/chart.js@4.4.7/dist/chart.umd.min.js",
        ],
    },
]


def _download_asset(urls: list[str]) -> tuple[bytes, str]:
    last_err: Exception | None = None
    with httpx.Client(
        timeout=30.0,
        follow_redirects=True,
        headers={"User-Agent": "MWENYU-Vendor-Fetcher/1.0"},
    ) as client:
        for url in urls:
            if not url.startswith("https://"):
                raise ValueError(f"Apenas URLs HTTPS são permitidas: {url}")
            try:
                resp = client.get(url)
                resp.raise_for_status()
                return resp.content, url
            except httpx.HTTPError as exc:
                last_err = exc
    raise RuntimeError(f"Falha ao descarregar asset de todas as fontes: {last_err}")


def main() -> int:
    manifest_lines = [
        "# Manifesto de Assets Locais (Zero CDNs em Runtime)",
        "",
        "| Biblioteca | Versão | Licença | Caminho Local | Tamanho (bytes) | SHA-256 |",
        "|---|---|---|---|---|---|",
    ]

    for asset in ASSETS:
        target = VENDOR_DIR / asset["rel_path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.stat().st_size > 1000:
            raw = target.read_bytes()
            status_tag = "OK (existente)"
        else:
            raw, _src = _download_asset(asset["urls"])
            target.write_bytes(raw)
            status_tag = "OK"

        digest = hashlib.sha256(raw).hexdigest()
        rel_display = target.relative_to(PROJECT_ROOT).as_posix()
        print(f"[{status_tag}] {asset['name']} {asset['version']} -> {rel_display} ({len(raw)} bytes)")
        manifest_lines.append(
            f"| {asset['name']} | {asset['version']} | {asset['license']} | "
            f"`{rel_display}` | {len(raw)} | `{digest}` |"
        )

    manifest_path = VENDOR_DIR / "VENDOR_MANIFEST.md"
    manifest_path.write_text("\n".join(manifest_lines) + "\n", encoding="utf-8", newline="\n")
    print(f"[OK] Manifesto actualizado em {manifest_path.relative_to(PROJECT_ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
