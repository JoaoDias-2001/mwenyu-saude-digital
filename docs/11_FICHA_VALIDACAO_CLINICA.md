# MWENYU Saúde Digital — Ficha de Validação Clínica e Epidemiológica

**Documento:** `docs/11_FICHA_VALIDACAO_CLINICA.md`  
**Estado:** `PROVISÓRIO — AGUARDANDO PARECER CLÍNICO (CP00 EM VALIDAÇÃO)`  
**Âmbito:** Recolha de parecer especializado para os itens `PV-01`, `PV-02` e `PV-03`  
**Nota de Enquadramento:** O MWENYU Saúde Digital é um protótipo académico desenvolvido em Engenharia Informática. Nenhum protocolo clínico, critério de triagem, intervalo vacinal ou taxonomia epidemiológica entra em funcionamento clínico real sem validação formal por profissionais de saúde qualificados. As referências cruzadas com `docs/02`, `docs/03` e `docs/05` acompanham a validação final do CP00.

---

## Secção A — Identificação do Profissional Validador

| Campo | Preenchimento |
|---|---|
| **Nome Completo** | |
| **Profissão / Especialidade** | *(ex.: Médico de Clínica Geral, Enfermeiro, Especialista em Saúde Pública)* |
| **N.º de Cédula / Registo Profissional** | |
| **Unidade Sanitária / Instituição** | |
| **Província / Município** | |
| **Contacto Institucional (opcional)** | |
| **Data da Revisão** | ____ / ____ / 202__ |

---

## Secção B — Validação do Módulo A: Triagem Determinística de Sintomas (`PV-01`)

> **Princípio de Segurança:** A plataforma não efectua diagnósticos médicos nem prescreve terapêutica. As regras abaixo destinam-se exclusivamente a classificar prioridade inicial de encaminhamento e detectar sinais de perigo.

### B.1 Sinais de Perigo (*Red Flags*) — Encaminhamento `URGENTE`
Indique os sinais/perguntas que, quando respondidos afirmativamente pelo paciente, devem interromper o questionário e accionar alerta imediato de procura de urgência presencial:

| Código | Sinal de Perigo (Linguagem Simples PT-PT para o Paciente) | Aplicável a (Adulto / Pediátrico / Gestante / Todos) | Aprovado (Sim/Não) | Observações / Redacção Sugerida |
|---|---|---|---|---|
| `RF-01` | *(A preencher / validar pelo profissional)* | | [ ] Sim [ ] Não | |
| `RF-02` | *(A preencher / validar pelo profissional)* | | [ ] Sim [ ] Não | |
| `RF-03` | *(A preencher / validar pelo profissional)* | | [ ] Sim [ ] Não | |
| `RF-04` | *(A preencher / validar pelo profissional)* | | [ ] Sim [ ] Não | |
| `RF-05` | *(A preencher / validar pelo profissional)* | | [ ] Sim [ ] Não | |

### B.2 Queixas Principais, Sintomas Associados, Duração e Intensidade
Valide os grupos de sintomas iniciais a disponibilizar no questionário por etapas e as escalas de duração/intensidade adequadas ao contexto comunitário angolano:

| Grupo de Queixa (ex.: Respiratório, Febril, Digestivo...) | Sintomas a Incluir (Linguagem Simples) | Escalas de Duração Relevantes | Critério de Intensidade (`Ligeiro` / `Moderado` / `Intenso`) | Aprovado |
|---|---|---|---|---|
| *(Grupo 1)* | | | | [ ] |
| *(Grupo 2)* | | | | [ ] |
| *(Grupo 3)* | | | | [ ] |
| *(Grupo 4)* | | | | [ ] |

### B.3 Matriz de Classificação de Prioridade e Textos de Encaminhamento
Valide a correspondência determinística entre combinações de respostas e o texto não-diagnóstico apresentado ao paciente:

