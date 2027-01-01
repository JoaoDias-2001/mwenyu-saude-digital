# Relatório Final de Validação Integral e Garantia de Qualidade (CP10)

**Documento:** `docs/12_RELATORIO_VALIDACAO_CP10.md`  
**Data da Validação:** 30 de Dezembro de 2026  
**Classificação Formal:** **APROVADO COM RESERVAS** *(100% da suite automatizada aprovada — 116/116 testes verdes, 0 defeitos críticos, 0 defeitos altos; reservas menores e pendências externas explicitamente inventariadas nas Secções 23 e 24)*

---

## 1. Identificação do Projecto

* **Plataforma:** MWENYU Saúde Digital (Protótipo Académico TFC — `DEMO_ACADEMIC_MODE=true`)
* **Âmbito Validado:** Integração transversal dos checkpoints **CP01 a CP09** (Fundação, Autenticação/RBAC, Design System/UX, Triagem Determinística, Telemedicina, Catálogo/Carteira Vacinal + QR Code ADR-008, Vigilância Epidemiológica Agregada, PWA/Sincronização Offline e Endurecimento de Segurança/Conformidade).
* **Restrição de Dados:** 100% dos testes e exercícios executados exclusivamente com dados sintéticos em bases SQLite temporárias isoladas. Nenhum dado real de paciente foi utilizado.

---

## 2. Versão e Commit Avaliados

* **Versão da Aplicação:** `0.1.0`
* **Branch:** `main` (`origin/main`)
* **Commit de Baseline (entrada CP10):** `d8c5cc6` (`cp09: endurecimento de seguranca, rate-limit, redacao logs, cors/hsts, backups, sbom e conformidade`)
* **Revisão Alembic Validada:** `20261227_0007 (head)` (cadeia linear `20261218_0001` → `20261227_0007`, 23 tabelas).
* **Commit Final do CP10:** registado e sincronizado no GitHub após validação integral dos 116 testes.

---

## 3. Ambiente de Testes

* **Sistema Operativo:** Windows (`win32`, PowerShell / ambiente virtual `.venv` isolado)
* **Runtime Python:** `3.12.10`
* **Framework e Stack Principal:** `fastapi 0.170.6`, `starlette 1.11.2`, `uvicorn 0.34.0`, `sqlalchemy 2.0.36`, `alembic 1.14.0`, `pydantic 2.10.4`, `jinja2 3.1.6`, `python-multipart 0.0.37`, `argon2-cffi 23.1.0`, `qrcode 8.0` (SVG puro), `httpx 0.28.1`
* **Ferramentas de Validação e Segurança:** `pytest 9.2.0`, `pytest-cov 7.1.0`, `coverage 7.18.1`, `pip-audit 2.10.1`, `bandit 1.9.4`, `scripts/cp10_validation_runner.py`, `scripts/security_audit.py`
* **Assets Frontend Locais (zero CDNs):** Bootstrap `5.3.3`, HTMX `2.0.4`, Chart.js `4.4.7` (todos verificados por SHA-256 em `app/static/vendor/VENDOR_MANIFEST.md`).
* **Isolamento:** cada teste Pytest executa em base SQLite temporária independente (`tmp_path`) com `_env_file=None` nos guardrails de produção e limpeza dos limitadores de taxa.

---

## 4. Resumo da Suite Pytest

| Fase de Execução | Comando | Total | Passou | Falhou | Ignorados | Erros | Warnings |
|---|---|---|---|---|---|---|---|
| **Baseline (Fase 0)** | `pytest -ra --strict-markers` | 112 | **112** | 0 | 0 | 0 | 1 (`StarletteDeprecationWarning`) |
| **Pós-CP10-A/B (Final)** | `pytest -ra --strict-markers --cov=app` | **116** | **116** | **0** | **0** | **0** | 1 (`StarletteDeprecationWarning`) |

*Nota sobre o único warning:* `StarletteDeprecationWarning` emitido por `starlette.testclient` acerca do cliente de testes `httpx` (impacta apenas a infra de testes, sem qualquer impacto em runtime).

---

## 5. Resultados por Grupo de Testes (23 Ficheiros)

