# Arquitectura de Segurança, Inventário de Activos e Modelo de Ameaças (CP09)

**Estado:** Protótipo Académico (`DEMO_ACADEMIC_MODE=true`)  
**Metodologia de Análise de Risco:** **STRIDE** (Microsoft Threat Modeling) combinada com matriz de severidade **OWASP Risk Rating Methodology v4** (Probabilidade × Impacto → Crítica / Alta / Média / Baixa / Informativa) e verificação contra **OWASP ASVS v4.0.3 (Nível 2)**.  
**Data da Auditoria:** 30 de Dezembro de 2026

---

## 1. Inventário de Activos e Classificação da Informação (Fase 1.1 & 1.2)

### Níveis de Classificação Operacional
| Nível | Definição | Regras de Acesso, Transmissão, Armazenamento e Eliminação |
|---|---|---|
| **Pública** | Página inicial, manifesto PWA, assets estáticos (Bootstrap, HTMX, Chart.js), documentação pública. | Acesso aberto; Cache API permitida para assets versionados; integridade por SHA-256 (`VENDOR_MANIFEST.md`). |
| **Interna** | Catálogo de unidades sanitárias, catálogos sintéticos `DEMO_ACADEMICO`, códigos de erro técnicos, metadados de versão. | Acesso autenticado; alterações restritas a `ADMIN` ou gestor autorizado com registo em `AuditLog`. |
| **Confidencial** | Contas de utilizadores, contactos, cédulas profissionais, chaves/segredos (`SECRET_KEY`), sessões, recibos de sincronização, backups e logs de auditoria. | Menor privilégio; `Cache-Control: no-store, private`; Argon2id para palavras-passe; SHA-256 para tokens; exclusão de logs/URLs; backups verificados por SHA-256. |
| **Sensível — Saúde** | Respostas/resultados de triagem (CP04), consultas e mensagens assíncronas (CP05), registos vacinais e carteiras digitais (CP06), ocorrências desidentificadas e indicadores epidemiológicos (CP07), rascunhos locais IndexedDB (CP08). | Separação lógica estrita (Admin sem acesso clínico individual automático); HTTPS obrigatório em produção; `no-store, private`; **Network Only** no Service Worker; supressão estatística (`k=5` + complementar); dados desidentificados **não** são tratados como anónimos absolutos. |

### Inventário dos 18 Activos Críticos
1. **Contas de utilizadores (`users`)** — Confidencial.
2. **Credenciais e sessões (`password_hash`, `user_sessions`)** — Confidencial (Argon2id + SHA-256).
3. **Perfis de pacientes (`patient_profiles`)** — Confidencial / Sensível — Saúde.
4. **Perfis profissionais (`professional_profiles`)** — Confidencial (`is_verified` controla acesso clínico).
5. **Sessões e respostas de triagem (`triage_sessions`, `triage_answers`)** — Sensível — Saúde.
6. **Resultados e regras de triagem (`triage_results`, `triage_rules`)** — Sensível — Saúde / Interna.
7. **Registos e correcções vacinais (`vaccination_records`, `vaccination_record_corrections`)** — Sensível — Saúde.
8. **Carteira vacinal digital (`UI-PAT-09`)** — Sensível — Saúde.
9. **Tokens QR (`qr_access_tokens`)** — Confidencial (256 bits; apenas SHA-256 persistido; TTL 24 h; `Referrer-Policy: no-referrer`).
10. **Consultas e ligações de vídeo (`appointments`)** — Sensível — Saúde (lista branca HTTPS ADR-006 + CSP escopada).
11. **Mensagens privadas (`consultation_messages`)** — Sensível — Saúde (participantes exclusivos; anti-XSS; excluídas de `AuditLog`).
12. **Ocorrências e indicadores epidemiológicos (`epidemiology_*`)** — Sensível — Saúde / Confidencial (RBAC explícito `EpidemiologyAccessGrant` + supressão `k` + complementar).
13. **Registos de auditoria (`audit_logs`)** — Confidencial (append-only na aplicação; sem segredos nem payloads clínicos completos).
14. **Dados e fila local IndexedDB (`mwenyu_offline_v1`, `mwenyu_keystore_v1`)** — Sensível — Saúde (isolado por `user_scope`, cifrado com Web Crypto `AES-GCM` 256, zero credenciais/QR).
15. **Chaves e segredos de aplicação (`SECRET_KEY`, `.env`, `CryptoKey`)** — Confidencial (nunca no Git; `validate_production_guardrails`).
16. **Backups SQLite (`backups/mwenyu_backup_*.db` + `.sha256`)** — Sensível — Saúde / Confidencial (fora do Git; integridade SHA-256).
17. **Código-fonte e dependências (`requirements.txt`, `app/static/vendor/`)** — Interna (SBOM CycloneDX 1.5, `pip-audit`, `bandit`).
18. **Infraestrutura e serviços externos (Render.com, GitHub, Jitsi Meet)** — Interna / Confidencial (avaliados na Fase 13 em `docs/18`).

