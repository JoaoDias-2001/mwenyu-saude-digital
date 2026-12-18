# MWENYU Saúde Digital — Requisitos Funcionais e Matriz de Permissões

**Documento:** `docs/02_REQUISITOS_FUNCIONAIS.md`  
**Estado:** `EM VALIDAÇÃO (RECONSTRUÇÃO INTEGRAL CP00)`  
**Referências Cruzadas:** `docs/01_VISAO_GERAL.md`, `docs/05_MODELO_DE_DADOS.md`, `docs/06_FLUXOS_DE_UTILIZADORES.md`, `docs/08_MATRIZ_DE_RASTREABILIDADE.md`, `docs/09_CRITERIOS_DE_ACEITACAO.md`

---

## 1. Perfis de Utilizadores e Matriz de Permissões (RBAC)

O acesso a todas as funcionalidades obedece simultaneamente a **controlo baseado em papéis (RBAC)** e **verificação de titularidade/relação assistencial (prevenção de IDOR)**.

| Recurso / Operação | Paciente | Profissional de Saúde *(Verificado)* | Administrador |
|---|:---:|:---:|:---:|
| Gerir próprios dados pessoais e palavra-passe | Sim | Sim | Sim |
| Gerir próprios consentimentos informados (`ConsentRecord`) | Sim | N/A | Consulta agregada/auditoria |
| Realizar triagem de sintomas (online/offline) | Própria | Não | Não |
| Consultar resultados e histórico de triagens | Apenas próprias | Apenas pacientes autorizados | Não (conteúdo clínico individual) |
| Avaliar triagens e registar `professional_priority_override` | Não | Apenas pacientes autorizados | Não |
| Gerir blocos de disponibilidade (`ProfessionalAvailability`) | Não | Apenas própria agenda | Consulta / suporte operacional |
| Solicitar teleconsulta (`Appointment`) | Para si próprio | Não | Não |
| Confirmar, recusar, concluir consulta e inserir link vídeo | Não | Apenas consultas atribuídas | Não |
| Cancelar ou reagendar teleconsulta | Apenas próprias | Apenas atribuídas | Não |
| Trocar mensagens na teleconsulta (`ConsultationMessage`) | Apenas consultas próprias | Apenas consultas atribuídas | **Proibido** |
| Registar observações clínicas (`clinical_observations`) | Não (lê apenas `patient_guidance_summary`) | Apenas consultas atribuídas | **Proibido** |
| Consultar carteira digital de vacinação | Apenas própria | Pacientes autorizados / via QR válido | Não (individual) |
| Registar doses administradas (`VaccinationRecord`) | **Proibido** | Sim (pacientes autorizados) | **Proibido** |
| Gerar e revogar QR Code da carteira vacinal | Apenas próprio | Não | Não |
| Verificar carteira vacinal por QR Code | Não | Sim (com registo em `AuditLog`) | Não |
| Registar ocorrência epidemiológica (`SUSPEITO` / `CONFIRMADO`) | Não | Sim | Sim (se autorizado operacionalmente) |
| Consultar painel epidemiológico agregado e desidentificado | Não | Sim (escopo autorizado) | Sim |
| Gerir utilizadores, verificar profissionais e gerir unidades sanitárias | Não | Não | Sim |
| Gerir catálogo de vacinas, versões de regras de triagem e parâmetros | Não | Não | Sim |
| Consultar trilha de auditoria (`AuditLog` — somente leitura) | Não | Não | Sim |

*Regra de salvaguarda para Profissionais:* Uma conta de Profissional de Saúde só adquire permissões clínicas após verificação explícita pelo Administrador (`is_verified = True`).

---

## 2. Requisitos Funcionais por Domínio

### 2.1 Autenticação, Utilizadores e Consentimentos (`MOD-AUTH`)

