# MWENYU Saúde Digital — Decisões Técnicas, Pendências e Riscos

**Documento:** `docs/10_DECISOES_TECNICAS.md`  
**Estado:** `EM VALIDAÇÃO (ACTUALIZADO COM PV-04 E PV-05)`  
**Referências Cruzadas:** Todos os documentos `docs/01` a `docs/09` e `docs/11_FICHA_VALIDACAO_CLINICA.md`

---

## 1. Registo de Decisões Arquitectónicas (ADRs)

### ADR-001 — Monólito Modular em FastAPI vs. Microserviços
* **Contexto:** O projecto é um TFC orientado para ambientes com recursos limitados e exige entrega rigorosa em 12 checkpoints.
* **Decisão:** Adoptar um monólito modular em Python 3.12 + FastAPI, com separação interna estrita por camadas e módulos de domínio.
* **Alternativas Rejeitadas:** Microserviços com API Gateway e mensageria distribuída (complexidade operacional desproporcional, maior latência e sobrecarga de manutenção).
* **Consequências:** Desenvolvimento mais rápido, transacções ACID simples no SQLite, facilidade de testes integrados e caminho limpo para extracção futura se necessário.
* **Estado:** Definida (em validação final do CP00).

### ADR-002 — Renderização Híbrida (Jinja2 + Bootstrap 5 + HTMX) vs. SPA (React/Next.js)
* **Contexto:** Utilizadores em áreas remotas de Angola acedem frequentemente por smartphones de gama baixa e redes lentas.
* **Decisão:** Utilizar renderização no servidor com Jinja2 + Bootstrap 5, complementada por HTMX para interacções dinâmicas leves e JavaScript vanilla focado apenas em PWA/IndexedDB/Chart.js.
* **Alternativas Rejeitadas:** React, Next.js ou Vue (bundles JavaScript pesados, build complexo, maior consumo de bateria/CPU e duplicação de modelos entre frontend e backend).
* **Consequências:** Páginas substancialmente mais leves, excelente acessibilidade nativa HTML5 e menor superfície de complexidade.
* **Estado:** Definida (em validação final do CP00).

### ADR-003 — SQLite 3 (Modo WAL) com Escrita Centralizada via API
* **Contexto:** A stack exige SQLite 3 com SQLAlchemy 2 e Alembic, operando com múltiplos clientes móveis.
* **Decisão:** Centralizar 100% das escritas no servidor FastAPI com SQLite 3 configurado em modo WAL (`journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout`), proibindo qualquer escrita directa de dispositivos na base de dados.
* **Alternativas Rejeitadas:** Replicação directa de ficheiros SQLite entre clientes (risco elevado de corrupção e conflitos irreconciliáveis) ou introdução de PostgreSQL no protótipo (fora da stack definida).
* **Consequências:** Simplicidade máxima no TFC com boa concorrência de leitura; abstracção via SQLAlchemy 2 + Alembic permite migração futura para PostgreSQL em produção sem reescrever a lógica de negócio.
* **Estado:** Definida (em validação final do CP00).

### ADR-004 — Motor de Triagem Determinístico e Configurável vs. IA/ML
* **Contexto:** A triagem em saúde exige previsibilidade, auditabilidade e ausência de alucinações ou diagnósticos não autorizados.
* **Decisão:** Implementar um motor determinístico baseado em regras explícitas e versionadas na tabela `TriageRule`, com separação entre sinais de perigo e pontuação/condições.
* **Alternativas Rejeitadas:** Modelos de Machine Learning ou LLMs para triagem clínica (opacidade decisória, ausência de dataset clínico angolano validado e risco ético/legal elevado).
* **Consequências:** Cada resultado é 100% explicável e rastreável até à versão exacta da regra aplicada. Conteúdo clínico definitivo fica `PENDENTE DE VALIDAÇÃO` (`PV-01`).
* **Estado:** Estrutura técnica definida; conteúdo clínico `PENDENTE DE VALIDAÇÃO`.

