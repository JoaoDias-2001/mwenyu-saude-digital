# MWENYU Saúde Digital — Modelo de Dados Conceptual e Relacional

**Documento:** `docs/05_MODELO_DE_DADOS.md`  
**Estado:** `EM VALIDAÇÃO (CONJUNTO COMPLETO SECÇÕES 1 A 3.17)`  
**SGBD:** SQLite 3 (com SQLAlchemy 2 e Alembic em modo batch)  
**Referências Cruzadas:** `docs/02_REQUISITOS_FUNCIONAIS.md`, `docs/04_ARQUITECTURA_TECNICA.md`, `docs/06_FLUXOS_DE_UTILIZADORES.md`, `docs/08_MATRIZ_DE_RASTREABILIDADE.md`

---

## 1. Princípios e Convenções de Modelação

1. **Integridade Referencial Estrita:** Todas as ligações SQLite activam `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL` e restrições explícitas `ON DELETE` (`RESTRICT` em registos clínicos históricos para impedir perda acidental).
2. **Normalização sem Redundância:** Dados pessoais residem exclusivamente em `User` e `PatientProfile`/`ProfessionalProfile`; catálogos (`HealthUnit`, `Vaccine`, `TriageRule`) são referenciados por chave estrangeira, com excepção do snapshot de versão de regra (`rule_snapshot_version`) para imutabilidade histórica da triagem.
3. **Idempotência Offline e Concorrência:** Entidades criáveis ou sincronizáveis a partir de dispositivos em conectividade limitada incluem `client_operation_id VARCHAR(36) UNIQUE NOT NULL` (UUIDv4); entidades mutáveis sujeitas a edição concorrente incluem `version INTEGER NOT NULL DEFAULT 1`.
4. **Timestamps em UTC:** Todas as colunas `DATETIME` armazenam instantes em UTC (ISO-8601), sendo formatadas para o fuso horário local de Angola (`WAT / UTC+1`) apenas na camada de apresentação.
5. **Privacidade por Concepção:** `EpidemiologicalRecord` não mantém chave estrangeira para `PatientProfile`, e `QRAccessToken` armazena exclusivamente o hash SHA-256 do token opaco.

---

## 2. Modelo Conceptual — Entidades, Relações e Cardinalidades

O modelo organiza-se em **17 entidades relacionais** (as 16 entidades nucleares especificadas acrescidas da entidade normalizada de suporte `ProfessionalAvailability` para gestão de agendas sem duplicação).

| Entidade Origem | Relação | Entidade Destino | Cardinalidade | Regra de Negócio |
|---|---|---|:---:|---|
| `User` | possui perfil clínico | `PatientProfile` | `1 : 0..1` | Obrigatório quando `User.role = PATIENT`. |
| `User` | possui perfil técnico | `ProfessionalProfile` | `1 : 0..1` | Obrigatório quando `User.role = PROFESSIONAL`. |
| `HealthUnit` | enquadra | `ProfessionalProfile` | `1 : N` | Todo o profissional está vinculado a uma unidade sanitária. |
| `HealthUnit` | serve de referência a | `PatientProfile` | `1 : N` | Unidade sanitária de referência opcional do paciente. |
| `PatientProfile` | realiza | `TriageSession` | `1 : N` | Um paciente pode realizar várias sessões de triagem ao longo do tempo. |
| `TriageSession` | contém respostas | `TriageAnswer` | `1 : N` | Cada sessão agrega as respostas recolhidas por etapa. |
| `TriageSession` | produz resultado | `TriageResult` | `1 : 0..1` | Uma sessão concluída gera exactamente um resultado determinístico. |
| `TriageRule` | origina classificação em | `TriageResult` | `1 : N` | Regra activa aplicada (com versão gravada em snapshot). |
| `ProfessionalProfile` | revê | `TriageResult` | `1 : N` | Avaliação opcional e eventual reclassificação profissional. |
| `ProfessionalProfile` | define blocos de horário | `ProfessionalAvailability` | `1 : N` | Blocos de disponibilidade não sobrepostos por profissional. |
| `PatientProfile` | solicita | `Appointment` | `1 : N` | Teleconsultas pedidas pelo paciente. |
| `ProfessionalProfile` | atende | `Appointment` | `1 : N` | Teleconsultas atribuídas ao profissional. |
| `TriageSession` | contextualiza | `Appointment` | `0..1 : N` | Uma triagem pode ser anexada opcionalmente a um pedido de consulta. |
| `Appointment` | contém | `ConsultationMessage` | `1 : N` | Mensagens assíncronas trocadas no contexto da consulta. |
| `PatientProfile` | possui registos em | `VaccinationRecord` | `1 : N` | Doses administradas que compõem a carteira digital. |
| `Vaccine` | classifica | `VaccinationRecord` | `1 : N` | Referência ao catálogo de vacinas. |
| `ProfessionalProfile` / `HealthUnit` | administra/regista | `VaccinationRecord` | `1 : N` | Rastreabilidade obrigatória do responsável e local da dose. |
| `PatientProfile` | emite | `QRAccessToken` | `1 : N` | Tokens temporários e revogáveis de consulta da carteira. |
| `HealthUnit` | reporta | `EpidemiologicalRecord` | `1 : N` | Associação geográfica/institucional **sem ligação a `PatientProfile`**. |
| `User` | regista decisões em | `ConsentRecord` | `1 : N` | Histórico imutável de consentimentos concedidos ou revogados. |
| `User` | origina eventos em | `AuditLog` | `0..1 : N` | Trilha de auditoria append-only de acções de segurança e domínio. |

