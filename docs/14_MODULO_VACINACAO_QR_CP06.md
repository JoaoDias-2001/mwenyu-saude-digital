# Módulo C — Catálogo de Vacinas, Carteira Vacinal Digital e QR Code (CP06)

**Estado:** Protótipo Académico (`DEMO_ACADEMIC_MODE=true`)  
**Migration Alembic:** `20261222_0005_cp06_vaccination_qr.py` (revisão `20261222_0005`, anterior `20261222_0004`)  
**Pendências Externas Preservadas:** `PV-02` (validação clínica do calendário vacinal angolano / PAV) e `PV-06` (enquadramento legal/MINSA).

---

## 1. Arquitectura e Modelos de Dados

* **`VaccineCatalog` (`vaccine_catalog`):** catálogo estruturado e versionado (`UNIQUE(code, version)`, `previous_version_id`). Alterações administrativas geram nova versão (`version + 1`) sem modificar retroactivamente registos vacinais já emitidos nem promover entradas para `VALIDADO_CLINICAMENTE`.
* **`VaccinationRecord` (`vaccination_records`):** registo rastreável de doses com snapshot imutável da entrada de catálogo (`vaccine_code_snapshot`, `vaccine_name_snapshot`, `vaccine_version_snapshot`, `vaccine_validation_status_snapshot`). Restrição `CHECK` na BD impede a promoção de declarações próprias (`PATIENT_DECLARED` / `DECLARED_UNVERIFIED`) a registos confirmados por profissionais (`PROFESSIONAL_CONFIRMED`).
* **`VaccinationRecordCorrection` (`vaccination_record_corrections`):** tabela append-only que guarda `previous_values_json`, `new_values_json`, profissional responsável e `reason` obrigatório (≥ 5 caracteres) em cada correcção de registo confirmado.
* **`QRAccessToken` (`qr_access_tokens` — docs/05 secção 3.14 / ADR-008):** armazena exclusivamente o hash `SHA-256` (64 chars hex) de tokens opacos de 256 bits, validade padrão 24 h (`QR_DEFAULT_TTL_HOURS=24`), revogação imediata e contador de verificações. Colunas de PIN de terceiros (`pin_hash`, `pin_failed_attempts`) deliberadamente ausentes.

---

## 2. Política de Dados Académicos (`PV-02` Pendente) e `next_due_date`

* O script `scripts/seed_demo_vaccines.py` semeia apenas 4 entradas 100% sintéticas (`VAC-DEMO-A` a `VAC-DEMO-D`, `validation_status = 'DEMO_ACADEMICO'`). Nenhuma vacina oficial do PAV ou doença-alvo clínica foi inventada.
* Cálculo de `next_due_date`:
  * `VALIDATED_RULE`: apenas quando `validation_status == 'VALIDADO_CLINICAMENTE'` com esquema e intervalo configurados.
  * `DEMO_RULE`: apenas em modo académico (`DEMO_ACADEMIC_MODE=true`), claramente rotulado como demonstrativo na interface.
  * `MANUAL_OVERRIDE`: ajuste explícito pelo profissional verificado com justificação obrigatória.
  * `NONE`: sem regra válida — nunca inventa uma data prevista artificial (`CT-VAC-06`).
* Avisos de divergência face a intervalos configurados são apresentados como alertas informativos e não bloqueiam o registo clínico.

---

## 3. Política de Segurança QR Code (PV-04 / ADR-008)

* **Modo principal exclusivo:** Verificação (`/professional/qr` e `/professional/qr/verify`) restrita a **Profissionais de Saúde autenticados e verificados (`is_verified=True`)**. Visitantes anónimos são redireccionados para `/auth/login` sem propagação do token; pacientes, profissionais não verificados e administradores recebem `HTTP 403`.
* **Entropia e armazenamento:** `secrets.token_urlsafe(32)` (256 bits), codificado apenas como URL de verificação em SVG local (`qrcode`, `data:image/svg+xml;base64,...`, zero CDNs), sem dados pessoais no payload e persistindo exclusivamente `SHA-256(raw_token)`.
* **Protecção contra exposição (`CT-QR-06`):** `Cache-Control: no-store, private`, `Pragma: no-cache`, `Referrer-Policy: no-referrer` em `/professional/qr*` e `/vaccination/qr*`, zero `localStorage`/`sessionStorage`, mensagens genéricas de erro sem ecoar o token e ausência total do token original em `AuditLog`.
* **Auditoria obrigatória (`CT-QR-05`):** Toda a tentativa de verificação regista `QR_VERIFY` em `AuditLog` (`SUCCESS` ou `DENIED`).
* **PIN de terceiros desactivado (`CT-QR-07`):** `QR_ALLOW_THIRD_PARTY_PIN=False` protegido no validador `Settings` (bloqueia activação por variável de ambiente) e sem endpoints públicos.

---

## 4. Inventário de Eventos de Auditoria (`AuditLog`)

`VACCINE_CATALOG_CREATED`, `VACCINE_CATALOG_VERSION_CREATED`, `VACCINE_CATALOG_STATUS_UPDATED`, `VACCINATION_RECORD_CREATED`, `VACCINATION_DECLARATION_CREATED`, `VACCINATION_RECORD_CORRECTED`, `VACCINATION_WALLET_VIEWED`, `QR_TOKEN_GENERATED`, `QR_TOKEN_REVOKED`, `QR_VERIFY`, `IDOR_ACCESS_DENIED`, `ACCESS_DENIED`.

---

## 5. Matriz de Critérios de Aceitação (CP06)

| Critério | Evidência Automatizada |
|---|---|
| `CT-VAC-01` a `CT-VAC-07` | `tests/test_models_cp06.py`, `tests/test_services_cp06.py`, `tests/test_vaccination_cp06.py` |
| `CT-QR-01` a `CT-QR-07` | `tests/test_models_cp06.py`, `tests/test_services_cp06.py`, `tests/test_vaccination_cp06.py` |
