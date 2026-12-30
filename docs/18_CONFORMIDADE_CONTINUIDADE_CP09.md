# Protecção de Dados de Saúde, Continuidade, Incidentes e Conformidade Jurídica (CP09)

**Aviso Importante:** Este documento tem carácter estritamente técnico-académico e **não constitui parecer jurídico**. A conformidade legal definitiva (`PV-06`) e as validações clínicas (`PV-01`, `PV-02`, `PV-03`) permanecem pendentes de aprovação por profissionais competentes antes de qualquer utilização com dados reais de pacientes.

---

## 1. Minimização, Ciclo de Vida e Política de Retenção de Dados (Fase 6)

| Módulo / Dados | Finalidade | Perfis com Acesso | Base Operacional de Retenção *(Provisória — Sujeita a PV-06)* | Rectificação / Eliminação |
|---|---|---|---|---|
| **Contas e Perfis (CP02)** | Identificação e controlo de acesso | Titular, Admin (sem dados clínicos) | Duração da conta activa + prazo legal a definir (`PV-06`) | Actualização em `/profile`; desactivação lógica (`is_active=False`) preservando integridade referencial |
| **Consentimentos (`consent_records`)** | Prova de consentimento informado versionado | Titular, Admin | Retenção probatória (`PV-06`) | Append-only (revogação cria novo estado/timestamp sem apagar histórico) |
| **Triagens (CP04)** | Orientação inicial não diagnóstica | Paciente titular, Profissional da unidade | Prazo clínico/legal a aprovar pelo MINSA (`PV-06`) | Imutável após conclusão; notas de revisão profissional |
| **Teleconsultas e Mensagens (CP05)** | Agendamento e acompanhamento assíncrono | Participantes autorizados exclusivamente | Prazo clínico/legal a aprovar (`PV-06`) | Cancelamento/reagendamento rastreável; mensagens append-only |
| **Carteira Vacinal e QR (CP06)** | Histórico vacinal e verificação controlada | Titular, Profissional com vínculo/QR | Doses: conservação de longo prazo (`PV-06`); Tokens QR: TTL 24 h + purga periódica após expiração/revogação | Correcções append-only (`vaccination_record_corrections`); nunca eliminação silenciosa |
| **Epidemiologia (CP07)** | Vigilância agregada desidentificada | Utilizadores com `EpidemiologyAccessGrant` | Série histórica agregada (`PV-03` / `PV-06`) | Versionamento de taxonomia; sem dados nominais |
| **Sincronização (`sync_operation_receipts`, CP08)** | Idempotência e reconciliação | Apenas utilizador titular (`user_id`) | Parâmetro técnico configurável (sem duplicar payloads clínicos) | Purga segura de recibos antigos após janela operacional |
| **Auditoria (`audit_logs`)** | Rastreabilidade e resposta a incidentes | Admin (somente leitura) | `AUDIT_LOG_RETENTION_DAYS=365` *(provisório — sujeito a validação jurídica)* | Append-only na aplicação; sem eliminação ad-hoc |

### Direitos dos Titulares e Consentimento (`ConsentRecord`)
* **Direito de acesso e rectificação:** disponíveis em `/profile`, `/profile/consents`, `/triage/history`, `/appointments/history` e `/vaccination/wallet`.
* **Oposição/cancelamento:** pedidos de eliminação não podem destruir registos sujeitos a obrigação legal de conservação clínica ou de auditoria; o processo formal de atendimento a pedidos dos titulares deve ser validado juridicamente (`PV-06`).
* **Consentimento:** `ConsentRecord` regista versão da política (`consent_policy_version`), finalidade específica, data/hora UTC e revogação sem presumir consentimento genérico para finalidades futuras distintas.

---

## 2. Infraestrutura, Avaliação SQLite e Política de Backups (Fases 9 e 10)

