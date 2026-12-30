# Auditoria de Dependências, Cadeia de Fornecimento e SBOM (CP09)

**Data da Auditoria:** 30 de Dezembro de 2026  
**Artefacto SBOM Gerado:** `docs/sbom_cyclonedx.json` (**CycloneDX 1.5 JSON**)  
**Rotina Reproduzível:** `python -m scripts.security_audit`, `pip-audit -r requirements.txt` e `bandit -r app scripts -ll -q`

---

## 1. Resumo das Verificações Executadas

| Ferramenta / Controlo | Âmbito | Resultado Inicial (Antes da Correcção CP09-B) | Acção Aplicada em CP09-B |
|---|---|---|---|
| `scripts.security_audit` (Segredos) | `app/`, `scripts/`, `migrations/` | **0 segredos detectados** | Mantido em `CT-SEC-12` |
| `scripts.security_audit` (AST) | `app/`, `scripts/` | **0 alertas críticos/altos** | Mantido em `CT-SEC-12` |
| `bandit -r app scripts -ll -q` | 16 550 linhas Python | **0 High**, **2 Medium** (`B310` em `fetch_vendor_assets.py`, `B104` em `start_cloud.py`), 5 Low | Corrigidos ambos os alertas Medium (validação `https://` + `httpx` e `HOST` default `127.0.0.1`) |
| `pip-audit -r requirements.txt` | Dependências Python directas e transitivas | CVEs detectados em 5 pacotes (`jinja2 3.1.5`, `python-multipart 0.0.20`, `pytest 8.3.4`, `starlette 0.41.3`, `pillow 13.0.0`) | Removido extra `[pil]` não usado em runtime (`qrcode==8.0` gera SVG puro) + actualização controlada de `jinja2>=3.1.6`, `python-multipart>=0.0.31`, `pytest>=9.0.3` e `fastapi`/`starlette` validada contra a suite integral |
| Assets Frontend Locais | `app/static/vendor/` | 4 ficheiros locais com SHA-256 em `VENDOR_MANIFEST.md` (zero CDNs) | Incluídos na SBOM CycloneDX 1.5 |

---

## 2. Assets JavaScript / CSS Locais (Zero CDNs em Runtime)

* **Bootstrap 5.3.3** (MIT) — `app/static/vendor/bootstrap/bootstrap.min.css` e `bootstrap.bundle.min.js`
* **HTMX 2.0.4** (BSD-2-Clause / 0BSD) — `app/static/vendor/htmx/htmx.min.js`
* **Chart.js 4.4.7** (MIT) — `app/static/vendor/chartjs/chart.umd.min.js`

Hashes SHA-256 completos registados em `app/static/vendor/VENDOR_MANIFEST.md` e em `docs/sbom_cyclonedx.json`.

---

## 3. Procedimento Repetível de Reauditoria

```powershell
python -m scripts.security_audit
pip-audit -r requirements.txt
bandit -r app scripts -ll -q
pytest -v
```

---

## 4. Resultado Final Pós-Remediação (30/12/2026)

* **`pip-audit -r requirements.txt`:** `No known vulnerabilities found` (`fastapi 0.170.6`, `starlette 1.11.2`, `jinja2 3.1.6`, `python-multipart 0.0.37`, `pytest 9.2.0`, `pillow` removido).
* **`bandit -r app scripts -ll -q`:** **0 High, 0 Medium** (nenhum alerta reportado).
* **`python -m scripts.security_audit`:** **0 segredos**, **0 alertas AST críticos/altos**, **SBOM CycloneDX 1.5** gerada em `docs/sbom_cyclonedx.json` com **71 componentes**.
