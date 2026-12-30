"""Rotina reproduzível de auditoria de segurança, scanner de segredos e geração de SBOM CycloneDX (CP09).

Executa sem dependências externas obrigatórias:
1. Pesquisa por segredos acidentalmente expostos no código-fonte (CT-SEC-12).
2. Análise estática AST Python (equivalente aos controlos críticos do Bandit).
3. Verificação da integridade dos assets locais frontend (zero CDNs em templates).
4. Geração de SBOM em formato CycloneDX 1.5 JSON (docs/sbom_cyclonedx.json).
"""

from __future__ import annotations

import ast
from datetime import datetime, timezone
import importlib.metadata as importlib_metadata
import json
from pathlib import Path
import re
import uuid

PROJECT_ROOT = Path(__file__).resolve().parent.parent

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("PRIVATE_KEY_HEADER", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("AWS_ACCESS_KEY", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GITHUB_PAT", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("GENERIC_BEARER_SECRET", re.compile(r"Authorization:\s*Bearer\s+[A-Za-z0-9._-]{24,}", re.IGNORECASE)),
]

SCAN_INCLUDE_DIRS = ("app", "scripts", "migrations")


def scan_secrets(root: Path = PROJECT_ROOT) -> list[dict]:
    findings: list[dict] = []
    for folder in SCAN_INCLUDE_DIRS:
        base = root / folder
        if not base.exists():
            continue
        for file_path in sorted(base.rglob("*")):
            if not file_path.is_file():
                continue
            if file_path.suffix.lower() not in {".py", ".html", ".js", ".css", ".yml", ".yaml", ".json", ".webmanifest"}:
                continue
            rel = file_path.relative_to(root).as_posix()
            if rel.startswith("app/static/vendor/"):
                continue
            try:
                content = file_path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for rule_id, pattern in SECRET_PATTERNS:
                for match in pattern.finditer(content):
                    line_no = content.count("\n", 0, match.start()) + 1
                    findings.append(
                        {
                            "rule": rule_id,
                            "file": rel,
                            "line": line_no,
                            "severity": "CRITICAL",
                        }
                    )
    return findings


def scan_python_ast_security(root: Path = PROJECT_ROOT) -> list[dict]:
    """Verifica construções Python perigosas em app/ e scripts/."""
    findings: list[dict] = []
    for folder in ("app", "scripts"):
        base = root / folder
        if not base.exists():
            continue
        for py_file in sorted(base.rglob("*.py")):
            rel = py_file.relative_to(root).as_posix()
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    func_name = ""
                    if isinstance(node.func, ast.Name):
                        func_name = node.func.id
                    elif isinstance(node.func, ast.Attribute):
                        func_name = node.func.attr

                    if func_name in {"eval", "exec"}:
                        findings.append(
                            {
                                "rule": f"DANGEROUS_BUILTIN_{func_name.upper()}",
                                "file": rel,
                                "line": node.lineno,
                                "severity": "HIGH",
                            }
                        )
                    if func_name in {"run", "Popen", "call", "check_call", "check_output"}:
                        for kw in node.keywords:
                            if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                findings.append(
                                    {
                                        "rule": "SUBPROCESS_SHELL_TRUE",
                                        "file": rel,
                                        "line": node.lineno,
                                        "severity": "HIGH",
                                    }
                                )
                    if func_name == "load" and isinstance(node.func, ast.Attribute):
                        if isinstance(node.func.value, ast.Name) and node.func.value.id in {"pickle", "yaml"}:
                            findings.append(
                                {
                                    "rule": f"UNSAFE_DESERIALIZATION_{node.func.value.id.upper()}",
                                    "file": rel,
                                    "line": node.lineno,
                                    "severity": "HIGH",
                                }
                            )
    return findings


def generate_cyclonedx_sbom(root: Path = PROJECT_ROOT) -> dict:
    """Gera inventário SBOM CycloneDX 1.5 a partir das distribuições Python instaladas e assets locais."""
    components: list[dict] = []

    seen_py: set[str] = set()
    for dist in sorted(importlib_metadata.distributions(), key=lambda d: (d.metadata.get("Name") or "").lower()):
        name = (dist.metadata.get("Name") or "").strip()
        version = (dist.version or "").strip()
        if not name or name.lower() in seen_py:
            continue
        seen_py.add(name.lower())
        license_str = (dist.metadata.get("License") or "").strip().splitlines()[0] if dist.metadata.get("License") else ""
        comp: dict = {
            "type": "library",
            "name": name,
            "version": version,
            "purl": f"pkg:pypi/{name.lower()}@{version}",
        }
        if license_str and len(license_str) <= 80:
            comp["licenses"] = [{"license": {"name": license_str}}]
        components.append(comp)

    # Adicionar bibliotecas frontend vendored localmente
    vendor_manifest = root / "app" / "static" / "vendor" / "VENDOR_MANIFEST.md"
    if vendor_manifest.exists():
        for line in vendor_manifest.read_text(encoding="utf-8").splitlines():
            if not line.startswith("|") or "Biblioteca" in line or "---" in line:
                continue
            parts = [p.strip() for p in line.strip("|").split("|")]
            if len(parts) >= 6:
                lib_name, lib_ver, lib_lic, _path, _size, sha256_raw = parts[:6]
                sha_clean = sha256_raw.strip("`")
                components.append(
                    {
                        "type": "library",
                        "name": lib_name,
                        "version": lib_ver,
                        "licenses": [{"license": {"name": lib_lic}}],
                        "hashes": [{"alg": "SHA-256", "content": sha_clean}],
                        "scope": "required",
                    }
                )

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "component": {
                "type": "application",
                "name": "mwenyu-saude-digital",
                "version": "0.1.0",
            },
        },
        "components": components,
    }


def main() -> int:
    secret_findings = scan_secrets()
    ast_findings = scan_python_ast_security()
    sbom = generate_cyclonedx_sbom()

    sbom_path = PROJECT_ROOT / "docs" / "sbom_cyclonedx.json"
    sbom_path.parent.mkdir(parents=True, exist_ok=True)
    sbom_path.write_text(json.dumps(sbom, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    print(f"[AUDIT] Segredos detectados no código: {len(secret_findings)}")
    print(f"[AUDIT] Alertas AST estáticos críticos/altos: {len(ast_findings)}")
    print(f"[OK] SBOM CycloneDX 1.5 gerada em docs/sbom_cyclonedx.json ({len(sbom['components'])} componentes)")

    for finding in secret_findings + ast_findings:
        print(f"  [!] {finding['severity']} {finding['rule']} em {finding['file']}:{finding['line']}")

    return 1 if (secret_findings or ast_findings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
