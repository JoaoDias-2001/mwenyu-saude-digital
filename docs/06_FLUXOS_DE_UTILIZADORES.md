# MWENYU Saúde Digital — Fluxos de Utilizadores

**Documento:** `docs/06_FLUXOS_DE_UTILIZADORES.md`  
**Estado:** `EM VALIDAÇÃO (CP00)`  
**Referências Cruzadas:** `docs/02_REQUISITOS_FUNCIONAIS.md`, `docs/04_ARQUITECTURA_TECNICA.md`, `docs/07_MAPA_DE_INTERFACES.md`

---

## 1. Fluxo de Registo, Consentimento e Autenticação

1. O utilizador acede à página inicial da plataforma e selecciona **"Criar conta"** (perfil Paciente).
2. Preenche nome completo, número de telefone (+244), data de nascimento, província/município e palavra-passe.
3. Antes de concluir, lê o resumo em linguagem simples sobre o tratamento de dados de saúde e assinala explicitamente a caixa de **Consentimento Informado** (`DATA_PROCESSING`).
4. O servidor valida os campos via Pydantic, gera o hash Argon2id da palavra-passe, cria `User`, `PatientProfile`, `ConsentRecord` e regista o evento em `AuditLog`.
5. No início de sessão, após validação das credenciais, o servidor emite cookie de sessão seguro (`HttpOnly`, `SameSite=Lax`) e redirecciona o utilizador para o dashboard correspondente ao seu perfil (`Paciente`, `Profissional` ou `Administrador`).
6. **Fluxo alternativo (Profissional de Saúde):** A conta é criada ou solicitada com número de cédula profissional e unidade sanitária, permanecendo em estado `is_verified = False` até validação e activação explícita pelo Administrador.
7. **Fluxo de erro (credenciais inválidas):** Incrementa `failed_login_attempts`, regista `LOGIN_FAILED` em `AuditLog` e exibe mensagem genérica ("Credenciais inválidas") sem revelar se o telefone/email existe. Após 5 falhas consecutivas, aplica bloqueio temporário configurável.

---

## 2. Fluxo do Módulo A — Triagem de Sintomas (Online e Offline)

### 2.1 Fluxo Principal (Paciente)
1. No dashboard do Paciente, o utilizador toca em **"Iniciar nova triagem"**.
2. **Etapa 1 — Queixa Principal:** Selecciona o grupo de sintomas principal em cartões grandes e legíveis.
3. **Etapa 2 — Verificação Prioritária de Sinais de Perigo:** Responde a perguntas directas de sim/não sobre sinais de alerta imediato.
   * *Desvio Crítico:* Se qualquer sinal de perigo configurado for confirmado, o sistema interrompe etapas secundárias e exibe imediatamente um ecrã de destaque vermelho/alto contraste com prioridade **`URGENTE`**, recomendando deslocação imediata à unidade sanitária mais próxima e exibindo contactos de apoio.
4. **Etapa 3 — Sintomas Associados, Duração e Intensidade:** Selecciona sintomas complementares e indica para cada um a duração (ex.: menos de 24 horas, 1 a 3 dias, mais de 3 dias) e intensidade (`Ligeiro`, `Moderado`, `Intenso`).
5. **Etapa 4 — Revisão e Submissão:** O paciente revê as respostas resumidas e confirma.
6. **Processamento Determinístico:**
   * *Online:* O servidor executa `TriageEngine` contra as regras activas em `TriageRule`, grava `TriageSession`, `TriageAnswer` e `TriageResult`, cria registo preliminar desidentificado (`TRIAGEM`) em `EpidemiologicalRecord` (se aplicável) e apresenta o resultado.
   * *Offline:* O cliente guarda o questionário em IndexedDB com `client_operation_id`, executa avaliação preliminar com o conjunto de regras em cache (assinalando claramente que o registo está `Pendente de sincronização`) e envia para validação definitiva do servidor assim que a ligação regressar.
7. **Ecrã de Resultado e Encaminhamento:** Apresenta o nível de prioridade, orientação de encaminhamento clara, aviso explícito de que *não se trata de diagnóstico médico* e botão directo **"Pedir teleconsulta com esta triagem"** (para prioridades compatíveis).

### 2.2 Fluxo de Avaliação Profissional
1. O Profissional de Saúde acede à lista **"Triagens pendentes de revisão"** (filtrada pela sua unidade sanitária ou pacientes com consultas associadas).
2. Abre a sessão de triagem, consulta as respostas por etapa, duração, intensidade e regra determinística aplicada.
3. Regista as suas observações profissionais e, se clinicamente indicado, actualiza `professional_priority_override` (mantendo a prioridade automática intacta para rastreabilidade).
4. O estado da sessão passa a `REVIEWED` e o paciente visualiza o selo **"Avaliada por profissional"** no seu histórico.

---

## 3. Fluxo do Módulo B — Telemedicina e Gestão de Consultas

### 3.1 Definição de Disponibilidade (Profissional)
1. O Profissional acede a **"Minha Disponibilidade"** e cria blocos de datas/horários com duração de consulta definida (ex.: 20 minutos).
2. O sistema valida ausência de sobreposição com blocos existentes e disponibiliza automaticamente os slots livres.

### 3.2 Agendamento, Confirmação e Ciclo de Vida
1. **Pedido (Paciente):** Selecciona unidade sanitária ou especialidade, escolhe um horário livre, anexa opcionalmente uma triagem recente, escreve o motivo da consulta e submete (`REQUESTED`).
2. **Análise (Profissional):** Recebe o pedido na caixa **"Pedidos de Consulta"**, revê o motivo e eventual triagem anexada e decide:
   * **Confirmar (`CONFIRMED`):** Bloqueia definitivamente o horário e permite associar opcionalmente um link externo de videoconferência validado.
   * **Recusar (`REJECTED`):** Indica motivo padronizado e liberta o horário para outros pacientes.
