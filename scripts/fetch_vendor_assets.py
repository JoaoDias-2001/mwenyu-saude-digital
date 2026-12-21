"""Descarrega e valida os assets frontend locais (Bootstrap 5.3.3 e HTMX 2.0.4).

Sem dependência de CDNs em runtime (RNF-UX-04). Utiliza apenas a biblioteca padrão Python.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import sys
import urllib.request

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VENDOR_DIR = PROJECT_ROOT / "app" / "static" / "vendor"


@dataclass(frozen=True)
class VendorAsset:
    name: str
    version: str
    license_name: str
    relative_path: str
    urls: tuple[str, ...]
    expected_prefix_tokens: tuple[str, ...]


ASSETS: tuple[VendorAsset, ...] = (
    VendorAsset(
        name="Bootstrap CSS",
        version="5.3.3",
        license_name="MIT",
        relative_path="bootstrap/bootstrap.min.css",
        urls=(
            "https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css",
            "https://unpkg.com/bootstrap@5.3.3/dist/css/bootstrap.min.css",
        ),
        expected_prefix_tokens=("Bootstrap", "v5.3.3"),
    ),
    VendorAsset(
        name="Bootstrap JS Bundle",
        version="5.3.3",
        license_name="MIT",
        relative_path="bootstrap/bootstrap.bundle.min.js",
        urls=(
            "https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js",
            "https://unpkg.com/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js",
        ),
        expected_prefix_tokens=("Bootstrap", "v5.3.3"),
    ),
    VendorAsset(
        name="HTMX",
        version="2.0.4",
        license_name="BSD-2-Clause (0BSD)",
        relative_path="htmx/htmx.min.js",
        urls=(
            "https://cdn.jsdelivr.net/npm/htmx.org@2.0.4/dist/htmx.min.js",
            "https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js",
        ),
        expected_prefix_tokens=("htmx",),
    ),
)


def _download_asset(asset: VendorAsset) -> tuple[bytes, str]:
    last_error: Exception | None = None
    for url in asset.urls:
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "MWENYU-Saude-Digital-Asset-Fetcher/1.0"},
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
            if len(data) < 1024:
                raise ValueError(f"Ficheiro demasiado pequeno ({len(data)} bytes) vindo de {url}")
            text_head = data[:512].decode("utf-8", errors="ignore")
            if not any(tok.lower() in text_head.lower() for tok in asset.expected_prefix_tokens):
                # Fallback: verificar no ficheiro inteiro para bundles minificados sem banner
                full_text = data.decode("utf-8", errors="ignore")
                if not any(tok.lower() in full_text.lower() for tok in asset.expected_prefix_tokens):
                    raise ValueError(f"Conteúdo inesperado obtido de {url}")
            return data, url
        except Exception as exc:
            last_error = exc
    raise RuntimeError(f"Falha ao descarregar {asset.name}: {last_error}")


def fetch_all() -> int:
    manifest_lines = [
        "# Inventário de Assets Frontend Locais (MWENYU Saúde Digital — CP03)",
        "",
        "Todos os ficheiros abaixo são servidos localmente a partir de `/static/vendor/`.",
        "Nenhuma página HTML da aplicação carrega scripts, estilos ou fontes de CDNs externos.",
        "",
        "| Biblioteca | Versão | Licença | Ficheiro Local | Tamanho (bytes) | SHA-256 | Origem |",
        "|---|---|---|---|---:|---|---|",
    ]

    for asset in ASSETS:
        dest = VENDOR_DIR / asset.relative_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        data, source_url = _download_asset(asset)
        dest.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        print(f"[OK] {asset.name} {asset.version} -> {dest.relative_to(PROJECT_ROOT)} ({len(data)} bytes)")
        manifest_lines.append(
            f"| {asset.name} | {asset.version} | {asset.license_name} | "
            f"`app/static/vendor/{asset.relative_path}` | {len(data)} | `{digest[:16]}...` | {source_url} |"
        )

    manifest_lines.extend(
        [
            "",
            "> **Nota:** Chart.js não é incluído no CP03; será adicionado localmente apenas no CP07.",
            "",
        ]
    )
    manifest_path = VENDOR_DIR / "VENDOR_MANIFEST.md"
    manifest_path.write_text("\n".join(manifest_lines), encoding="utf-8")
    print(f"[OK] Manifesto actualizado em {manifest_path.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(fetch_all())
    except Exception as exc:
        print(f"[ERRO] {exc}", file=sys.stderr)
        raise SystemExit(1)