---

## 2. Modelo de Ameaças e Matriz de Rastreabilidade (Fase 1.3 & 1.4)

| ID | Ameaça (STRIDE) | Activo / Entrada | Controlos Existentes + Reforço CP09 | Teste / Evidência | Risco Residual |
|---|---|---|---|---|---|
| **TH-01** | Roubo / Brute force / Credential stuffing *(Spoofing)* | `users`, `/auth/login` | Argon2id (`t=3, m=64MB, p=2`), bloqueio por conta (`423`), **rate limiting por IP (`429 Retry-After`)**, mensagens genéricas. | `test_auth.py`, `CT-SEC-01` | Baixo (sem MFA ainda; ver Secção 4) |
| **TH-02** | Session Fixation / Roubo de sessão *(Spoofing)* | `user_sessions`, cookies | Rotação pós-login, `HttpOnly`, `SameSite=Lax`, `Secure` em produção, timeout inactividade (30 min) e absoluto (8 h), revogação no logout/suspensão. | `test_security_cp02.py`, `CT-SEC-02`, `CT-SEC-03` | Baixo |
| **TH-03** | Escalada vertical / horizontal & IDOR *(Elevation / Info Disclosure)* | Todas as rotas autenticadas e APIs | RBAC `require_roles`, `is_verified=True` obrigatório, `enforce_patient_access`, vínculo assistencial, `EpidemiologyAccessGrant` explícito, Admin sem acesso clínico individual. | `test_permissions.py`, `CT-SEC-04`, `CT-SEC-05`, `CT-SEC-13` | Baixo |
| **TH-04** | SQL Injection *(Tampering)* | Filtros e pesquisas SQL | SQLAlchemy 2 ORM / Core com parâmetros vinculados; zero concatenação SQL. | `CT-SEC-08` | Muito Baixo |
| **TH-05** | XSS *(Tampering / Info Disclosure)* | Templates Jinja2, HTMX, IndexedDB, Chart.js | Auto-escape Jinja2, CSP restrita (`script-src 'self'`, `form-action 'self'`, zero inline scripts/styles), `textContent`/`createElement` (zero `innerHTML` em JS offline). | `test_ux_cp03.py`, `test_appointments_cp05.py`, `CT-SEC-07`, `CT-SEC-10` | Baixo |
| **TH-06** | CSRF *(Tampering)* | Mutações HTML e `/api/v1/sync/push` | Token CSRF 256 bits por sessão comparado em tempo constante (`hmac.compare_digest`) + `SameSite=Lax`. | `test_security_cp02.py`, `CT-SEC-06` | Muito Baixo |
| **TH-07** | SSRF / Links maliciosos *(Spoofing / Info Disclosure)* | `video_meeting_url` (CP05) | Validação estrita `https://` porta 443, lista branca `ALLOWED_VIDEO_DOMAINS`, rejeição de IPs/credenciais/subdomínios falsos, zero pedidos HTTP externos pelo servidor. | `test_services_cp05.py`, `docs/13` | Muito Baixo |
| **TH-08** | Mass Assignment *(Tampering)* | Formulários e `/api/v1/sync/push` | Pydantic com validação explícita e `ConfigDict(extra="forbid")` em `SyncPushRequest` / `SyncOperationItemInput` (`422`). | `CT-SEC-09` | Muito Baixo |
| **TH-09** | Exposição / Reutilização de Tokens QR *(Info Disclosure)* | `qr_access_tokens`, `/professional/qr*` | 256 bits, apenas SHA-256 na BD, TTL 24 h, revogação imediata, apenas Profissional verificado, `Referrer-Policy: no-referrer`, `no-store`, `QR_VERIFY` obrigatório, PIN terceiros bloqueado, filtro de redacção em logs. | `test_vaccination_cp06.py`, `CT-SEC-14`, `CT-SEC-18` | Baixo |
| **TH-10** | Abuso de Sincronização Offline / Conflitos / Cache Privada *(Tampering / Disclosure)* | `/api/v1/sync/push`, `/sw.js`, IndexedDB | Revalidação de sessão/RBAC/CSRF no push, `UNIQUE(user_id, idempotency_key)` + `payload_hash`, rate-limit `429`, **Network Only** no SW para rotas privadas, isolamento por `user_scope` + `AES-GCM`. | `test_sync_backend_cp08.py`, `test_pwa_and_offline_cp08.py`, `CT-SEC-15`–`17` | Médio-Baixo (dispositivo físico desbloqueado) |
| **TH-11** | Exposição de Segredos / Logs / Stack Traces *(Info Disclosure)* | `.env`, logs Uvicorn/App, erros HTTP 500 | `.gitignore` protege `.env` e `*.db`, `SensitiveDataRedactionFilter` global, handler `500` genérico, `openapi_url=None` em produção, `scan_secrets()` = 0. | `CT-SEC-12`, `CT-SEC-18`, `CT-SEC-21` | Baixo |
| **TH-12** | Corrupção / Perda de Backups *(Denial of Service)* | `mwenyu.db`, `backups/` | SQLite Online Backup API (WAL-safe), SHA-256 + `PRAGMA integrity_check` + `foreign_key_check`, restauração verificada aborta em divergência de hash. | `CT-SEC-19`, exercício real documentado | Médio (plano gratuito Render usa disco efémero) |
| **TH-13** | Dependências Vulneráveis *(Cadeia de Fornecimento)* | `requirements.txt`, `app/static/vendor/` | `pip-audit`, `bandit`, `scripts/security_audit.py`, SBOM CycloneDX 1.5, assets frontend locais com SHA-256. | `docs/19`, `CT-SEC-20` | Baixo após actualização controlada |