---

## 3. Modelo Relacional Detalhado (`3.1` a `3.17`)

### 3.1 `User`
Conta de autenticação e identidade de acesso transversal aos três perfis da plataforma.

| Atributo | Tipo | Restrições | Descrição |
|---|---|---|---|
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno único. |
| `full_name` | VARCHAR(150) | NOT NULL | Nome completo do utilizador. |
| `phone` | VARCHAR(25) | UNIQUE, NOT NULL | Número de telefone principal (formato angolano `+244...`). |
| `email` | VARCHAR(150) | UNIQUE, NULL | Endereço de correio electrónico opcional. |
| `password_hash` | VARCHAR(255) | NOT NULL | Hash Argon2id da palavra-passe (nunca texto simples). |
| `role` | VARCHAR(20) | NOT NULL, CHECK (`PATIENT`, `PROFESSIONAL`, `ADMIN`) | Perfil de permissões RBAC. |
| `is_active` | BOOLEAN | NOT NULL, DEFAULT 1 | Permite suspensão de conta sem eliminação de histórico. |
| `failed_login_attempts` | INTEGER | NOT NULL, DEFAULT 0, CHECK (`failed_login_attempts >= 0`) | Contador de tentativas falhadas consecutivas para bloqueio temporário. |
| `locked_until` | DATETIME | NULL | Data/hora UTC até à qual o login permanece bloqueado. |
| `last_login_at` | DATETIME | NULL | Data/hora UTC do último início de sessão bem-sucedido. |
| `created_at` / `updated_at` | DATETIME | NOT NULL | Timestamps UTC. |

* **Índices:** `idx_user_phone (phone)`, `idx_user_role_active (role, is_active)`.

---

### 3.2 `HealthUnit`
Catálogo de unidades sanitárias angolanas associadas a profissionais, consultas, vacinas e vigilância epidemiológica.

| Atributo | Tipo | Restrições | Descrição |
|---|---|---|---|
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno. |
| `code` | VARCHAR(30) | UNIQUE, NOT NULL | Código institucional único da unidade sanitária. |
| `name` | VARCHAR(150) | NOT NULL | Nome oficial da unidade sanitária. |
| `unit_type` | VARCHAR(40) | NOT NULL, CHECK (`POSTO_SAUDE`, `CENTRO_SAUDE`, `HOSPITAL_MUNICIPAL`, `HOSPITAL_PROVINCIAL`, `OUTRO`) | Tipologia da unidade sanitária. |
| `province` | VARCHAR(80) | NOT NULL | Província de localização. |
| `municipality` | VARCHAR(80) | NOT NULL | Município de localização. |
| `commune` | VARCHAR(80) | NULL | Comuna (opcional). |
| `address` | VARCHAR(255) | NULL | Referência ou morada local. |
| `contact_phone` | VARCHAR(30) | NULL | Telefone institucional da unidade. |
| `is_active` | BOOLEAN | NOT NULL, DEFAULT 1 | Estado operacional na plataforma. |
| `created_at` / `updated_at` | DATETIME | NOT NULL | Timestamps UTC. |

* **Índices:** `idx_health_unit_geo (province, municipality, is_active)`.

---

### 3.3 `PatientProfile`
Dados demográficos e clínicos de identificação do utilizador com perfil `PATIENT`.