| Ficheiro de Teste | Módulo / Checkpoint | Testes | Estado |
|---|---|---|---|
| `tests/test_health.py` | CP01 Fundação / Saúde | 6 | **PASSOU** |
| `tests/test_migrations.py` | CP01–CP08 Migrations Alembic | 1 | **PASSOU** |
| `tests/test_models_cp02.py`, `test_security_core_cp02.py`, `test_security_cp02.py`, `test_services_cp02.py`, `test_auth.py`, `test_permissions.py`, `test_admin_and_consents.py` | CP02 Autenticação, RBAC, Sessões, Consentimentos | 36 | **PASSOU** |
| `tests/test_ux_cp03.py` | CP03 Design System, UX e Acessibilidade | 7 | **PASSOU** |
| `tests/test_triage_cp04.py` | CP04 Triagem Determinística | 9 | **PASSOU** |
| `tests/test_models_cp05.py`, `test_services_cp05.py`, `test_appointments_cp05.py` | CP05 Telemedicina e Mensagens | 26 | **PASSOU** |
| `tests/test_models_cp06.py`, `test_services_cp06.py`, `test_vaccination_cp06.py` | CP06 Vacinação e QR Code ADR-008 | 10 | **PASSOU** |
| `tests/test_epidemiology_core_cp07.py`, `test_epidemiology_http_cp07.py` | CP07 Vigilância Epidemiológica | 5 | **PASSOU** |
| `tests/test_sync_backend_cp08.py`, `test_pwa_and_offline_cp08.py` | CP08 PWA, IndexedDB e Sync | 5 | **PASSOU** |
| `tests/test_security_hardening_cp09.py` | CP09 Segurança, CORS/HSTS, Backups, SBOM | 7 | **PASSOU** |
| `tests/test_validation_e2e_cp10.py` | CP10 E2E Multi-Perfil, `CT-INT`, `SIM-NET`, `CT-UX` | 4 | **PASSOU** |
| **TOTAL** | **CP01 a CP10** | **116** | **PASSOU (100%)** |

---

## 6. Resultados de `CT-AUT` (Autenticação — CP02)

* **CT-AUT-01 (Registo com consentimento + Argon2id + AuditLog):** **PASSOU** (`test_auth.py`, `test_security_core_cp02.py`, `test_services_cp02.py`).
* **CT-AUT-02 (Rejeição sem consentimento):** **PASSOU** (`test_auth.py`).
* **CT-AUT-03 (Cookies `HttpOnly`/`SameSite=Lax`, rotação pós-login e logout revogável):** **PASSOU** (`test_security_cp02.py`).
* **CT-AUT-04 (Bloqueio temporário após 5 falhas + `LOGIN_FAILED` + rate-limit IP `429`):** **PASSOU** (`test_auth.py`, `test_security_hardening_cp09.py`).
* **CT-AUT-05 (Profissional não verificado impedido de acções clínicas):** **PASSOU** (`test_permissions.py`, `test_vaccination_cp06.py`, `test_epidemiology_http_cp07.py`).

---

## 7. Resultados de `CT-PERM` (Permissões e Anti-IDOR — CP02–CP09)

* **CT-PERM-01 (Isolamento horizontal Paciente A vs. Paciente B — IDOR → 403 + AuditLog):** **PASSOU** (`test_permissions.py`, `test_triage_cp04.py`, `test_appointments_cp05.py`, `test_vaccination_cp06.py`).
* **CT-PERM-02 (Paciente bloqueado de `/admin/*` e registo vacinal oficial → 403):** **PASSOU** (`test_permissions.py`, `test_vaccination_cp06.py`).
* **CT-PERM-03 (Administrador bloqueado de dados clínicos individuais e mensagens privadas → 403):** **PASSOU** (`test_permissions.py`, `test_security_hardening_cp09.py`, `test_validation_e2e_cp10.py`).
* **CT-PERM-04 (Profissional sem vínculo assistencial bloqueado → 403):** **PASSOU** (`test_vaccination_cp06.py`, `test_appointments_cp05.py`).
* **CT-PERM-05 (Anónimo redireccionado `303` em web e `401` em `/api/v1/*`):** **PASSOU** (`test_permissions.py`, `test_epidemiology_http_cp07.py`, `test_sync_backend_cp08.py`).

