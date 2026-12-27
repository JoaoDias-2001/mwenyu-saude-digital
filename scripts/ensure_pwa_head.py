"""Garante <link rel="manifest"> e <meta name="theme-color"> em app/templates/layouts/base.html sem alterar a estrutura existente."""

from __future__ import annotations

from pathlib import Path

BASE_HTML = Path(__file__).resolve().parent.parent / "app" / "templates" / "layouts" / "base.html"


def ensure_pwa_head() -> bool:
    if not BASE_HTML.exists():
        raise FileNotFoundError(f"Ficheiro não encontrado: {BASE_HTML}")

    content = BASE_HTML.read_text(encoding="utf-8")
    changed = False

    inject_lines: list[str] = []
    if 'href="/manifest.webmanifest"' not in content:
        inject_lines.append('  <link rel="manifest" href="/manifest.webmanifest">')
    if 'name="theme-color"' not in content:
        inject_lines.append('  <meta name="theme-color" content="#0F6B5B">')

    if inject_lines and "</head>" in content:
        snippet = "\n".join(inject_lines) + "\n</head>"
        content = content.replace("</head>", snippet, 1)
        BASE_HTML.write_text(content, encoding="utf-8", newline="\n")
        changed = True

    return changed


def main() -> int:
    changed = ensure_pwa_head()
    if changed:
        print("[OK] Metadados PWA adicionados a app/templates/layouts/base.html.")
    else:
        print("[OK] app/templates/layouts/base.html já contém os metadados PWA.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