| ID | Descrição do Requisito |
|---|---|
| **RF-AUT-01** | **Registo de Paciente:** Permitir a criação de conta de Paciente mediante dados pessoais essenciais (nome completo, telefone +244, data de nascimento, sexo, província/município e palavra-passe forte), exigindo validação prévia de campos. |
| **RF-AUT-02** | **Consentimento Informado Obrigatório:** Exigir aceitação explícita do consentimento informado (`DATA_PROCESSING`) antes da conclusão do registo, guardando versão da política e data/hora em `ConsentRecord`, e permitindo consulta e gestão posterior de consentimentos opcionais (ex.: `OFFLINE_LOCAL_CACHE`). |
| **RF-AUT-03** | **Autenticação e Sessões:** Permitir início de sessão por telefone ou email e palavra-passe, com encerramento de sessão explícito (invalidação no servidor) e bloqueio temporário automático após 5 tentativas falhadas consecutivas. |
| **RF-AUT-04** | **Gestão de Dados Pessoais:** Permitir a cada utilizador autenticado consultar e actualizar os seus dados de perfil permitidos e alterar a palavra-passe mediante confirmação da palavra-passe actual. |
| **RF-AUT-05** | **Verificação de Profissionais de Saúde:** Exigir que perfis de Profissional de Saúde contenham número de cédula profissional, especialidade e unidade sanitária associada, permanecendo impedidos de aceder a funcionalidades clínicas enquanto `is_verified = False`. |
| **RF-AUT-06** | **Controlo Rigoroso de Acesso:** Aplicar verificação de perfil (RBAC) e titularidade/vínculo assistencial em todos os endpoints web e API, rejeitando acessos indevidos com HTTP 403/401 e registando tentativas negadas em `AuditLog`. |

---

### 2.2 Administração e Governação da Plataforma (`MOD-ADMIN`)

| ID | Descrição do Requisito |
|---|---|
| **RF-ADM-01** | **Gestão de Utilizadores:** Permitir ao Administrador pesquisar, filtrar por perfil/estado, criar contas institucionais e activar ou suspender utilizadores sem eliminar registos clínicos ou históricos. |
| **RF-ADM-02** | **Gestão e Aprovação de Profissionais:** Permitir ao Administrador rever pedidos de registo de profissionais de saúde, aprovar (`is_verified = True`) ou revogar a verificação e associá-los a unidades sanitárias. |
| **RF-ADM-03** | **Gestão de Unidades Sanitárias:** Permitir criar, editar, consultar e desactivar unidades sanitárias (`HealthUnit`) com identificação geográfica estruturada (província, município, comuna) e tipo de unidade. |
| **RF-ADM-04** | **Gestão de Catálogos e Regras Configuráveis:** Permitir gerir o catálogo de vacinas (`Vaccine`) e criar/activar versões de regras determinísticas de triagem (`TriageRule`) sem alterar resultados históricos já emitidos. |
| **RF-ADM-05** | **Gestão de Parâmetros Gerais:** Permitir configurar parâmetros operacionais da plataforma (ex.: validade padrão de tokens QR, lista branca de domínios de videoconferência, limiar de supressão epidemiológica). |
| **RF-ADM-06** | **Consulta de Auditoria:** Disponibilizar ao Administrador uma vista pesquisável e filtrável de `AuditLog` em modo estritamente de leitura (sem opção de edição ou eliminação). |

---

### 2.3 Módulo A — Triagem de Sintomas (`MOD-TRIAGE`)

> **Nota Clínica Obrigatória:** Todos os conteúdos clínicos (lista de sintomas, sinais de perigo, matriz de prioridade e textos de encaminhamento) são configuráveis via `TriageRule` e encontram-se marcados como **`PENDENTE DE VALIDAÇÃO`** (`PV-01`). No protótipo académico serão utilizadas exclusivamente regras de demonstração explicitamente rotuladas como `DEMO_ACADEMICO`.