### ADR-005 — Estratégia Offline Parcial Selectiva (SW + IndexedDB + Idempotência)
* **Contexto:** Conectividade intermitente é um requisito central, mas guardar dados clínicos indiscriminadamente na cache do navegador viola princípios de privacidade e segurança.
* **Decisão:** Utilizar Service Worker exclusivamente para App Shell e assets estáticos; usar IndexedDB apenas para fila de sincronização estruturada e metadados mínimos, com UUIDv4 (`client_operation_id`), 3 estados explícitos (`Guardado localmente`, `Pendente de sincronização`, `Sincronizado`) e limpeza automática no logout.
* **Alternativas Rejeitadas:** Cache HTTP genérica de respostas de API (risco de exposição de dados clínicos em dispositivos partilhados) ou modo 100% online (inadequado ao contexto remoto).
* **Consequências:** Equilíbrio rigoroso entre resiliência em baixa conectividade e protecção de dados sensíveis.
* **Estado:** Definida (em validação final do CP00).

### ADR-006 — Videoconferência via Ligação Externa Validada (Resolução Técnica de `PV-05`)
* **Contexto:** Construir infraestrutura própria de streaming de vídeo exige servidores de media, largura de banda elevada e manutenção fora do âmbito do projecto.
* **Decisão Técnica Definida (`PV-05`):**
  1. Adoptar **Jitsi Meet** (`meet.jit.si` em ambiente académico; preparado para instância institucional auto-alojada em produção) como fornecedor recomendado por defeito, por não exigir criação de conta pelo paciente e permitir modo de baixo débito/apenas áudio em redes 2G/3G.
  2. Manter lista branca configurável pelo Administrador (`ALLOWED_VIDEO_DOMAINS`), com padrão `meet.jit.si,meet.google.com,teams.microsoft.com,zoom.us`.
  3. Validar estritamente no `TelemedicineService` esquema obrigatório `https://`, correspondência exacta de domínio autorizado (bloqueando IPs, credenciais na URL e encurtadores) e abertura segura (`rel="noopener noreferrer"`).
  4. Manter mensagens assíncronas internas como fallback operacional completo em baixa conectividade.
* **Alternativas Rejeitadas:** Servidor WebRTC/SFU próprio.
* **Verificação de Coerência:** Coerente com `docs/02` (`RF-TEL-06`), `docs/03` (`RNF-SEG-06`), `docs/04`, `docs/05` (`Appointment.video_meeting_url`), `docs/06`, `docs/07` (`UI-PAT-07`, `UI-PRO-05`) e `docs/09` (`CT-TEL-04`).
* **Estado:** `DECISÃO TÉCNICA DEFINIDA` (sujeita à aprovação formal do CP00).

### ADR-007 — Sessões Seguras com Cookie HttpOnly + CSRF + Argon2id
* **Contexto:** Aplicação híbrida Jinja2/HTMX necessita de autenticação robusta contra roubo de tokens via XSS e ataques CSRF.
* **Decisão:** Hashing de palavras-passe com Argon2id e sessões autenticadas em cookies `HttpOnly` + `SameSite=Lax` + `Secure` (HTTPS), protegidas por token CSRF em formulários e cabeçalhos HTMX.
* **Alternativas Rejeitadas:** JWT armazenado em `localStorage` (vulnerável a exfiltração por XSS e difícil de revogar imediatamente).
* **Consequências:** Revogação imediata de sessões no servidor e alinhamento natural com HTMX e navegação web tradicional.
* **Estado:** Definida (em validação final do CP00).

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