| Nível de Prioridade | Critério Determinístico de Activação | Orientação de Encaminhamento ao Paciente (PT-PT) | Permitir Pedido de Teleconsulta? | Aprovado |
|---|---|---|---|---|
| **`URGENTE`** | Presença de qualquer Sinal de Perigo validado em B.1 | *(Validar texto exacto de encaminhamento presencial imediato)* | Não (priorizar urgência presencial) | [ ] |
| **`ALTA`** | *(Definir combinação de sintomas/duração/intensidade)* | *(Validar texto de encaminhamento prioritário)* | Sim (com destaque na fila) | [ ] |
| **`MEDIA`** | *(Definir combinação de sintomas/duração/intensidade)* | *(Validar texto de agendamento de teleconsulta / centro de saúde)* | Sim | [ ] |
| **`BAIXA`** | *(Definir combinação de sintomas ligeiros sem sinais de alerta)* | *(Validar texto de vigilância de sinais de agravamento e teleconsulta opcional)* | Sim | [ ] |

### B.4 Aviso Legal/Clínico Obrigatório no Ecrã de Resultado
*Proposta a validar:* *"Este resultado é apenas uma orientação inicial baseada nas respostas fornecidas e não substitui uma avaliação médica. Se os sintomas agravarem, procure imediatamente a unidade sanitária mais próxima."*
* [ ] Aprovado sem alterações
* [ ] Aprovado com a seguinte redacção: __________________________________________________

---

## Secção C — Validação do Módulo C: Catálogo de Vacinas e PAV (`PV-02`)

Indique ou valide as vacinas a constar no catálogo base do sistema em alinhamento com o **Programa Alargado de Vacinação (PAV)** vigente em Angola:

| Código | Nome da Vacina | Doença Alvo | N.º Doses Recomendadas | Intervalo Padrão até Próxima Dose (dias) | Observações Técnicas (ex.: faixa etária, reforços) | Aprovado |
|---|---|---|---|---|---|---|
| `VAC-01` | *(A validar conforme PAV)* | | | | | [ ] |
| `VAC-02` | *(A validar conforme PAV)* | | | | | [ ] |
| `VAC-03` | *(A validar conforme PAV)* | | | | | [ ] |
| `VAC-04` | *(A validar conforme PAV)* | | | | | [ ] |
| `VAC-05` | *(A validar conforme PAV)* | | | | | [ ] |

* **Regra de cálculo de `next_due_date`:** Confirma que o sistema deve sugerir automaticamente a próxima data prevista com base no intervalo padrão, permitindo sempre ajuste manual pelo profissional no acto do registo?
  * [ ] Sim   [ ] Não — Justificação: __________________________________________________

---

## Secção D — Validação do Módulo D: Vigilância Epidemiológica (`PV-03`)

### D.1 Taxonomia de Condições/Doenças Monitorizadas
Indique a lista prioritária de condições a configurar no painel epidemiológico (compatível com a vigilância epidemiológica nacional):

| Código | Condição / Síndrome / Doença | Origem Permitida (`TRIAGEM` / `SUSPEITO` / `CONFIRMADO`) | Critério Operacional de Classificação | Aprovado |
|---|---|---|---|---|
| `EPI-01` | *(A validar)* | | | [ ] |
| `EPI-02` | *(A validar)* | | | [ ] |
| `EPI-03` | *(A validar)* | | | [ ] |
| `EPI-04` | *(A validar)* | | | [ ] |

### D.2 Protecção de Anonimato e Granularidade Geográfica
* **Faixas etárias agregadas propostas:** `0-4`, `5-14`, `15-24`, `25-49`, `50-64`, `65+`.
  * [ ] Adequadas   [ ] Sugerir alteração: ______________________________________________
* **Limiar mínimo de supressão estatística de células pequenas** *(controlo técnico de privacidade para evitar reidentificação indirecta em comunas de baixa densidade populacional — não constitui critério clínico)*:
  * Limiar recomendado pelo especialista em saúde pública: `k = _____` *(referência técnica habitual: 5, sujeita a definição especializada)*
  * Comportamento preferido abaixo do limiar:
    * [ ] Ocultar valor exacto exibindo `"< k"`
    * [ ] Agregar automaticamente para o nível geográfico imediatamente superior (município/província)

---

## Secção E — Parecer Final do Profissional Validador

* [ ] **Aprovado** para configuração no sistema MWENYU Saúde Digital.
* [ ] **Aprovado com alterações** (conforme anotações acima).
* [ ] **Necessita revisão adicional** antes de utilização.

**Comentários Gerais:**
____________________________________________________________________________________
____________________________________________________________________________________

**Assinatura do Profissional:** ___________________________  **Data:** ____/____/202__