---

## 8. Resultados de `CT-TRI` (Triagem de Sintomas — CP04)

* **CT-TRI-01 a CT-TRI-06:** **PASSOU** (`tests/test_triage_cp04.py` — 9 testes aprovados: classificação determinística reproduzível, precedência de sinais de perigo `URGENTE`, aviso não diagnóstico + `rule_snapshot_version`, versionamento de regras sem mutação histórica, revisão profissional preservando prioridade original, rejeição de submissões incompletas e rotulagem `DEMO_ACADEMICO`). *Pendência externa preservada: `PV-01`.*

---

## 9. Resultados de `CT-TEL` e `CT-COM` (Telemedicina e Comunicação — CP05)

* **CT-TEL-01 a CT-TEL-05:** **PASSOU** (`tests/test_models_cp05.py`, `tests/test_services_cp05.py`, `tests/test_appointments_cp05.py` — 26 testes aprovados: bloqueio de sobreposição de disponibilidade, pedido `REQUESTED`, prevenção transaccional de dupla marcação com conflito `409`, validação estrita HTTPS/domínios autorizados ADR-006 e cancelamento/reagendamento com libertação de slot).
* **CT-COM-01 a CT-COM-03:** **PASSOU** (mensagens assíncronas cronológicas entre participantes autorizados, bloqueio em consultas canceladas/terceiros, separação de observações clínicas e orientações ao paciente).

---

## 10. Resultados de `CT-VAC` e `CT-QR` (Vacinação e QR Code — CP06)

* **CT-VAC-01 a CT-VAC-04:** **PASSOU** (`tests/test_models_cp06.py`, `tests/test_services_cp06.py`, `tests/test_vaccination_cp06.py`, `tests/test_validation_e2e_cp10.py` — registo profissional com `next_due_date`, protecção contra duplicação, visão cronológica do paciente e separação estrita de declarações não verificadas; snapshot imutável após versionamento do catálogo). *Pendência externa preservada: `PV-02`.*
* **CT-QR-01 a CT-QR-04:** **PASSOU** (QR em SVG puro contendo apenas URL + token opaco de 256 bits, apenas SHA-256 na BD, acesso exclusivo a profissional verificado com registo obrigatório `QR_VERIFY`, expiração/revogação imediata, `Referrer-Policy: no-referrer` e `Cache-Control: no-store, private`).
* **CT-QR-05 (Rate limiting dedicado em `/professional/qr/verify`):** **NÃO TESTADO** — registado como defeito/lacuna média controlada **`DEF-CP10-04`** (ver Secção 23).

---

## 11. Resultados de `CT-EPI` (Vigilância Epidemiológica — CP07)

* **CT-EPI-01 a CT-EPI-05 (e extensões `CT-EPI-06..11`):** **PASSOU** (`tests/test_epidemiology_core_cp07.py`, `tests/test_epidemiology_http_cp07.py` — separação rigorosa `TRIAGE` vs. `SUSPECT` vs. `CONFIRMED`, filtros combinados, comparação descritiva temporal, ausência de PII em JSON/CSV, supressão primária `k=5` + **supressão complementar**, recuo geográfico automático, anti-CSV Formula Injection, RBAC explícito via `EpidemiologyAccessGrant` e Chart.js 4.4.7 local). *Pendência externa preservada: `PV-03`.*

---

## 12. Resultados de `CT-SYNC` (Sincronização Offline — CP08)

* **CT-SYNC-01 a CT-SYNC-07:** **PASSOU** (`tests/test_sync_backend_cp08.py`, `tests/test_pwa_and_offline_cp08.py`, `tests/test_validation_e2e_cp10.py`):
  * Outbox IndexedDB + cifragem Web Crypto `AES-GCM` 256 isolada por `user_scope`, sem persistência de passwords/tokens/QR.
  * `POST /api/v1/sync/push` transaccional, revalidação de sessão/CSRF/RBAC, resposta idempotente `ALREADY_SYNCED` (corrigida em `DEF-CP10-01`), conflito HTTP `409` estruturado sem sobrescrita silenciosa (`SyncConflictService`), preservação da fila em HTTP `401`, **Network Only** no Service Worker para rotas clínicas e limpeza local no logout (`bindLogoutCleanup()`, corrigida em `DEF-CP10-02`).