### Avaliação Técnica do SQLite em Produção
* **Adequação actual:** Com WAL (`journal_mode=WAL`), `foreign_keys=ON` e `busy_timeout=5000 ms`, o SQLite é adequado ao protótipo académico e a pilotos de baixa/média concorrência numa única instância com disco persistente.
* **Limitação concreta observada no deploy gratuito Render.com:** o plano gratuito do Render utiliza sistema de ficheiros efémero (recria `mwenyu.db` em reinícios). Antes de piloto com dados persistentes, exige-se **disco persistente montado** ou futura decisão formal via ADR para PostgreSQL apenas se a concorrência multi-instância ou o volume de escritas simultâneas ultrapassarem os limites de bloqueio de escrita do SQLite.

### Política de Backups, RPO/RTO e Evidência Real
* **Mecanismo verificado:** `scripts/backup_db.py` (SQLite Online Backup API compatível com WAL + `PRAGMA integrity_check` + `PRAGMA foreign_key_check` + `.sha256` + `.meta.json` + rotação `BACKUP_RETENTION_COUNT=14`) e `scripts/restore_db.py` (valida SHA-256 antes de restaurar e aborta em caso de adulteração).
* **RPO e RTO:** Devem ser formalmente definidos e aprovados pelo responsável operacional da entidade anfitriã antes de produção (não são inventados valores contratuais neste protótipo).
* **Evidência do Exercício Real (30/12/2026):**
  * Ficheiro gerado: `mwenyu_backup_20261230T130641Z.db` (`430 080 bytes`, SHA-256 `83765da354b742e0fa359bb4f9b0ffb372c4188a86c61add7c65802f6f512ba5`).
  * Restauração isolada validada em `backups/restore_drill_isolated.db` (`SHA-256 validado: True`, `Integridade: ok`, `FK violations: 0`, `Alembic: 20261227_0007`) + teste automatizado `CT-SEC-19` incluindo detecção de adulteração de 1 byte.
* **Segurança de Backups:** directório `backups/` excluído do Git (`.gitignore`), devendo em ambiente operacional ser armazenado fora da máquina principal com permissões restritas e cifragem em repouso.

---

## 3. Plano de Resposta a Incidentes de Segurança (Fase 11)

1. **Detecção:** monitorização de `AuditLog` (`LOGIN_RATE_LIMITED`, `ACCOUNT_LOCKED`, `IDOR_ACCESS_DENIED`, `CSRF_REJECTED`, `QR_VERIFY` negados, `EPIDEMIO_ACCESS_DENIED`), alertas HTTP `5xx` e anomalias de sincronização.
2. **Classificação:** triagem por severidade (Crítica / Alta / Média / Baixa) considerando envolvimento de dados **Sensíveis — Saúde**, credenciais ou disponibilidade.
3. **Contenção:** revogação imediata de sessões (`user_sessions`), suspensão de contas comprometidas (`/admin/users`), revogação de tokens QR ou desactivação temporária de origens/fornecedores afectados.
4. **Preservação de Evidências:** snapshot imediato via `scripts/backup_db.py`, exportação imutável de `audit_logs` e preservação de logs de acesso redigidos.
5. **Recuperação:** correcção da causa raiz, rotação de `SECRET_KEY` e credenciais afectadas, restauração verificada via `scripts/restore_db.py` (se necessário) e execução integral da suite `pytest`.
6. **Avaliação de Impacto:** determinação rigorosa das categorias de dados e titulares potencialmente afectados (sem presumir anonimato por simples omissão de nomes).
7. **Comunicação Interna:** notificação ao responsável técnico, encarregado de protecção de dados e direcção clínica/institucional (contactos a preencher no ambiente de produção).
8. **Avaliação de Obrigações de Notificação:** avaliação jurídica formal junto à **APD (Agência de Protecção de Dados)** e às entidades competentes de cibersegurança em Angola, conforme a legislação aplicável ao incidente concreto *(não são inventados prazos legais neste documento)*.
9. **Lições Aprendidas:** relatório pós-incidente, actualização do modelo de ameaças (`docs/17`) e criação de teste de regressão permanente.

---

## 4. Avaliação de Terceiros e Transferências Internacionais (Fase 13.3)