| ID | Descrição do Requisito |
|---|---|
| **RF-TRI-01** | **Início da Triagem:** Permitir ao Paciente iniciar uma nova sessão de triagem (`TriageSession`) a partir do seu dashboard, com selecção inicial da queixa principal em linguagem simples. |
| **RF-TRI-02** | **Questionário por Etapas:** Conduzir a recolha de respostas num fluxo sequencial por etapas (queixa principal, sinais de perigo, sintomas associados, revisão/confirmação), permitindo recuar sem perder respostas. |
| **RF-TRI-03** | **Recolha de Sintomas:** Registar de forma estruturada os sintomas seleccionados pelo paciente em `TriageAnswer`, com validação estrita de opções e preenchimento obrigatório. |
| **RF-TRI-04** | **Duração e Intensidade:** Recolher explicitamente a duração (categorias padronizadas) e a intensidade (`Ligeiro`, `Moderado`, `Intenso`) dos sintomas reportados. |
| **RF-TRI-05** | **Detecção Prioritária de Sinais de Perigo:** Avaliar sinais de perigo (*red flags*) numa etapa prioritária; perante confirmação de qualquer sinal de perigo configurado, interromper etapas secundárias e classificar imediatamente como `URGENTE`. |
| **RF-TRI-06** | **Processamento Determinístico Configurável:** Processar as respostas através de um motor determinístico (`TriageEngine`) que aplica regras activas e versionadas de `TriageRule`, garantindo resultados 100% reprodutíveis e gravando `rule_snapshot_version`. |
| **RF-TRI-07** | **Classificação de Prioridade:** Atribuir exactamente um nível de prioridade (`URGENTE`, `ALTA`, `MEDIA`, `BAIXA`) em `TriageResult`, sem emitir diagnósticos médicos nem prescrições. |
| **RF-TRI-08** | **Orientação de Encaminhamento e Aviso Obrigatório:** Apresentar orientação de encaminhamento clara em Português de Portugal (incluindo recomendação imediata de urgência presencial em casos `URGENTE` ou atalho para solicitar teleconsulta em prioridades compatíveis), acompanhada sempre de aviso explícito de que o resultado não constitui diagnóstico médico. |
| **RF-TRI-09** | **Histórico de Triagens:** Permitir ao Paciente consultar o histórico cronológico das suas triagens, respectivos resultados, estado de sincronização e indicação de revisão profissional. |
| **RF-TRI-10** | **Avaliação Profissional:** Permitir ao Profissional de Saúde autorizado consultar a fila de triagens (ordenada por prioridade), rever respostas e regra activada, registar notas profissionais e aplicar reclassificação (`professional_priority_override`) preservando a classificação automática original. |

---

### 2.4 Módulo B — Telemedicina e Gestão de Consultas (`MOD-TELEMED`)

| ID | Descrição do Requisito |
|---|---|
| **RF-TEL-01** | **Gestão de Disponibilidade:** Permitir ao Profissional de Saúde definir, editar e desactivar blocos de disponibilidade (`ProfessionalAvailability`) com duração de consulta configurável, impedindo sobreposição de blocos do mesmo profissional. |
| **RF-TEL-02** | **Pedido de Consulta:** Permitir ao Paciente pesquisar horários disponíveis por unidade sanitária ou especialidade, seleccionar um slot livre, indicar o motivo da consulta, anexar opcionalmente uma triagem recente e submeter o pedido (`REQUESTED`). |
| **RF-TEL-03** | **Prevenção de Duplo Agendamento:** Garantir de forma atómica no servidor que o mesmo slot de um profissional não pode ser reservado simultaneamente por dois pacientes, devolvendo erro claro (HTTP 409) em caso de colisão. |
| **RF-TEL-04** | **Confirmação e Recusa:** Permitir ao Profissional de Saúde confirmar (`CONFIRMED`) ou recusar (`REJECTED`, com motivo obrigatório) pedidos pendentes na sua fila de consultas. |
| **RF-TEL-05** | **Cancelamento e Reagendamento:** Permitir a Paciente e Profissional cancelar consultas (com motivo obrigatório) ou reagendar (`RESCHEDULED`) para um novo slot livre, libertando automaticamente o horário anterior. |
| **RF-TEL-06** | **Ligação Externa de Videoconferência:** Permitir ao Profissional associar opcionalmente um link HTTPS externo à consulta confirmada, validado contra lista branca de domínios autorizados (`ADR-006`), sem desenvolver infraestrutura própria de transmissão de vídeo. |
| **RF-TEL-07** | **Comunicação por Mensagens Assíncronas:** Permitir troca de mensagens textuais (`ConsultationMessage`) entre Paciente e Profissional no âmbito de uma consulta activa/confirmada, optimizada para ligações de baixa largura de banda. |
| **RF-TEL-08** | **Registo de Observações Profissionais e Encerramento:** Permitir ao Profissional registar observações clínicas (`clinical_observations`) e um resumo de orientações partilhável com o paciente (`patient_guidance_summary`), marcando a consulta como `COMPLETED`. |
| **RF-TEL-09** | **Histórico de Consultas:** Disponibilizar histórico cronológico de consultas (futuras, concluídas, canceladas/recusadas) a Paciente e Profissional no seu respectivo âmbito de autorização. |