### ADR-008 — QR Code com Token Opaco e Hash SHA-256 (Resolução Técnica de `PV-04`)
* **Contexto:** Um código QR pode ser fotografado ou lido por terceiros não autorizados; embutir dados clínicos em texto claro cria risco grave de privacidade.
* **Decisão Técnica Definida (`PV-04`):**
  1. **Modo Principal (único modo activo no protótipo):** Leitura da carteira vacinal via QR Code restrita exclusivamente a **Profissionais de Saúde autenticados e verificados** (`is_verified = True`). O QR codifica apenas a URL com token aleatório de 256 bits (`QRAccessToken`), armazenado apenas em hash SHA-256 na BD, com validade padrão de 24 horas (`QR_DEFAULT_TTL_HOURS=24`), revogação imediata e registo obrigatório em `AuditLog` (`QR_VERIFY`).
  2. **Modo Secundário Futuro (inactivo por omissão — `QR_ALLOW_THIRD_PARTY_PIN=False`):** Previsto apenas como ponto de extensão futura para eventual verificação por terceiros mediante PIN temporário de 6 dígitos e validade reduzida. **Não será implementado no esquema nem na lógica do protótipo** sem aditamento formal a `docs/05` (colunas `pin_hash` / `pin_failed_attempts`) e nova migração Alembic.
* **Alternativas Rejeitadas:** QR Code com JSON assinado contendo histórico vacinal completo em texto claro (impossível de revogar e expõe dados clínicos a qualquer leitor genérico).
* **Verificação de Coerência:** Modo Principal 100% coerente com `docs/02` (`RF-VAC-07` a `RF-VAC-09`), `docs/03` (`RNF-SEG-11`), `docs/05` (`QRAccessToken`), `docs/06`, `docs/07` (`UI-PAT-09`, `UI-PRO-07`) e `docs/09` (`CT-QR-01` a `CT-QR-05`).
* **Estado:** `DECISÃO TÉCNICA DEFINIDA` (sujeita à aprovação formal do CP00).

### ADR-009 — Separação Estrutural e Desidentificação Epidemiológica
* **Contexto:** O painel epidemiológico deve apoiar decisões de saúde pública sem comprometer a identidade dos pacientes, sobretudo em comunidades pequenas.
* **Decisão:** Desacoplar `EpidemiologicalRecord` de `PatientProfile` (ausência de FK para paciente), armazenar apenas faixas etárias agregadas e níveis geográficos macro, separar sempre `TRIAGEM`, `SUSPEITO` e `CONFIRMADO` e aplicar limiar de supressão para células pequenas.
* **Alternativas Rejeitadas:** Consultas agregadas directas sobre tabelas clínicas identificáveis no endpoint do painel (maior risco de fuga acidental de dados pessoais).
* **Consequências:** Privacidade por concepção e consultas analíticas rápidas. Limiar exacto de supressão e taxonomia oficial ficam `PENDENTE DE VALIDAÇÃO` (`PV-03`).
* **Estado:** Arquitectura definida; parâmetros epidemiológicos `PENDENTE DE VALIDAÇÃO`.

### ADR-010 — Política Híbrida de Resolução de Conflitos Offline
* **Contexto:** Sincronizações diferidas podem gerar colisões em recursos partilhados (horários de consulta) ou edições simultâneas.
* **Decisão:** Usar idempotência por `client_operation_id` para operações append-only, validação atómica com resposta HTTP 409 em conflitos de agenda e concorrência optimista (`version`) em edições de registos mutáveis, sem nunca sobrescrever dados silenciosamente.
* **Alternativas Rejeitadas:** Política "última escrita vence" (Last-Write-Wins) cega, que pode causar perda silenciosa de dados de saúde ou duplos agendamentos.
* **Consequências:** Maior integridade clínica e transparência total para o utilizador.
* **Estado:** Definida (em validação final do CP00).

---

## 2. Registo Consolidado de Itens `PENDENTE DE VALIDAÇÃO` e Decisões Resolvidas