---

## 13. Resultados de `CT-SEG` (Segurança — CP02 & CP09)

* **CT-SEG-01 a CT-SEG-07 (e `CT-SEC-01..22`):** **PASSOU** (`tests/test_security_core_cp02.py`, `tests/test_security_cp02.py`, `tests/test_security_hardening_cp09.py` — Argon2id, expiração/rotação de sessões, CSRF em tempo constante, anti-XSS/CSP, anti-SQLi, anti-Mass Assignment `422`, `AuditLog` append-only, `SensitiveDataRedactionFilter` global, CORS restrito, HSTS condicional, `Permissions-Policy`, `no-store, private` e guardrails de produção).

---

## 14. Resultados de `CT-INT` (Integridade Transaccional e SQLite — CP01–CP10)

* **CT-INT-01 (`PRAGMA foreign_keys = ON` impede órfãos):** **PASSOU** (`tests/test_validation_e2e_cp10.py`).
* **CT-INT-02 (Rollback integral em falha intermédia de transacção composta):** **PASSOU** (`tests/test_validation_e2e_cp10.py`).
* **CT-INT-03 (`PRAGMA integrity_check = ok` após escritas concorrentes WAL + backup/restauro):** **PASSOU** (`tests/test_validation_e2e_cp10.py`, `docs/cp10_metrics_evidence.json`).

---

## 15. Resultados de `CT-UX` (Responsividade, Acessibilidade e PT-PT — CP03 & CP10)

* **CT-UX-01 a CT-UX-04:** **PASSOU (Validação Automatizada / Estrutural)** (`tests/test_ux_cp03.py` — 7 testes + `tests/test_validation_e2e_cp10.py`): confirmados `lang="pt-PT"`, viewport mobile, landmarks semânticos (`<main id="conteudo-principal">`), navegação inferior móvel (`mw-bottom-nav`), anúncios `aria-live="polite"`, ausência de CDNs externos, ausência de inline scripts/styles e ausência de tracebacks técnicos crus.
* **Nota de Transparência (`DEF-CP10-05`):** o pacote `playwright` não está instalado no ambiente `.venv`, pelo que a auditoria visual por renderização real em `360×800`, `768×1024` e `1366×768` e a navegação por teclado (`Tab`/`Shift+Tab`/`Enter`/`Escape`) permanecem dependentes de confirmação manual no navegador (protocolo reproduzível já suportado localmente via `uvicorn` e em HTTPS no Render).

---

## 16. Resultados de `SIM-NET-01` a `SIM-NET-06` (Conectividade Limitada)

| Cenário | Evidência Automatizada (Backend + Contrato + Assets) | Estado | Nota de Execução |
|---|---|---|---|
| **SIM-NET-01** (Ligação lenta 400 kbps / 600 ms) | Payloads HTML leves (`4.43 KB` a `7.01 KB`, todas as rotas críticas `< 100 KB`), zero CDNs externos, latência local `p50 < 9 ms` (`test_validation_e2e_cp10.py`, `cp10_metrics_evidence.json`). | **PASSOU** *(com nota `DEF-CP10-05`)* | Throttling visual DevTools a confirmar no roteiro de demonstração manual. |
| **SIM-NET-02** (Interrupção súbita) | Service Worker serve `/offline` como fallback de navegação; `outbox.js` e `ui-sync.js` preservam rascunhos cifrados em IndexedDB (`test_pwa_and_offline_cp08.py`). | **PASSOU** *(com nota `DEF-CP10-05`)* | Validado estruturalmente e nos módulos JS; verificação visual em DevTools Offline recomendada na demo. |
| **SIM-NET-03** (Recuperação automática) | `pwa-bootstrap.js` escuta eventos `online`/`visibilitychange` + `sync-engine.js` valida `/api/v1/sync/ping` e executa `syncNow()` com `navigator.locks`. | **PASSOU** *(com nota `DEF-CP10-05`)* | Fluxo de backend e gatilhos cliente verificados. |
| **SIM-NET-04** (3 operações acumuladas) | Lote com 3 operações encadeadas por `depends_on` (1 declaração vacinal + 2 mensagens) sincronizado na ordem exacta sem perdas nem duplicações (`test_validation_e2e_cp10.py`). | **PASSOU** | Evidência reproduzível completa (central + contrato). |
| **SIM-NET-05** (Reenvio duplicado) | Reenvio do mesmo lote devolve `status="SYNCED"`, `replayed=True`, `result_code="ALREADY_SYNCED"` e mantém exactamente 1 cópia na BD (`test_validation_e2e_cp10.py`). | **PASSOU** | Corrigido e validado (`DEF-CP10-01`). |
| **SIM-NET-06** (Conflito de agendamento) | Paciente B reserva slot online; sincronização do Paciente A devolve `status="CONFLICT"`, `http_status=409`, `APPOINTMENT_SLOT_UNAVAILABLE`, sem dupla marcação, seguida de nova submissão bem-sucedida em slot alternativo (`test_validation_e2e_cp10.py`). | **PASSOU** | Evidência reproduzível completa. |