---

### 2.5 Módulo C — Carteira Digital de Vacinação (`MOD-VACCINE`)

> **Nota Clínica Obrigatória:** O alinhamento definitivo do catálogo de vacinas e intervalos padrão com o Programa Alargado de Vacinação (PAV) de Angola encontra-se marcado como **`PENDENTE DE VALIDAÇÃO`** (`PV-02`).

| ID | Descrição do Requisito |
|---|---|
| **RF-VAC-01** | **Catálogo de Vacinas:** Manter um catálogo estruturado de vacinas (`Vaccine`) com código, designação, doença alvo, número de doses recomendadas e intervalo padrão configurável. |
| **RF-VAC-02** | **Identificação da Carteira do Paciente:** Apresentar na carteira digital a identificação essencial do titular (`patient_code`, nome, data de nascimento) associada ao seu perfil de paciente. |
| **RF-VAC-03** | **Registo de Doses por Profissional:** Permitir exclusivamente a Profissionais de Saúde verificados registar doses administradas (`VaccinationRecord`) associadas a paciente autorizado, vacina do catálogo, número de dose e lote (opcional). |
| **RF-VAC-04** | **Rastreabilidade de Administração:** Registar obrigatoriamente em cada dose a data de administração, o profissional responsável (`professional_id`) e a unidade sanitária (`health_unit_id`), impedindo duplicação exacta da mesma dose na mesma data. |
| **RF-VAC-05** | **Cálculo e Acompanhamento de Próximas Doses:** Sugerir automaticamente a data prevista da próxima dose (`next_due_date`) com base no intervalo configurado (ajustável pelo profissional) e destacar próximas doses previstas na carteira do paciente. |
| **RF-VAC-06** | **Histórico de Vacinação:** Permitir ao Paciente e a Profissionais autorizados consultar o histórico cronológico completo de doses recebidas e esquema pendente. |
| **RF-VAC-07** | **Geração de QR Code Seguro:** Permitir ao Paciente gerar um QR Code de partilha contendo exclusivamente uma URL com identificador opaco aleatório de 256 bits (`QRAccessToken`), **sem transportar directamente dados clínicos ou pessoais no conteúdo do QR**. |
| **RF-VAC-08** | **Consulta Autorizada via QR Code:** Permitir a Profissionais de Saúde autenticados validar o QR Code num endpoint protegido (`/vaccination/verify`), verificando validade/expiração/revogação contra o hash SHA-256 armazenado e exibindo a carteira em modo leitura. |
| **RF-VAC-09** | **Expiração, Revogação e Auditoria de QR:** Aplicar expiração automática configurável aos tokens QR (padrão 24 horas), permitir revogação manual imediata pelo Paciente e registar cada tentativa de verificação em `AuditLog`. |

---

### 2.6 Módulo D — Monitoramento Epidemiológico (`MOD-EPIDEMIO`)

> **Nota de Saúde Pública Obrigatória:** A taxonomia definitiva de condições/doenças monitorizadas e o limiar mínimo de supressão estatística encontram-se marcados como **`PENDENTE DE VALIDAÇÃO`** (`PV-03`).

