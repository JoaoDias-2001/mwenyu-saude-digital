# Módulo E — Sincronização Offline e Continuidade Operacional (CP08)

**Estado:** Protótipo Académico (`DEMO_ACADEMIC_MODE=true`)  
**Migration Alembic:** `20261227_0007_cp08_offline_sync.py` (revisão `20261227_0007`, anterior `20261227_0006`)  
**Padrão Arquitectural:** *Local-First controlado para operações autorizadas + Server-Authoritative para validação, integridade e confirmação.*

---

## 1. Arquitectura PWA e Política de Cache (`manifest.webmanifest` & `/sw.js`)

* **Manifesto PWA (`/manifest.webmanifest`):** define `name`, `short_name`, `start_url`, `scope`, `display: "standalone"`, `theme_color: "#0F6B5B"` e ícones locais (`icon-192.png`, `icon-512.png`, `mwenyu-icon.svg`).
* **Service Worker (`/sw.js` com `Service-Worker-Allowed: /`):**
  * **Cache First** exclusivamente para assets estáticos locais (`/static/*`, `/manifest.webmanifest`).
  * **Network First** com fallback `/offline` apenas para a estrutura pública (`/` e `/offline`).
  * **Network Only obrigatório** para todas as rotas sensíveis/autenticadas (`/api/*`, `/auth*`, `/profile*`, `/patient*`, `/professional*`, `/admin*`, `/triage*`, `/appointments*`, `/vaccination*`, `/epidemiology*`).
  * **Bloqueio de cache privada (`CT-OFF-17`):** qualquer resposta com `Cache-Control: no-store`, `private` ou `Set-Cookie` é rejeitada pela função `isSafeToCacheResponse()`.
  * **Actualizações seguras:** a remoção de caches HTTP obsoletas em `activate` **nunca** altera IndexedDB; a aplicação anuncia nova versão via banner `#mw-sw-update-banner` sem interromper sincronizações em curso.

---

## 2. Armazenamento Local (`IndexedDB` + Web Crypto AES-GCM)

Localizado em `app/static/js/offline/`:
* **`crypto-store.js`:** cifra payloads de operações e rascunhos com `AES-GCM` 256 bits usando uma `CryptoKey` não-extraível (`extractable: false`) por utilizador em `mwenyu_keystore_v1` (zero chaves fixas no JS; zero uso de `localStorage`/`sessionStorage`). Em caso de ausência da chave, a operação não é descartada silenciosamente — passa a `NEEDS_REVIEW` (`LOCAL_KEY_UNAVAILABLE`).
* **`db.js` (`mwenyu_offline_v1`):**
  * `outbox_operations`: fila persistente indexada por `user_scope`, `[user_scope, status]` e `idempotency_key`.
  * `drafts`: rascunhos provisórios (ex.: rascunho de triagem sem resultado clínico local).
  * `sync_metadata`: timestamps e estado de sincronização por utilizador.
  * `sync_conflicts`: registo de conflitos devolvidos pelo servidor para decisão explícita.
  * Sanitização automática `scrubForbiddenFields()` impede persistência local de `password`, `csrf_token`, `session_token`, `qr_token`, `raw_token` e `token_hash` (`CT-OFF-18`).
  * Gestão de quotas (`QuotaExceededError` → `STORAGE_QUOTA_EXCEEDED`) e `navigator.storage.persist()` (`CT-OFF-19`).

### Riscos Residuais Documentados (Fase 10)
A cifragem local via Web Crypto reduz exposição casual em repouso, mas **não** substitui protecção contra XSS na mesma origem nem protege contra acesso físico a um dispositivo desbloqueado. Em dispositivos partilhados, o isolamento por `user_scope` impede a visualização ou sincronização de filas entre contas distintas (`CT-OFF-10`).

---

## 3. Outbox, Motor de Sincronização e Contrato de Backend

* **Estados locais (`outbox.js`):** `PENDING`, `SYNCING`, `RETRYING`, `SYNCED`, `CONFLICT`, `REJECTED`, `NEEDS_REVIEW`. Uma operação `SYNCED` nunca regride para `PENDING`.
* **Motor (`sync-engine.js`):**
  * Confirma conectividade real via `GET /api/v1/sync/ping` (não confia isoladamente em `navigator.onLine`).
  * Exclusividade multi-aba via `navigator.locks.request("mwenyu-sync-lock", { ifAvailable: true })`.
  * Backoff exponencial com jitter (máx. 5 tentativas), respeito por `Retry-After` em HTTP `429` e suspensão imediata em HTTP `401` (sessão expirada — `CT-OFF-11`).
* **Backend (`app/api/v1/sync/`, `app/services/sync/`):**
  * `GET /api/v1/sync/ping`, `GET /api/v1/sync/status`, `POST /api/v1/sync/push` (sessão `HttpOnly` + `X-CSRF-Token` + rate-limit `429` + `Cache-Control: no-store, private`).
  * **Tabela `sync_operation_receipts` (`SyncOperationReceipt`):** `UNIQUE(user_id, idempotency_key)` + `payload_hash` SHA-256 (nunca duplica payloads clínicos nem expõe conteúdo clínico em `AuditLog`). Repetições idênticas devolvem `replayed=true`; reutilização da chave com payload diferente devolve `CONFLICT` (`IDEMPOTENCY_KEY_PAYLOAD_MISMATCH`).
  * **Política de conflitos (`conflict_service.py`):** sem `last-write-wins` em dados clínicos. Conflitos de horário (`APPOINTMENT_SLOT_UNAVAILABLE`), duplicação vacinal (`VACCINATION_DUPLICATE_OR_CONFLICT`) ou divergência de estado (`APPOINTMENT_STATE_DIVERGED` / `DEPENDENCY_NOT_SATISFIED`) são sinalizados para revisão explícita.

---

## 4. Operações Estritamente Online (Proibidas Offline)

1. Autenticação, registo e alteração de credenciais (`CP02`).
2. Avaliação definitiva de triagem pelo `TriageEngine` (`CP04`).
3. Confirmação definitiva de marcações e videoconferências (`CP05`).
4. Verificação de carteira vacinal por QR Code e confirmação oficial de doses (`CP06` / `ADR-008`).
5. Consultas e exportações agregadas epidemiológicas actualizadas (`CP07`).

---

## 5. Rastreabilidade (`CT-OFF-01` a `CT-OFF-20`)

Validadas integralmente em `tests/test_migrations.py`, `tests/test_sync_backend_cp08.py` e `tests/test_pwa_and_offline_cp08.py`, mantendo a regressão integral dos CP01–CP07.