| Fornecedor / Serviço | Finalidade | Dados Transmitidos | Localização Provável | Estado Jurídico |
|---|---|---|---|---|
| **Jitsi Meet (`meet.jit.si`)** | Videoconferência do protótipo (ADR-006) | Fluxo áudio/vídeo e IP dos participantes; **nunca** nome/prontuário enviado na URL da sala | Infraestrutura externa (EUA/UE) | **Pendente de validação jurídica (`PV-06`)** — recomendado Jitsi institucional auto-alojado em Angola para produção |
| **Render.com** | Alojamento de demonstração HTTPS | Tráfego HTTP/TLS e BD demo sintética | Frankfurt (UE) | **Pendente de autorização institucional e transferência internacional (`PV-06`)** — proibido usar com dados reais sem contrato e avaliação APD |
| **GitHub** | Controlo de versões de código-fonte | Apenas código-fonte e documentação (zero BD, zero `.env`, zero dados pessoais) | Infraestrutura global | Adequado para código-fonte; proibido versionar dados reais ou segredos |

---

## 5. Matriz Formal de Conformidade Jurídica (Fase 13 — PV-06 Pendente)

### 5.1 Lei n.º 22/11 (Lei da Protecção de Dados Pessoais — Angola)
| Disposição | Requisito / Tema | Controlo Técnico no MWENYU | Estado Formal |
|---|---|---|---|
| **Art. 14.º** | Tratamento de dados sensíveis (saúde) | Minimização, `ConsentRecord` versionado, aviso `DEMO_ACADEMICO`, RBAC estrito | **Pendente de validação jurídica** *(consentimento isolado não esgota bases legais)* |
| **Art. 30.º** | Segurança do tratamento | Argon2id, sessões `HttpOnly`, CSRF, CSP, HSTS, rate limiting, redacção de logs, backups SHA-256 | **Implementado tecnicamente** *(sujeito a auditoria institucional)* |
| **Art. 31.º** | Medidas especiais e separação lógica de dados de saúde | Separação de perfis/tabelas clínicas, Admin sem acesso clínico automático (`CT-SEC-13`), auditoria obrigatória | **Implementado tecnicamente** *(MFA pendente antes de produção)* |
| **Art. 32.º** | Sigilo profissional | Isolamento por relação assistencial, verificação obrigatória `is_verified=True`, vista mínima em QR Code | **Parcialmente implementado** *(requer termos de confidencialidade institucionais)* |
| **Arts. 35.º e segs.** | Notificações e autorizações perante a APD | Inventário de activos e fluxos documentado em `docs/17` e `docs/18` | **Pendente de autorização institucional** |
| **Transferências internacionais** | Alojamento/fornecedores fora de Angola | Identificação de Render.com e `meet.jit.si`; bloqueio de dados reais em `DEMO_ACADEMIC_MODE=true` | **Pendente de validação jurídica** |

### 5.2 Lei n.º 9/26 (Lei da Cibersegurança — Angola)
| Tema / Eixo | Enquadramento Avaliado | Controlo Técnico no MWENYU | Estado Formal |
|---|---|---|---|
| **Âmbito e classificação da entidade** | Eventual qualificação como prestador de serviços digitais (ou de serviços essenciais apenas se formalmente designado pela entidade competente) | Documentação arquitectural preparada sem presumir obrigações automáticas de infraestruturas críticas | **Pendente de validação jurídica** |
| **Gestão de risco cibernético** | Análise de ameaças, vulnerabilidades e cadeia de fornecimento | `docs/17`, `docs/19`, SBOM CycloneDX 1.5, `pip-audit`, `bandit`, testes `CT-SEC-*` | **Implementado tecnicamente** |
| **Gestão e notificação de incidentes** | Detecção, contenção, preservação de evidências e avaliação de notificação | `AuditLog`, redacção de logs e plano em 9 etapas (Secção 3) | **Parcialmente implementado** *(requer nomeação de equipa e canais oficiais)* |
| **Registo e regulamentos técnicos complementares** | Registo perante entidades competentes e adequação a normas técnicas supervenientes | A depender da entidade operadora definitiva do sistema | **Pendente de autorização institucional** |
| **Fornecedores digitais e nuvem** | Gestão de risco de subcontratantes e centros de dados | Avaliação de Render.com, Jitsi Meet e GitHub (Secção 4) | **Pendente de validação jurídica** |