| ID | Descrição do Requisito |
|---|---|
| **RF-EPI-01** | **Registo de Ocorrências:** Permitir o registo manual de ocorrências epidemiológicas por Profissionais de Saúde autorizados e a geração automática preliminar a partir de triagens relevantes submetidas no Módulo A. |
| **RF-EPI-02** | **Classificação de Condições/Doenças:** Associar cada registo a um código e nome padronizado de condição/doença configurável na plataforma. |
| **RF-EPI-03** | **Distinção Obrigatória de Estado de Confirmação:** Classificar inequivocamente cada registo como `TRIAGEM`, `SUSPEITO` ou `CONFIRMADO`, apresentando contagens e séries sempre separadas no painel (nunca somando categorias sem discriminação). |
| **RF-EPI-04** | **Associação Geográfica:** Associar cada registo à localização estruturada (província, município, comuna opcional e unidade sanitária reportante). |
| **RF-EPI-05** | **Agregação por Período e Indicadores:** Agregar ocorrências por dia, semana ou mês e calcular indicadores KPI separados por categoria e faixa etária agregada. |
| **RF-EPI-06** | **Gráficos e Distribuição Geográfica:** Renderizar no painel gráficos interactivos leves em Chart.js mostrando evolução temporal por classificação e distribuição geográfica por província/município. |
| **RF-EPI-07** | **Filtros e Comparação Temporal:** Disponibilizar filtros combináveis (condição/doença, classificação, província, município, intervalo de datas) e modo de comparação entre dois períodos temporais distintos. |
| **RF-EPI-08** | **Desidentificação e Protecção de Anonimato:** Garantir que o módulo opera exclusivamente com informação agregada e desidentificada (sem FK para `PatientProfile`, sem nomes/contactos/datas de nascimento) e aplica supressão de células pequenas abaixo do limiar configurado para prevenir reidentificação indirecta. |

---

### 2.7 Conectividade Limitada e Sincronização (`MOD-SYNC`)

| ID | Descrição do Requisito |
|---|---|
| **RF-OFF-01** | **PWA e Cache Selectiva de Estáticos:** Permitir instalação da aplicação como PWA e utilizar Service Worker para servir em cache apenas o App Shell e recursos estáticos (CSS, JS, ícones, página `/offline`), excluindo estritamente endpoints clínicos. |
| **RF-OFF-02** | **Armazenamento Local Temporário (IndexedDB):** Permitir guardar localmente em IndexedDB operações suportadas em modo offline (triagens, rascunhos/pedidos de teleconsulta, mensagens pendentes e, em CP08, registos controlados de vacinação/epidemiologia por profissionais). |
| **RF-OFF-03** | **Três Estados Explícitos de Sincronização:** Gerir e apresentar visualmente ao utilizador exactamente três estados por registo local: **`Guardado localmente`**, **`Pendente de sincronização`** e **`Sincronizado`**. |
| **RF-OFF-04** | **Prevenção de Duplicação (Idempotência):** Atribuir a cada operação offline um identificador único UUIDv4 (`client_operation_id`) verificado com restrição `UNIQUE` no servidor, garantindo que reenvios repetidos não criam registos duplicados. |
| **RF-OFF-05** | **Sincronização Centralizada via FastAPI:** Enviar todas as operações pendentes exclusivamente através do endpoint autenticado `POST /api/v1/sync/push` da API FastAPI, sendo o servidor o único ponto de escrita na base de dados SQLite 3. |
| **RF-OFF-06** | **Tratamento de Conflitos:** Detectar colisões de agendamento (HTTP 409) e conflitos de edição concorrente (controlo optimista via campo `version`), preservando os dados do utilizador e apresentando resolução guiada sem sobrescrita silenciosa. |
| **RF-OFF-07** | **Recuperação Automática da Ligação:** Detectar automaticamente o regresso da conectividade, disparar sincronização da fila pendente (com opção manual "Sincronizar agora") e preservar intacta a fila caso a sessão tenha expirado (HTTP 401) até reautenticação. |
