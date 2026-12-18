# MWENYU Saúde Digital — Visão Geral do Projecto

**Documento:** `docs/01_VISAO_GERAL.md`  
**Estado:** `EM VALIDAÇÃO (RECONSTRUÇÃO INTEGRAL CP00)`  
**Referências Cruzadas:** `docs/02_REQUISITOS_FUNCIONAIS.md`, `docs/03_REQUISITOS_NAO_FUNCIONAIS.md`, `docs/04_ARQUITECTURA_TECNICA.md`, `docs/08_MATRIZ_DE_RASTREABILIDADE.md`, `docs/09_CRITERIOS_DE_ACEITACAO.md`, `docs/10_DECISOES_TECNICAS.md`

---

## 1. Enquadramento e Contexto do Projecto

O **MWENYU Saúde Digital** é uma plataforma web progressiva (PWA) de apoio ao acesso inicial a cuidados de saúde em comunidades remotas de Angola, desenhada especificamente para operar em contextos de **conectividade limitada, intermitente ou de baixa largura de banda** e em smartphones de recursos modestos.

O projecto tem origem num **Trabalho de Fim de Curso (TFC) em Engenharia Informática**, guiado pelo seguinte princípio orientador:

> **Simplicidade na utilização, rigor na implementação e segurança na gestão da informação.**

Em muitas localidades rurais e periurbanas de Angola, o acesso oportuno a orientação inicial de saúde, acompanhamento à distância, registo vacinal fiável e visibilidade epidemiológica enfrenta barreiras geográficas, escassez de profissionais e instabilidade das redes móveis. O MWENYU aborda estes desafios com uma arquitectura leve, auditável e sustentável.

---

## 2. Objectivo Geral e Objectivos Específicos

### 2.1 Objectivo Geral
Desenvolver uma plataforma de telemedicina com mecanismo de triagem baseado em sintomas, adaptada a contextos de conectividade limitada, visando facilitar o acesso inicial aos serviços de saúde em áreas remotas de Angola.

### 2.2 Objectivos Específicos (`OBJ-01` a `OBJ-06`)

| ID | Objectivo Específico | Módulo Principal |
|---|---|---|
| **OBJ-01** | Conceber e implementar um mecanismo determinístico, configurável e auditável de triagem de sintomas por etapas, capaz de identificar sinais de perigo e orientar o encaminhamento sem efectuar diagnósticos médicos. | `MOD-TRIAGE` (Módulo A) |
| **OBJ-02** | Disponibilizar um módulo de telemedicina e gestão de consultas que permita gerir disponibilidades, pedidos, confirmações, cancelamentos, reagendamentos, comunicação assíncrona leve, ligação a videoconferência externa e registo de observações profissionais. | `MOD-TELEMED` (Módulo B) |
| **OBJ-03** | Implementar uma carteira digital de vacinação com registo de doses, acompanhamento de próximas doses previstas e verificação autorizada através de QR Code com identificador opaco seguro. | `MOD-VACCINE` (Módulo C) |
| **OBJ-04** | Desenvolver um painel de monitoramento epidemiológico baseado exclusivamente em dados agregados e desidentificados, distinguindo explicitamente triagens, ocorrências suspeitas e casos confirmados. | `MOD-EPIDEMIO` (Módulo D) |
| **OBJ-05** | Garantir resiliência em conectividade limitada através de uma estratégia offline parcial segura (PWA, Service Worker selectivo, IndexedDB, 3 estados de sincronização, prevenção de duplicação e tratamento de conflitos). | `MOD-SYNC` (Transversal) |
| **OBJ-06** | Assegurar uma arquitectura modular segura, acessível (WCAG 2.2 AA), em Português de Portugal, com controlo de permissões (RBAC), gestão de consentimentos, auditoria imutável e validação automatizada. | `MOD-CORE`, `MOD-AUTH`, `MOD-ADMIN` |

---

## 3. Âmbito Funcional e Fronteiras do Sistema

### 3.1 Módulos Integrados
1. **Módulo A — Triagem de Sintomas (`MOD-TRIAGE`):** Recolha guiada por etapas, duração e intensidade dos sintomas, detecção prioritária de sinais de perigo, classificação determinística configurável, histórico e revisão profissional.
2. **Módulo B — Telemedicina (`MOD-TELEMED`):** Gestão de disponibilidades, agendamento, ciclo de estados das consultas, mensagens assíncronas, link externo validado de videochamada e observações profissionais.
3. **Módulo C — Carteira Digital de Vacinação (`MOD-VACCINE`):** Catálogo de vacinas, registo de administrações por profissionais autorizados, alerta de próximas doses e partilha controlada via QR Code seguro.
4. **Módulo D — Monitoramento Epidemiológico (`MOD-EPIDEMIO`):** Registo estruturado de ocorrências, filtros temporais e geográficos, comparação de períodos, gráficos agregados e protecção contra reidentificação.
5. **Núcleo Transversal (`MOD-CORE`, `MOD-AUTH`, `MOD-ADMIN`, `MOD-SYNC`):** Autenticação, perfis, administração de unidades sanitárias e parâmetros, auditoria, consentimentos e sincronização offline.