| Atributo | Tipo | Restrições | Descrição |
|---|---|---|---|
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno do paciente. |
| `user_id` | INTEGER | FK → `User.id`, UNIQUE, NOT NULL, ON DELETE CASCADE | Conta de autenticação titular (`1:1`). |
| `patient_code` | VARCHAR(30) | UNIQUE, NOT NULL | Código alfanumérico único de identificação da carteira (ex.: `MW-PAT-XXXXXX`). |
| `date_of_birth` | DATE | NOT NULL | Data de nascimento (usada para cálculo de faixa etária agregada em epidemiologia). |
| `sex` | VARCHAR(15) | NOT NULL, CHECK (`F`, `M`, `OUTRO`, `NAO_INFORMADO`) | Sexo demográfico. |
| `province` | VARCHAR(80) | NOT NULL | Província de residência. |
| `municipality` | VARCHAR(80) | NOT NULL | Município de residência. |
| `commune` | VARCHAR(80) | NULL | Comuna de residência (opcional). |
| `default_health_unit_id` | INTEGER | FK → `HealthUnit.id`, NULL, ON DELETE SET NULL | Unidade sanitária de referência mais próxima. |
| `emergency_contact_name` | VARCHAR(120) | NULL | Nome de contacto de emergência. |
| `emergency_contact_phone` | VARCHAR(25) | NULL | Telefone de contacto de emergência. |
| `created_at` / `updated_at` | DATETIME | NOT NULL | Timestamps UTC. |

* **Índices:** `idx_patient_code (patient_code)`, `idx_patient_geo (province, municipality)`.

---

### 3.4 `ProfessionalProfile`
Dados profissionais e estado de verificação administrativa do utilizador com perfil `PROFESSIONAL`.

| Atributo | Tipo | Restrições | Descrição |
|---|---|---|---|
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno do profissional. |
| `user_id` | INTEGER | FK → `User.id`, UNIQUE, NOT NULL, ON DELETE CASCADE | Conta de autenticação titular (`1:1`). |
| `license_number` | VARCHAR(60) | UNIQUE, NOT NULL | Número de cédula ou registo profissional. |
| `specialty` | VARCHAR(100) | NOT NULL | Área clínica ou especialidade (ex.: Medicina Geral, Enfermagem). |
| `health_unit_id` | INTEGER | FK → `HealthUnit.id`, NOT NULL, ON DELETE RESTRICT | Unidade sanitária principal de vinculação. |
| `is_verified` | BOOLEAN | NOT NULL, DEFAULT 0 | Só acede a dados clínicos quando validado pelo Administrador (`1`). |
| `verified_by_user_id` | INTEGER | FK → `User.id`, NULL, ON DELETE SET NULL | Administrador que aprovou a verificação. |
| `verified_at` | DATETIME | NULL | Data/hora UTC da verificação. |
| `created_at` / `updated_at` | DATETIME | NOT NULL | Timestamps UTC. |

* **Índices:** `idx_prof_unit_verified (health_unit_id, is_verified)`, `idx_prof_specialty (specialty)`.

---

### 3.5 `TriageRule`
Regras determinísticas, configuráveis e versionadas que alimentam o `TriageEngine` do Módulo A.

| Atributo | Tipo | Restrições | Descrição |
|---|---|---|---|
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno da versão da regra. |
| `code` | VARCHAR(50) | NOT NULL | Código lógico da regra (ex.: `RF-01`, `MAT-RESP-01`). |
| `version` | INTEGER | NOT NULL, DEFAULT 1, CHECK (`version >= 1`) | Número sequencial de versão; alterações geram nova versão sem mutar histórico. |
| `name` | VARCHAR(150) | NOT NULL | Designação descritiva da regra. |
| `rule_type` | VARCHAR(25) | NOT NULL, CHECK (`RED_FLAG`, `SYMPTOM_MATRIX`, `SCORE_THRESHOLD`) | Tipo de avaliação determinística executada pelo motor. |
| `condition_json` | TEXT | NOT NULL | Expressão estruturada determinística em JSON (sintomas, duração, intensidade, operadores lógicos). |
| `priority_level` | VARCHAR(15) | NOT NULL, CHECK (`URGENTE`, `ALTA`, `MEDIA`, `BAIXA`) | Prioridade atribuída quando a condição é satisfeita. |
| `guidance_template_pt` | TEXT | NOT NULL | Texto de orientação não-diagnóstica em Português de Portugal. |
| `validation_status` | VARCHAR(30) | NOT NULL, DEFAULT `DEMO_ACADEMICO`, CHECK (`DEMO_ACADEMICO`, `PENDENTE_VALIDACAO`, `VALIDADO_CLINICAMENTE`) | Distingue regras académicas de demonstração de regras clinicamente validadas (`PV-01`). |
| `is_active` | BOOLEAN | NOT NULL, DEFAULT 1 | Indica se esta versão está activa no motor de triagem. |
| `created_by_user_id` | INTEGER | FK → `User.id`, NULL, ON DELETE SET NULL | Administrador responsável pela configuração. |
| `created_at` / `updated_at` | DATETIME | NOT NULL | Timestamps UTC. |