---

## 17. Resultados das Migrations Alembic

Executado em base SQLite temporária isolada via `python -m scripts.cp10_validation_runner` e `tests/test_migrations.py`:
* **Ciclo `upgrade head` (`CP01 → CP08`):** **PASSOU** (`20261227_0007`, 23 tabelas criadas).
* **Ciclo `downgrade -1` → `upgrade head`:** **PASSOU** (`20261227_0007 → 20261227_0006 → 20261227_0007`).
* **Ciclo completo `downgrade base`:** **PASSOU** (`tests/test_migrations.py`).
* **Cabeças únicas (`alembic heads`):** `20261227_0007 (head)` — zero cabeças duplicadas.
* **Pragmas verificados:** `journal_mode = wal`, `PRAGMA foreign_keys = 1`, `PRAGMA integrity_check = ok`, `PRAGMA foreign_key_check = 0` violações.

---

## 18. Resultados do Backup e Restauro

* **Exercício 1 (Base local em CP09):** `mwenyu_backup_20261230T130641Z.db` (`430 080 bytes`), SHA-256 validado, restauração isolada `integrity_check = ok`, `0` violações FK, `Alembic = 20261227_0007`.
* **Exercício 2 (Base sintética isolada em CP10 — `scripts/cp10_validation_runner.py`):** backup consistente criado via Online Backup API, restaurado em `cp10_restored.db` com `SHA-256 validado = True` e `integrity_check = ok` (`docs/cp10_metrics_evidence.json`).
* **Exercício 3 (Adulteração de 1 byte — `CT-SEC-19`):** restauração abortada com `ValueError: SHA-256 divergente`.

---

## 19. Resultados das Simulações e Auditorias de Segurança

* **`pip-audit -r requirements.txt`:** `No known vulnerabilities found` (0 CVEs).
* **`bandit -r app scripts -ll -q`:** **0 High, 0 Medium**.
* **`python -m scripts.security_audit`:** **0 segredos** no código, **0 alertas AST críticos/altos**, **SBOM CycloneDX 1.5** gerada em `docs/sbom_cyclonedx.json` (71 componentes).
* **Regressão de Segurança (`CT-SEC-01..22`):** 100% aprovada sem desactivação de controlos após as integrações do CP10.

---

## 20. Resultados de Desempenho e Estabilidade

Medições reais recolhidas em ambiente isolado por `python -m scripts.cp10_validation_runner` (`docs/cp10_metrics_evidence.json`). Como `docs/03_REQUISITOS_NAO_FUNCIONAIS.md` não fixa metas numéricas absolutas em milissegundos (exige páginas leves e sem CDNs em `RNF-UX-04`), apresentam-se os valores reais medidos e metas propostas para referência futura:

| Endpoint | Amostras | p50 (ms) | p95 (ms) | Máx (ms) | Payload (KB) | Meta Proposta (Referência Futura) |
|---|---|---|---|---|---|---|
| `GET /` | 15 | `7.80` | `8.67` | `117.71` | `7.01` | p95 < 150 ms; payload < 50 KB |
| `GET /offline` | 15 | `7.57` | `8.25` | `24.99` | `6.33` | p95 < 150 ms; payload < 50 KB |
| `GET /auth/login` | 15 | `8.13` | `13.78` | `28.27` | `4.43` | p95 < 150 ms; payload < 50 KB |
| `GET /manifest.webmanifest` | 15 | `6.82` | `9.85` | `10.11` | `0.85` | p95 < 50 ms; payload < 5 KB |
| `GET /sw.js` | 15 | `5.88` | `6.35` | `7.01` | `5.98` | p95 < 50 ms; payload < 20 KB |
| `GET /api/v1/health` | 15 | `7.77` | `9.30` | `18.98` | `0.19` | p95 < 50 ms; payload < 2 KB |

* **Concorrência controlada (4 workers × 20 pedidos `GET /api/v1/health`):** `20/20 HTTP 200` em `162.57 ms` (`0` erros).
* **Consumo de memória (`tracemalloc`):** actual `1.62 MB` | pico `2.10 MB`.
* **Gargalos identificados:** custo esperado de CPU/memória no Argon2id (`64 MB`, `t=3`) durante picos simultâneos de login (comportamento propositado de segurança); recomenda-se monitorização de concorrência de escritas SQLite antes de escalar para múltiplas instâncias.

---

## 21. Cobertura de Código (`pytest-cov`)

*Nota de rigor:* 100% da suite aprovada **não** equivale a 100% de cobertura de linhas. A cobertura real medida sobre `app/` com `pytest --cov=app --cov-report=term-missing` é de **85%** (`6 474` statements, `978` linhas não exercitadas — evoluindo de `1 001` linhas não exercitadas no baseline).

* **Áreas com cobertura elevada (90%–100%):** modelos ORM (`app/models/*` 99%–100%), `app/api/v1/sync/router.py` (100%), `app/core/database.py` (100%), `app/services/audit_service.py` (100%), `app/services/epidemiology/export_service.py` (100%), `app/core/config.py` (99%), `app/core/security.py` (95%), `app/main.py` (94%), `app/services/epidemiology/privacy_service.py` (92%), `app/services/epidemiology/aggregation_service.py` (92%), `app/core/permissions.py` (91%), `app/services/triage/engine.py` (90%), `app/services/telemedicine/service.py` (90%).
* **Áreas críticas candidatas a reforço futuro:** ramificações de erro HTTP/HTML em `app/routers/appointments.py` (54%), `app/routers/vaccination.py` (56%), `app/routers/epidemiology/router.py` (58%), além de caminhos alternativos de `app/services/sync/conflict_service.py` (73%) e `app/services/vaccination/catalog_service.py` (73%).

---

## 22. Matriz de Rastreabilidade Actualizada

A matriz bidireccional completa foi actualizada com base exclusivamente em evidências reproduzíveis em **`docs/08_MATRIZ_DE_RASTREABILIDADE.md`**, mapeando `OBJ-01..06`, todos os grupos de requisitos `RF-*`/`RNF-*`, entidades reais, checkpoints `CP01–CP10` e os 23 ficheiros de teste.

---

## 23. Inventário de Defeitos (Fase 9)