### 3.2 Fronteiras Explícitas (O que o MWENYU NÃO Faz)
* **Não emite diagnósticos médicos nem prescrições terapêuticas:** A triagem fornece exclusivamente classificação de prioridade e orientação inicial não-diagnóstica.
* **Não substitui cuidados de urgência presencial:** Perante sinais de perigo, orienta imediatamente para a unidade sanitária mais próxima.
* **Não inventa protocolos clínicos:** O motor de triagem, o catálogo vacinal e a taxonomia epidemiológica são configuráveis; os conteúdos clínicos definitivos estão marcados como **`PENDENTE DE VALIDAÇÃO`** por profissionais de saúde (`PV-01`, `PV-02`, `PV-03`).
* **Não desenvolve infraestrutura própria de streaming de vídeo:** A videoconferência usa ligações externas HTTPS validadas.
* **Não armazena dados clínicos indiscriminadamente na cache do navegador** nem permite escritas directas de dispositivos na base de dados SQLite central.

---

## 4. Perfis de Utilizadores (Resumo)

* **Paciente:** Cidadão que gere os seus dados pessoais e consentimentos, realiza triagens (online ou offline), solicita e acompanha teleconsultas, troca mensagens com o profissional atribuído e consulta/partilha a sua carteira digital de vacinação.
* **Profissional de Saúde:** Técnico ou clínico verificado pelo Administrador que avalia triagens de pacientes autorizados, gere disponibilidade e teleconsultas, regista observações clínicas, administra/regista vacinas, verifica carteiras via QR Code e reporta ocorrências epidemiológicas (`SUSPEITO` / `CONFIRMADO`).
* **Administrador:** Gestor institucional responsável por gerir utilizadores, verificar profissionais de saúde, gerir unidades sanitárias, catálogos e parâmetros da plataforma, consultar logs de auditoria e analisar o painel epidemiológico agregado (sem acesso a mensagens clínicas privadas).

---

## 5. Plano de Desenvolvimento por Checkpoints (`CP00` a `CP11`)

O projecto organiza-se em 12 checkpoints sequenciais com critérios objectivos de aprovação detalhados em `docs/09_CRITERIOS_DE_ACEITACAO.md`:

* **CP00** — Especificação e arquitectura *(estado actual: `EM VALIDAÇÃO`)*.
* **CP01** — Fundação técnica *(estado actual: `EM PREPARAÇÃO — BASE INICIAL PROVISÓRIA`)*.
* **CP02** — Autenticação e utilizadores *(bloqueado até aprovação de CP00 e CP01)*.
* **CP03** — Interface e experiência do utilizador.
* **CP04** — Triagem de sintomas.
* **CP05** — Telemedicina.
* **CP06** — Carteira digital de vacinação.
* **CP07** — Monitoramento epidemiológico.
* **CP08** — Conectividade limitada e sincronização.
* **CP09** — Segurança e integridade.
* **CP10** — Testes e validação.
* **CP11** — Finalização e demonstração.

---

## 6. Dependências de Validação Externa (`PENDENTE DE VALIDAÇÃO`)

* **`PV-01` (Clínica):** Validação de sintomas, sinais de perigo, regras determinísticas e textos de encaminhamento (`docs/11_FICHA_VALIDACAO_CLINICA.md`).
* **`PV-02` (Clínica / PAV):** Alinhamento do catálogo vacinal e intervalos com o Programa Alargado de Vacinação de Angola.
* **`PV-03` (Saúde Pública):** Validação da taxonomia de condições epidemiológicas e do limiar mínimo de supressão estatística.
* **`PV-06` (Legal / Institucional):** Análise jurídica face à legislação angolana de protecção de dados pessoais e requisitos institucionais (APD e MINSA) antes de qualquer utilização com dados reais.
* *(Nota: `PV-04` e `PV-05` possuem decisões técnicas definidas registadas em `docs/10_DECISOES_TECNICAS.md` — `ADR-008` e `ADR-006`.)*