* **Restrições e Índices:** `UNIQUE (code, version)`, `idx_triage_rule_active (is_active, rule_type, priority_level)`.

---

### 3.6 `TriageSession`
Sessão individual de triagem de sintomas realizada por um paciente (online ou sincronizada de modo offline).

| Atributo | Tipo | Restrições | Descrição |
|---|---|---|---|
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno da sessão. |
| `client_operation_id` | VARCHAR(36) | UNIQUE, NOT NULL | UUIDv4 para deduplicação idempotente em sincronização offline. |
| `patient_id` | INTEGER | FK → `PatientProfile.id`, NOT NULL, ON DELETE RESTRICT | Paciente titular da triagem. |
| `health_unit_id` | INTEGER | FK → `HealthUnit.id`, NULL, ON DELETE SET NULL | Unidade sanitária de enquadramento (para encaminhamento/revisão). |
| `chief_complaint` | VARCHAR(120) | NOT NULL | Grupo ou queixa principal seleccionada na Etapa 1. |
| `status` | VARCHAR(20) | NOT NULL, CHECK (`IN_PROGRESS`, `COMPLETED`, `REVIEWED`) | Estado do ciclo de vida da triagem. |
| `sync_origin` | VARCHAR(15) | NOT NULL, DEFAULT `ONLINE`, CHECK (`ONLINE`, `OFFLINE_SYNC`) | Origem da submissão para auditoria de conectividade. |
| `started_at` | DATETIME | NOT NULL | Data/hora UTC de início do questionário. |
| `completed_at` | DATETIME | NULL | Data/hora UTC de conclusão. |
| `version` | INTEGER | NOT NULL, DEFAULT 1 | Controlo optimista de conflitos. |
| `created_at` / `updated_at` | DATETIME | NOT NULL | Timestamps UTC. |

* **Índices:** `idx_triage_session_patient_date (patient_id, created_at DESC)`, `idx_triage_session_unit_status (health_unit_id, status)`.

---

### 3.7 `TriageAnswer`
Respostas estruturadas por etapa, incluindo duração, intensidade e marcação de sinal de perigo.

| Atributo | Tipo | Restrições | Descrição |
|---|---|---|---|
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno da resposta. |
| `triage_session_id` | INTEGER | FK → `TriageSession.id`, NOT NULL, ON DELETE CASCADE | Sessão de triagem a que pertence. |
| `step_number` | INTEGER | NOT NULL, CHECK (`step_number >= 1`) | Número da etapa do wizard em que foi recolhida. |
| `question_code` | VARCHAR(60) | NOT NULL | Código padronizado da pergunta ou sintoma. |
| `answer_value` | VARCHAR(255) | NOT NULL | Valor estruturado respondido pelo paciente. |
| `duration_category` | VARCHAR(30) | NULL | Duração reportada (ex.: `MENOS_24H`, `1_A_3_DIAS`, `MAIS_3_DIAS`). |
| `intensity_level` | VARCHAR(20) | NULL, CHECK (`LIGEIRO`, `MODERADO`, `INTENSO`) | Intensidade do sintoma reportado. |
| `is_red_flag_answer` | BOOLEAN | NOT NULL, DEFAULT 0 | Assinala resposta afirmativa a um sinal de perigo. |
| `created_at` | DATETIME | NOT NULL | Timestamp UTC. |

* **Restrições e Índices:** `UNIQUE (triage_session_id, question_code)`, `idx_triage_answer_session_step (triage_session_id, step_number)`.

---

### 3.8 `TriageResult`
Resultado determinístico imutável da triagem, com suporte a revisão e reclassificação profissional rastreável.