---

## 3. Matriz Consolidada de Permissões RBAC (Fase 3.3)

| Recurso / Operação | Visitante | Paciente | Profissional Não Verificado | Profissional Verificado | Administrador |
|---|---|---|---|---|---|
| Perfil próprio e Consentimentos | Não | Sim | Sim | Sim | Sim |
| Perfil clínico de terceiros (`/api/v1/patients/{id}/profile`) | Não | Não (403) | Não (403) | Apenas com vínculo assistencial | **Não (403)** |
| Triagem de sintomas (CP04) | Não | Própria | Não (403) | Revisão na unidade autorizada | **Não (403)** |
| Teleconsultas e Mensagens (CP05) | Não | Próprias consultas | Não (403) | Própria agenda e consultas atribuídas | **Não (403)** |
| Catálogo Vacinal (CP06) | Não | Leitura | Leitura | Leitura | Gestão versionada (`DEMO_ACADEMICO`) |
| Carteira Vacinal e Doses (CP06) | Não | Própria + declaração não verificada | Não (403) | Vínculo assistencial (registo/correcção) | **Não (403)** |
| Verificação QR Code (ADR-008) | Não (303) | Não (403) | Não (403) | **Sim (`QR_VERIFY` obrigatório)** | **Não (403)** |
| Registo de Ocorrência Epidemiológica (CP07) | Não | Não (403) | Não (403) | Sim (desidentificada) | Não (403) |
| Painel / API / CSV Epidemiológico (CP07) | Não | Não (403) | Não (403) | Apenas com `EpidemiologyAccessGrant` activo | Apenas com `EpidemiologyAccessGrant` activo |
| Gestão de Contas, Verificação, Unidades e Auditoria | Não | Não (403) | Não (403) | Não (403) | Sim (Auditoria somente leitura) |
| Sincronização Offline (`/api/v1/sync/push`) | Não (401) | Apenas operações próprias permitidas | Rejeita operações clínicas (403) | Apenas operações permitidas ao perfil | Apenas operações permitidas |

---

## 4. Política de Sessões, Segredos e Avaliação de Autenticação Multifactor (MFA — Fase 2.4)

