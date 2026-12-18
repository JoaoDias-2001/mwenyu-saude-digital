# Anexo — Modelo de Dados (fragmento incompleto)

> **ATENÇÃO:** O texto recebido começa a meio de uma definição de atributo (`_flags)`), sem o título nem o início do documento 05. Este ficheiro preserva apenas o fragmento efectivamente recebido. Não deve ser tratado como modelo de dados completo nem utilizado isoladamente para implementar a base de dados.

_flags)`, `idx_triage_result_reviewer`.

---

### 3.9 `ProfessionalAvailability` *(Entidade de Suporte Normalizada — Módulo B)*

Define blocos de horário disponíveis de cada profissional sem duplicação.

| Atributo | Tipo | Restrições | Descrição |
| --- | --- | --- | --- |
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno. |
| `professional_id` | INTEGER | FK → `ProfessionalProfile.id`, NOT NULL, ON DELETE CASCADE | Profissional titular. |
| `health_unit_id` | INTEGER | FK → `HealthUnit.id`, NOT NULL, ON DELETE RESTRICT | Unidade sanitária associada. |
| `start_datetime` | DATETIME | NOT NULL | Início do bloco em UTC. |
| `end_datetime` | DATETIME | NOT NULL, CHECK (`end_datetime > start_datetime`) | Fim do bloco em UTC. |
| `slot_duration_minutes` | INTEGER | NOT NULL, DEFAULT 20, CHECK (`slot_duration_minutes BETWEEN 10 AND 120`) | Duração padrão da teleconsulta. |
| `is_active` | BOOLEAN | NOT NULL, DEFAULT 1 | Permite desactivar bloco sem apagar consultas já marcadas. |

* **Índices:** `idx_avail_prof_time (professional_id, start_datetime, end_datetime)`.

---

### 3.10 `Appointment`

Gestão completa do ciclo de vida das teleconsultas.

| Atributo | Tipo | Restrições | Descrição |
| --- | --- | --- | --- |
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno. |
| `client_operation_id` | VARCHAR(36) | UNIQUE, NOT NULL | UUIDv4 para prevenção de duplicação offline. |
| `patient_id` | INTEGER | FK → `PatientProfile.id`, NOT NULL, ON DELETE RESTRICT | Paciente solicitante. |
| `professional_id` | INTEGER | FK → `ProfessionalProfile.id`, NOT NULL, ON DELETE RESTRICT | Profissional atribuído. |
| `health_unit_id` | INTEGER | FK → `HealthUnit.id`, NOT NULL, ON DELETE RESTRICT | Unidade de enquadramento. |
| `triage_session_id` | INTEGER | FK → `TriageSession.id`, NULL, ON DELETE SET NULL | Triagem associada (opcional). |
| `scheduled_start` | DATETIME | NOT NULL | Data/hora de início agendada (UTC). |
| `scheduled_end` | DATETIME | NOT NULL, CHECK (`scheduled_end > scheduled_start`) | Data/hora de fim (UTC). |
| `status` | VARCHAR(25) | NOT NULL, CHECK (`REQUESTED`, `CONFIRMED`, `RESCHEDULED`, `COMPLETED`, `CANCELLED`, `REJECTED`) | Estado da consulta. |
| `reason_for_visit` | VARCHAR(300) | NOT NULL | Motivo breve indicado pelo paciente. |
| `status_reason` | VARCHAR(300) | NULL | Motivo obrigatório em cancelamentos ou recusas. |
| `video_meeting_url` | VARCHAR(500) | NULL | Ligação HTTPS externa validada. |
| `clinical_observations` | TEXT | NULL | Observações profissionais registadas. |
| `patient_guidance_summary` | TEXT | NULL | Resumo de orientações visível para o paciente. |
| `version` | INTEGER | NOT NULL, DEFAULT 1 | Controlo optimista de conflitos. |
| `created_at` / `updated_at` | DATETIME | NOT NULL | Timestamps UTC. |

* **Índices:** `idx_appt_prof_slot (professional_id, scheduled_start, status)`, `idx_appt_patient_date (patient_id, scheduled_start DESC)`.

---

### 3.11 `ConsultationMessage`

Mensagens assíncronas trocadas no contexto de uma consulta.

| Atributo | Tipo | Restrições | Descrição |
| --- | --- | --- | --- |
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno. |
| `client_operation_id` | VARCHAR(36) | UNIQUE, NOT NULL | UUIDv4 para envio idempotente offline. |
| `appointment_id` | INTEGER | FK → `Appointment.id`, NOT NULL, ON DELETE CASCADE | Consulta associada. |
| `sender_user_id` | INTEGER | FK → `User.id`, NOT NULL, ON DELETE RESTRICT | Remetente (Paciente ou Profissional). |
| `body` | TEXT | NOT NULL | Conteúdo textual da mensagem (sanitizado/escaped). |
| `sent_at` | DATETIME | NOT NULL | Data/hora de envio (UTC). |
| `read_at` | DATETIME | NULL | Data/hora de leitura pelo destinatário. |

* **Índices:** `idx_msg_appt_time (appointment_id, sent_at ASC)`.

---

### 3.12 `Vaccine`

Catálogo configurável de vacinas.

| Atributo | Tipo | Restrições | Descrição |
| --- | --- | --- | --- |
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno. |
| `code` | VARCHAR(30) | UNIQUE, NOT NULL | Código padronizado da vacina. |
| `name` | VARCHAR(120) | NOT NULL | Designação comercial/genérica. |
| `target_disease` | VARCHAR(120) | NOT NULL | Doença prevenível. |
| `recommended_doses` | INTEGER | NOT NULL, CHECK (`recommended_doses >= 1`) | Número total de doses no esquema. |
| `default_interval_days` | INTEGER | NULL, CHECK (`default_interval_days >= 0`) | Intervalo sugerido até à dose seguinte (`PENDENTE DE VALIDAÇÃO` PAV). |
| `is_active` | BOOLEAN | NOT NULL, DEFAULT 1 | Estado no catálogo. |
| `created_at` / `updated_at` | DATETIME | NOT NULL | Timestamps UTC. |

---

### 3.13 `VaccinationRecord`

Registos individuais de doses administradas que compõem a carteira digital.

| Atributo | Tipo | Restrições | Descrição |
| --- | --- | --- | --- |
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno. |
| `client_operation_id` | VARCHAR(36) | UNIQUE, NOT NULL | UUIDv4 de idempotência. |
| `patient_id` | INTEGER | FK → `PatientProfile.id`, NOT NULL, ON DELETE RESTRICT | Paciente vacinado. |
| `vaccine_id` | INTEGER | FK → `Vaccine.id`, NOT NULL, ON DELETE RESTRICT | Vacina administrada. |
| `dose_number` | INTEGER | NOT NULL, CHECK (`dose_number >= 1`) | Ordem da dose (1, 2, reforço...). |
| `administered_date` | DATE | NOT NULL | Data da administração. |
| `next_due_date` | DATE | NULL | Data prevista da próxima dose (quando aplicável). |
| `batch_number` | VARCHAR(60) | NULL | Número de lote da vacina. |
| `professional_id` | INTEGER | FK → `ProfessionalProfile.id`, NOT NULL, ON DELETE RESTRICT | Profissional responsável pelo registo. |
| `health_unit_id` | INTEGER | FK → `HealthUnit.id`, NOT NULL, ON DELETE RESTRICT | Unidade sanitária onde foi administrada. |
| `notes` | VARCHAR(300) | NULL | Observações relevantes (ex.: reacção local). |
| `created_at` / `updated_at` | DATETIME | NOT NULL | Timestamps UTC. |

* **Restrições e Índices:** `UNIQUE (patient_id, vaccine_id, dose_number, administered_date)`, `idx_vacc_patient_date (patient_id, administered_date DESC)`, `idx_vacc_next_due (next_due_date)`.

---

### 3.14 `QRAccessToken`

Tokens seguros e temporários para verificação autorizada da carteira vacinal.

| Atributo | Tipo | Restrições | Descrição |
| --- | --- | --- | --- |
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno. |
| `patient_id` | INTEGER | FK → `PatientProfile.id`, NOT NULL, ON DELETE CASCADE | Titular da carteira. |
| `token_hash` | VARCHAR(64) | UNIQUE, NOT NULL | Hash SHA-256 do token opaco presente no QR Code. |
| `scope` | VARCHAR(40) | NOT NULL, DEFAULT `VACCINATION_READ` | Âmbito estrito de leitura. |
| `expires_at` | DATETIME | NOT NULL | Data/hora limite de validade (UTC). |
| `is_revoked` | BOOLEAN | NOT NULL, DEFAULT 0 | Flag de revogação manual imediata. |
| `revoked_at` | DATETIME | NULL | Data/hora de revogação. |
| `last_accessed_at` | DATETIME | NULL | Última validação efectuada. |
| `access_count` | INTEGER | NOT NULL, DEFAULT 0 | Número de consultas efectuadas com o token. |
| `created_at` | DATETIME | NOT NULL | Timestamp UTC. |

* **Índices:** `idx_qr_token_hash`, `idx_qr_patient_active (patient_id, is_revoked, expires_at)`.

---

### 3.15 `EpidemiologicalRecord`

Registos estruturados e desidentificados para vigilância epidemiológica.

| Atributo | Tipo | Restrições | Descrição |
| --- | --- | --- | --- |
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno. |
| `client_operation_id` | VARCHAR(36) | UNIQUE, NOT NULL | UUIDv4 de idempotência. |
| `condition_code` | VARCHAR(50) | NOT NULL | Código padronizado da condição/doença. |
| `condition_name` | VARCHAR(120) | NOT NULL | Designação da condição. |
| `classification` | VARCHAR(20) | NOT NULL, CHECK (`TRIAGEM`, `SUSPEITO`, `CONFIRMADO`) | Distinção obrigatória de grau de confirmação. |
| `occurrence_date` | DATE | NOT NULL | Data de referência epidemiológica. |
| `province` | VARCHAR(80) | NOT NULL | Província da ocorrência. |
| `municipality` | VARCHAR(80) | NOT NULL | Município da ocorrência. |
| `commune` | VARCHAR(80) | NULL | Comuna (opcional). |
| `health_unit_id` | INTEGER | FK → `HealthUnit.id`, NULL, ON DELETE SET NULL | Unidade sanitária reportante. |
| `age_group` | VARCHAR(20) | NOT NULL, CHECK (`0-4`, `5-14`, `15-24`, `25-49`, `50-64`, `65+`, `DESCONHECIDA`) | Faixa etária agregada (sem data de nascimento). |
| `sex` | VARCHAR(15) | NOT NULL, CHECK (`F`, `M`, `OUTRO`, `NAO_INFORMADO`) | Distribuição demográfica agregada. |
| `source_module` | VARCHAR(20) | NOT NULL, CHECK (`TRIAGE`, `TELEMEDICINE`, `MANUAL`) | Origem do registo. |
| `reported_by_user_id` | INTEGER | FK → `User.id`, NULL, ON DELETE SET NULL | Apenas para auditoria interna (nunca exposto no painel). |
| `created_at` / `updated_at` | DATETIME | NOT NULL | Timestamps UTC. |

* **Privacidade por concepção:** `EpidemiologicalRecord` **não possui chave estrangeira para `PatientProfile`**, garantindo separação estrutural entre a identidade do paciente e o painel epidemiológico.
* **Índices:** `idx_epi_filter (condition_code, classification, occurrence_date)`, `idx_epi_geo (province, municipality, occurrence_date)`.

---

### 3.16 `ConsentRecord`

Registo imutável de consentimentos informados concedidos ou revogados.

| Atributo | Tipo | Restrições | Descrição |
| --- | --- | --- | --- |
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno. |
| `user_id` | INTEGER | FK → `User.id`, NOT NULL, ON DELETE RESTRICT | Titular dos dados. |
| `consent_type` | VARCHAR(50) | NOT NULL, CHECK (`DATA_PROCESSING`, `TELEMEDICINE`, `EPIDEMIO_ANONYMIZED`, `OFFLINE_LOCAL_CACHE`) | Finalidade específica do consentimento. |
| `policy_version` | VARCHAR(20) | NOT NULL | Versão exacta do texto apresentado ao utilizador. |
| `granted` | BOOLEAN | NOT NULL | `1` = concedido; `0` = revogado. |
| `recorded_at` | DATETIME | NOT NULL | Data/hora UTC da decisão. |
| `source_ip` | VARCHAR(45) | NULL | Origem técnica do registo. |

* **Índices:** `idx_consent_user_type (user_id, consent_type, recorded_at DESC)`.

---

### 3.17 `AuditLog`

Trilha de auditoria imutável (append-only) para segurança e responsabilização.

| Atributo | Tipo | Restrições | Descrição |
| --- | --- | --- | --- |
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno. |
| `actor_user_id` | INTEGER | FK → `User.id`, NULL, ON DELETE SET NULL | Utilizador que executou a acção. |
| `actor_role` | VARCHAR(20) | NULL | Papel no momento da acção. |
| `action` | VARCHAR(60) | NOT NULL | Ex.: `LOGIN_SUCCESS`, `LOGIN_FAILED`, `QR_VERIFY`, `VACCINE_RECORDED`, `TRIAGE_REVIEWED`. |
| `entity_type` | VARCHAR(50) | NOT NULL | Nome da entidade afectada. |
| `entity_id` | VARCHAR(50) | NULL | Identificador do registo afectado. |
| `outcome` | VARCHAR(20) | NOT NULL, CHECK (`SUCCESS`, `DENIED`, `ERROR`) | Resultado da operação. |
| `metadata_json` | TEXT | NULL | Contexto técnico mínimo (**proibido incluir dados clínicos sensíveis ou palavras-passe**). |
| `ip_address` | VARCHAR(45) | NULL | Endereço de origem. |
| `created_at` | DATETIME | NOT NULL | Timestamp UTC imutável. |

* **Índices:** `idx_audit_actor_time (actor_user_id, created_at DESC)`, `idx_audit_entity (entity_type, entity_id)`, `idx_audit_action_time (action, created_at DESC)`.

---