| ID | Data | Módulo / Requisito | Descrição | Severidade | Causa / Correcção | Teste de Regressão | Estado |
|---|---|---|---|---|---|---|---|
| **DEF-CP10-01** | 30/12/2026 | `MOD-SYNC` (`SIM-NET-05`, `CT-SYNC-03`) | Replay idempotente devolvia `replayed=true` mas mantinha `result_code` original em vez de `ALREADY_SYNCED`. | Média | Actualizado `_receipt_to_result()` em `app/services/sync/sync_service.py` via `scripts/apply_cp10_sync_fixes.py`. | `test_sim_net_01_to_06_network_and_sync_contracts` | **RESOLVIDO** |
| **DEF-CP10-02** | 30/12/2026 | `MOD-SYNC` (`CT-SYNC-06`, `RNF-OFF-04`) | Formulário de logout não disparava limpeza de rascunhos locais e recibos sincronizados em IndexedDB. | Média | Adicionado `bindLogoutCleanup()` em `app/static/js/offline/pwa-bootstrap.js`. | `test_ct_ux_01_to_04_accessibility_structure_and_pt_pt_compliance` | **RESOLVIDO** |
| **DEF-CP10-03** | 30/12/2026 | `MOD-CORE` / `MOD-SYNC` (`CT-INT-01..03`, `SIM-NET-04`) | Faltavam testes automatizados dedicados de rollback composto, escrita concorrente WAL + restauro e lote offline de 3 operações ordenadas. | Média | Criado `tests/test_validation_e2e_cp10.py` e `scripts/cp10_validation_runner.py`. | `test_ct_int_01_02_03_*`, `test_sim_net_01_to_06_*`, `test_cp10_e2e_*` | **RESOLVIDO** |
| **DEF-CP10-04** | 30/12/2026 | `MOD-VACCINE` (`CT-QR-05`, `RNF-SEG-11`) | Endpoint `/professional/qr/verify` ainda não possui limitador de taxa HTTP `429` dedicado (diferente de `/auth/login` e `/api/v1/sync/push`). | **Média** | Mitigado parcialmente por acesso exclusivo a Profissional verificado (`is_verified=True`), tokens de 256 bits e auditoria obrigatória `QR_VERIFY`. **Decisão:** risco aceite no protótipo académico; correcção recomendada antes de piloto real. | Pendente de teste dedicado pós-CP10 | **ABERTO (Aceite com Mitigação)** |
| **DEF-CP10-05** | 30/12/2026 | `MOD-UX` / `MOD-SYNC` (`CT-UX-01..03`, `SIM-NET-01..03`) | Ausência de Playwright no ambiente `.venv` impede captura headless automatizada de overflow visual em `360×800`/`768×1024`/`1366×768` e throttling DevTools. | **Baixa** | Validado por testes estruturais/HTTP/JS (`test_ux_cp03.py`, `test_pwa_and_offline_cp08.py`, `test_validation_e2e_cp10.py`) + verificação manual em navegador/telemóvel. | Coberto estruturalmente; checklist manual em CP11 | **ABERTO (Aceite no Protótipo)** |

* **Defeitos Críticos abertos:** `0`
* **Defeitos Elevados (Altos) abertos:** `0`
* **Defeitos Médios abertos:** `1` (`DEF-CP10-04`, com mitigação e decisão formal documentada)
* **Defeitos Baixos abertos:** `1` (`DEF-CP10-05`, documentado)

---

## 24. Riscos Residuais e Pendências Externas

1. **Validações Clínicas e Epidemiológicas Externas (`docs/11_FICHA_VALIDACAO_CLINICA.md`):** `PV-01` (triagem), `PV-02` (calendário oficial PAV/MINSA) e `PV-03` (taxonomia epidemiológica, faixas etárias e limiar `k` definitivo) permanecem `PENDENTE DE VALIDAÇÃO` — o sistema opera estritamente em modo `DEMO_ACADEMICO`.
2. **Validação Jurídica e Institucional (`PV-06`):** parecer formal sobre **Lei n.º 22/11**, **Lei n.º 9/26**, notificação à APD, retenção definitiva e transferências internacionais (Render.com / `meet.jit.si`) permanece obrigatório antes de qualquer utilização com cidadãos reais.
3. **Pré-requisitos Operacionais de Produção Real:** implementação de MFA (TOTP RFC 6238) para `ADMIN` e `PROFESSIONAL`, disco persistente (substituindo disco efémero do plano gratuito do Render), rate-limiting dedicado em `/professional/qr/verify` (`DEF-CP10-04`) e definição institucional de RPO/RTO.

---

## 25. Conclusão Formal de Validação

Com **116/116 testes automatizados aprovados** (`0` falhas, `0` ignorados), **85%** de cobertura real de código, **0 defeitos críticos ou altos abertos**, integridade SQLite/WAL/FK e ciclo completo de migrations comprovados, exercício real de backup/restauro validado com SHA-256, **0 CVEs** em `pip-audit`, **0 alertas High/Medium** em `bandit` e **0 segredos** no código-fonte, o **CP10 — Testes, Validação Integral e Garantia de Qualidade** é formalmente classificado como **APROVADO COM RESERVAS** (reservas documentadas: `DEF-CP10-04`, `DEF-CP10-05` e pendências externas `PV-01`–`PV-03`/`PV-06`, sem qualquer impedimento técnico para a etapa académica final **CP11 — Finalização e Demonstração**).