| ID | Área | Questão | Estado Actual | Entidade / Responsável |
|---|---|---|---|---|
| **PV-01** | Clínica (Módulo A) | Validação da lista de sintomas, sinais de perigo (red flags), matriz de regras determinísticas e textos de encaminhamento. | **`PENDENTE DE VALIDAÇÃO`** | Profissionais de Saúde / Orientador Clínico (`docs/11`) |
| **PV-02** | Clínica (Módulo C) | Validação do catálogo de vacinas e intervalos oficiais face ao Programa Alargado de Vacinação (PAV) de Angola. | **`PENDENTE DE VALIDAÇÃO`** | Profissionais de Saúde / MINSA (PAV) (`docs/11`) |
| **PV-03** | Saúde Pública (Módulo D) | Validação da taxonomia de doenças/condições monitorizadas e do limiar mínimo de supressão para protecção de anonimato. | **`PENDENTE DE VALIDAÇÃO`** | Especialistas em Vigilância Epidemiológica / MINSA (`docs/11`) |
| **PV-04** | Segurança / UX (Módulo C) | Política de leitura do QR Code da carteira vacinal. | **`DECISÃO TÉCNICA DEFINIDA`** (`ADR-008`) | Equipa do Projecto / Orientador TFC |
| **PV-05** | Operacional (Módulo B) | Fornecedor externo recomendado e lista branca de videoconferência. | **`DECISÃO TÉCNICA DEFINIDA`** (`ADR-006`) | Equipa do Projecto / Orientador TFC |
| **PV-06** | Legal / Institucional | Mapeamento jurídico formal face à legislação angolana de protecção de dados pessoais, notificações junto da APD e requisitos normativos do MINSA antes de utilizar dados reais. | **`PENDENTE DE VALIDAÇÃO`** | Assessoria Jurídica / APD / MINSA |

---

## 3. Registo de Riscos Identificados e Mitigações

| ID | Risco | Probabilidade | Impacto | Estratégia de Mitigação |
|---|---|:---:|:---:|---|
| **RSK-01** | **Interpretação da triagem como diagnóstico médico pelos pacientes.** | Média | Crítico | Linguagem clara não-diagnóstica, aviso obrigatório em destaque, validação clínica futura (`PV-01`) e encaminhamento prioritário perante sinais de perigo. |
| **RSK-02** | **Dispositivos partilhados por vários membros da família em zonas remotas exporem dados clínicos em IndexedDB.** | Alta | Alto | Proibição de cache clínica no Service Worker, minimização extrema de dados locais, expiração curta de sessão e limpeza automática obrigatória de IndexedDB no logout. |
| **RSK-03** | **Contenção de escrita no SQLite 3 sob acessos simultâneos.** | Média | Médio | Activação de modo WAL, `busy_timeout`, transacções curtas nos repositórios e abstracção via SQLAlchemy 2 para eventual migração futura para PostgreSQL em produção. |
| **RSK-04** | **Perda de fila offline por expiração de sessão ou limpeza manual de dados do navegador.** | Média | Médio | Preservação da fila perante HTTP 401 com pedido de reautenticação suave, sincronização automática imediata no retorno da rede e aviso claro de pendências antes do logout. |
| **RSK-05** | **Reidentificação indirecta de pacientes no painel epidemiológico em localidades com baixa densidade populacional.** | Baixa | Alto | Separação estrutural de `EpidemiologicalRecord`, uso de faixas etárias agregadas e limiar de supressão de células pequenas. |
| **RSK-06** | **Fuga de dados através de QR Codes fotografados ou partilhados indevidamente.** | Média | Alto | Token opaco sem dados clínicos, armazenamento apenas de hash SHA-256, expiração curta, revogação imediata, acesso autenticado e registo integral em `AuditLog`. |
| **RSK-07** | **Atraso na validação clínica externa bloquear o avanço académico do TFC.** | Alta | Médio | Motor de regras 100% configurável; utilização explícita de regras e dados de demonstração rotulados como `DEMO_ACADEMICO` durante `CP04`–`CP11`, sem inventar protocolos clínicos reais. |