3. **Cancelamento / Reagendamento:** Qualquer das partes pode cancelar (`CANCELLED`, com motivo) ou propor reagendamento (`RESCHEDULED`) escolhendo um novo slot livre; o sistema garante atomicamente que não ocorrem agendamentos duplicados no mesmo horário.

### 3.3 Realização da Teleconsulta e Encerramento
1. Na consulta `CONFIRMED`, Paciente e Profissional trocam **mensagens assíncronas** via HTMX (leve para redes 2G/3G).
2. Caso o Profissional tenha configurado um link externo de videoconferência, ambos vêem o botão **"Abrir videochamada externa"**.
3. No final da consulta, o Profissional regista as `clinical_observations` (registo clínico) e o `patient_guidance_summary` (resumo de orientações visível ao paciente) e marca a consulta como **`COMPLETED`**.
4. A consulta fica arquivada em modo leitura no histórico de ambos os perfis.

---

## 4. Fluxo do Módulo C — Carteira Digital de Vacinação e QR Code

### 4.1 Registo de Dose (Profissional de Saúde)
1. O Profissional pesquisa o Paciente autorizado (ou lê o QR Code apresentado pelo paciente).
2. Selecciona **"Registar nova vacina"**, escolhe a vacina do catálogo `Vaccine`, indica o número da dose, data de administração, lote e unidade sanitária.
3. O sistema calcula automaticamente uma sugestão de `next_due_date` com base em `default_interval_days` (editável pelo profissional), grava `VaccinationRecord` e regista `VACCINE_RECORDED` em `AuditLog`.

### 4.2 Consulta e Partilha por QR Code (Paciente → Verificador)
1. O Paciente abre **"Carteira de Vacinação"**, visualiza todas as doses recebidas e um cartão destacado com as **próximas doses previstas**.
2. Para comprovar o estado vacinal numa unidade sanitária ou posto de controlo, toca em **"Gerar QR Code de Partilha"**.
3. O servidor gera um `QRAccessToken` com validade configurável (ex.: 24 horas), guarda apenas o hash SHA-256 e devolve a imagem QR contendo apenas a URL de verificação com o token opaco.
4. O Profissional lê o QR Code com a câmara do dispositivo.
5. O servidor valida o token (existência, não revogado, não expirado) e confirma a sessão autenticada do Profissional; se válido, exibe a vista de leitura da carteira vacinal e regista `QR_VERIFY` em `AuditLog`.
6. Caso o Paciente deseje encerrar a partilha antes da expiração, toca em **"Revogar QR Code activo"**, invalidando imediatamente leituras subsequentes.

---

## 5. Fluxo do Módulo D — Monitoramento Epidemiológico

1. **Entrada de Dados:**
   * Triagens relevantes submetidas por pacientes originam automaticamente registos com classificação `TRIAGEM` (desidentificados).
   * Profissionais de Saúde registam no formulário epidemiológico casos classificados como `SUSPEITO` ou `CONFIRMADO`, indicando condição/doença, data, unidade/município, faixa etária agregada e sexo.
2. **Consulta do Painel (Administrador / Profissional autorizado):**
   * Acede ao **"Painel Epidemiológico"**.
   * Aplica filtros de condição/doença, província/município, classificação (`TRIAGEM`, `SUSPEITO`, `CONFIRMADO`) e intervalo temporal.
   * Opcionalmente activa **"Comparar período"** (ex.: últimos 30 dias vs. 30 dias anteriores).
3. **Processamento e Protecção de Privacidade:**
   * `EpidemiologyService` agrega os registos no SQLite, aplica a regra de supressão de células pequenas (para impedir reidentificação indirecta) e devolve JSON estruturado.
4. **Visualização:**
   * Cartões KPI exibem separadamente totais de **Triagens**, **Ocorrências Suspeitas** e **Casos Confirmados**.
   * Gráficos Chart.js renderizam a evolução temporal por série e a distribuição geográfica por província/município.

---

## 6. Fluxo Transversal — Operação em Conectividade Limitada

1. **Detecção de Queda de Rede:** O utilizador perde cobertura móvel. O banner superior muda imediatamente para **"Sem ligação à Internet — Modo offline parcial activo"** (ícone + texto).
2. **Acção Local:** O Paciente conclui uma triagem ou escreve uma mensagem/rascunho de pedido de consulta.
3. **Estado 1 — `Guardado localmente`:** Os dados são gravados em IndexedDB com UUIDv4 (`client_operation_id`).
4. **Estado 2 — `Pendente de sincronização`:** Ao confirmar a submissão, o item entra em `sync_queue` e o contador superior assinala **"1 registo pendente de sincronização"**.
5. **Recuperação da Ligação:** Quando o dispositivo recupera sinal, `sync.js` envia automaticamente o lote pendente para `POST /api/v1/sync/push`.
   * *Sucesso / Reenvio Idempotente:* O servidor confirma gravação (ou reconhece `client_operation_id` já existente) e o cliente actualiza o estado para **`Sincronizado`**.
   * *Sessão Expirada (401):* A fila é preservada intacta; é exibido aviso para iniciar sessão novamente e retomar a sincronização.
   * *Conflito (409 — ex.: horário já reservado):* O item é destacado com mensagem clara e botão **"Resolver conflito"**, permitindo ajustar o horário sem reescrever o formulário.