| Atributo | Tipo | Restrições | Descrição |
|---|---|---|---|
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno do resultado. |
| `triage_session_id` | INTEGER | FK → `TriageSession.id`, UNIQUE, NOT NULL, ON DELETE CASCADE | Sessão avaliada (`1:1`). |
| `matched_rule_id` | INTEGER | FK → `TriageRule.id`, NULL, ON DELETE SET NULL | Referência directa à regra determinística activada. |
| `rule_snapshot_version` | VARCHAR(80) | NOT NULL | Registo imutável do código, versão e estado de validação da regra aplicada (ex.: `RF-01@v1:DEMO_ACADEMICO`). |
| `priority_level` | VARCHAR(15) | NOT NULL, CHECK (`URGENTE`, `ALTA`, `MEDIA`, `BAIXA`) | Classificação automática original (imutável após emissão). |
| `has_red_flags` | BOOLEAN | NOT NULL, DEFAULT 0 | Indica se foram detectados sinais de perigo na sessão. |
| `guidance_text` | TEXT | NOT NULL | Orientação de encaminhamento não-diagnóstica apresentada ao paciente. |
| `non_diagnostic_disclaimer_shown` | BOOLEAN | NOT NULL, DEFAULT 1 | Confirmação de apresentação do aviso legal/não-diagnóstico obrigatório. |
| `reviewed_by_professional_id` | INTEGER | FK → `ProfessionalProfile.id`, NULL, ON DELETE SET NULL | Profissional que efectuou a avaliação clínica posterior. |
| `reviewed_at` | DATETIME | NULL | Data/hora UTC da revisão profissional. |
| `professional_priority_override` | VARCHAR(15) | NULL, CHECK (`URGENTE`, `ALTA`, `MEDIA`, `BAIXA`) | Eventual reclassificação clínica pelo profissional (sem apagar `priority_level`). |
| `professional_notes` | TEXT | NULL | Observações registadas pelo profissional na revisão da triagem. |
| `created_at` / `updated_at` | DATETIME | NOT NULL | Timestamps UTC. |

* **Índices:** `idx_triage_result_priority (priority_level, has_red_flags)`, `idx_triage_result_reviewer (reviewed_by_professional_id, reviewed_at DESC)`.

---

### 3.9 `ProfessionalAvailability` *(Entidade de Suporte Normalizada — Módulo B)*
Define blocos de horário disponíveis de cada profissional sem duplicação.

| Atributo | Tipo | Restrições | Descrição |
|---|---|---|---|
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
|---|---|---|---|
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
|---|---|---|---|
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
|---|---|---|---|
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
|---|---|---|---|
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
|---|---|---|---|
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
|---|---|---|---|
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
|---|---|---|---|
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
|---|---|---|---|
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

### 3.18 `UserSession` *(Entidade Técnica de Suporte — Aditamento CP02 / ADR-007)*
Armazena sessões autenticadas no servidor para garantir revogação imediata no logout, rotação de sessão no login, expiração por inactividade e vínculo de token CSRF sem dependências externas ao SQLite 3.

| Atributo | Tipo | Restrições | Descrição |
|---|---|---|---|
| `id` | INTEGER | PK, AUTOINCREMENT | Identificador interno da sessão. |
| `user_id` | INTEGER | FK → `User.id`, NOT NULL, ON DELETE CASCADE | Utilizador titular da sessão. |
| `session_token_hash` | VARCHAR(64) | UNIQUE, NOT NULL, CHECK (`length(session_token_hash) = 64`) | Hash SHA-256 do token opaco presente no cookie `HttpOnly`. |
| `csrf_token` | VARCHAR(64) | NOT NULL | Token CSRF sincronizado válido para esta sessão. |
| `last_activity_at` | DATETIME | NOT NULL | Última actividade registada (controlo de expiração por inactividade). |
| `expires_at` | DATETIME | NOT NULL | Data/hora limite absoluta da sessão (UTC). |
| `revoked_at` | DATETIME | NULL | Data/hora UTC de revogação explícita (logout/suspensão). |
| `ip_address` | VARCHAR(45) | NULL | Endereço de origem técnico. |
| `user_agent` | VARCHAR(255) | NULL | Agente HTTP do cliente (truncado). |
| `created_at` | DATETIME | NOT NULL | Timestamp UTC de emissão. |

* **Índices:** `idx_user_session_active (user_id, revoked_at, expires_at)`.