* **Política de Sessões e Segredos:** `SECRET_KEY` gerada com >= 32 caracteres aleatórios por ambiente (nunca partilhada entre dev e produção); rotação semestral ou imediata após incidente; gestor de segredos recomendado em produção (variáveis encriptadas no provedor ou cofre institucional).
* **Avaliação Formal de MFA (Administradores e Profissionais Verificados):**
  * **Necessidade:** Alta para contas privilegiadas (`ADMIN` e `PROFESSIONAL` com acesso a carteiras vacinais, triagens e painel epidemiológico) antes da passagem a produção com dados reais.
  * **Método Proposto:** **TOTP (RFC 6238)** com aplicações autenticadoras offline (compatível com baixa conectividade em Angola, sem dependência de SMS) + 8 códigos de recuperação de uso único armazenados como hash Argon2id/SHA-256.
  * **Protecção contra Reutilização:** registo da janela temporal (`last_totp_step`) para impedir *replay* do mesmo código de 6 dígitos na janela de 30 s.
  * **Estado e Risco Residual:** **Fora do âmbito do CP09** (exige migration adicional de campos MFA e interface de recuperação segura, evitando introdução apressada de mecanismo incompleto). Risco residual classificado como **Médio** em protótipo académico e **Bloqueador** antes de entrada em produção real (`PV-06`).

---

## 5. Registo Formal de Vulnerabilidades e Correcções (Fase 15)

| ID | Severidade | Componente | Descrição | Estado & Correcção |
|---|---|---|---|---|
| **SEC-01** | Média | `app/main.py` | `/openapi.json` permanecia activo com `DEBUG=false` e faltava handler `500` sem *stack trace*. | **Resolvido** (`openapi_url=None` em prod + `unhandled_exception_handler`, testado em `CT-SEC-21`). |
| **SEC-02** | Média | `app/main.py`, `app/core/config.py` | Faltavam `Permissions-Policy`, `HSTS` condicional, `form-action 'self'` e `CORSMiddleware` restrito. | **Resolvido** (testado em `CT-SEC-10`, `CT-SEC-11`). |
| **SEC-03** | Média | `app/schemas/sync/schemas.py` | Schemas de sincronização aceitavam campos extra silenciosamente. | **Resolvido** (`ConfigDict(extra="forbid")`, testado em `CT-SEC-09`). |
| **SEC-04** | Alta | `app/core/logging.py` | Ausência de filtro transversal de redacção de tokens/cookies/passwords nos logs. | **Resolvido** (`SensitiveDataRedactionFilter` global, testado em `CT-SEC-18`). |
| **SEC-05** | Alta | `app/routers/auth.py`, `app/core/rate_limit.py` | Ausência de rate limiting por IP no endpoint `/auth/login`. | **Resolvido** (`429 Retry-After` + `LOGIN_RATE_LIMITED`, testado em `CT-SEC-01`). |
| **SEC-06** | Alta | `scripts/backup_db.py`, `scripts/restore_db.py` | Ausência de backup consistente WAL e verificação de restauração. | **Resolvido** (exercício real + `CT-SEC-19`). |
| **SEC-07** | Média | `scripts/fetch_vendor_assets.py` (`Bandit B310`) | Uso de `urllib.request.urlopen` sem validação explícita de esquema. | **Resolvido** (substituído por `httpx` com validação obrigatória `https://`). |
| **SEC-08** | Média | `scripts/start_cloud.py` (`Bandit B104`) | Bind `0.0.0.0` hardcoded no código de arranque. | **Resolvido** (default `127.0.0.1`; `HOST=0.0.0.0` explícito apenas em `render.yaml`). |
| **SEC-09** | Alta | `requirements.txt` (`pip-audit`) | CVEs reportados em `jinja2 3.1.5`, `python-multipart 0.0.20`, `starlette 0.41.3`, `pytest 8.3.4` e `pillow 13.0.0` (transitiva não utilizada em runtime). | **Resolvido** (`pillow` removido; actualizados `fastapi 0.170.6`, `starlette 1.11.2`, `jinja2 3.1.6`, `python-multipart 0.0.37`, `pytest 9.2.0`; reauditoria `pip-audit -r requirements.txt`: `No known vulnerabilities found`, `bandit -r app scripts -ll -q`: `0 Medium / 0 High`). |
