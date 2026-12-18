# MWENYU Saúde Digital — Mapa de Interfaces, Identidade Visual e UX/UI

**Documento:** `docs/07_MAPA_DE_INTERFACES.md`  
**Estado:** `EM VALIDAÇÃO (CP00)`  
**Referências Cruzadas:** `docs/03_REQUISITOS_NAO_FUNCIONAIS.md`, `docs/06_FLUXOS_DE_UTILIZADORES.md`

---

## 1. Princípios de Design e Experiência do Utilizador

1. **Mobile-First Absoluto:** Todos os ecrãs são projectados primeiro para smartphones de 360 px de largura com operação a uma mão, expandindo progressivamente para tablets e computadores através da grelha responsiva do Bootstrap 5.
2. **Linguagem Simples em Português de Portugal:** Para Pacientes, evitam-se termos clínicos herméticos (ex.: usar *"Falta de ar intensa"* em vez de *"Dispneia severa"*).
3. **Economia de Dados e Velocidade Percebida:** Zero imagens pesadas decorativas, ícones vectoriais SVG leves, actualizações parciais com HTMX e indicadores de carregamento imediatos (`htmx-indicator`).
4. **Clareza em Situações de Stress:** Em cenários de doença ou baixa conectividade, cada ecrã tem uma acção primária inequívoca e feedback visual explícito.

---

## 2. Identidade Visual, Paleta Cromática e Tipografia

### 2.1 Conceito Visual
A identidade **MWENYU** (inspirada na noção de vida e cuidado em línguas nacionais angolanas) transmite confiança clínica, proximidade comunitária e serenidade, com elevado contraste para leitura sob luz solar intensa no exterior.

### 2.2 Paleta Cromática (Verificada para Contraste WCAG 2.2 AA)

| Função | Nome | Código Hex | Utilização Principal | Contraste sobre `#FFFFFF` |
|---|---|---|---|:---:|
| **Primária** | Verde Saúde Profundo | `#0F6B5B` | Cabeçalhos, acções primárias, navegação activa | 6.1:1 (AA/AAA) |
| **Primária Hover** | Verde Floresta | `#0B4F43` | Estado activo/hover de botões primários | 9.2:1 (AAA) |
| **Secundária** | Azul Clínico | `#1D4E89` | Links, badges informativos, elementos profissionais | 8.3:1 (AAA) |
| **Fundo Base** | Branco Suave | `#F7F9F8` | Fundo global das páginas para menor fadiga visual | — |
| **Superfície** | Branco Puro | `#FFFFFF` | Cartões, formulários, tabelas | — |
| **Texto Principal** | Cinzento Carvão | `#1A2421` | Títulos e texto corrido | 15.8:1 (AAA) |
| **Texto Secundário** | Cinzento Ardósia | `#4A5A55` | Legendas, metadados e rótulos auxiliares | 7.0:1 (AAA) |
| **Prioridade Baixa / Sincronizado** | Verde Sucesso | `#196F3D` | Estado `Sincronizado`, prioridade baixa | 6.0:1 (AA) |
| **Prioridade Média / Pendente** | Âmbar Escuro | `#9A5B00` | Estado `Pendente de sincronização`, atenção | 5.2:1 (AA) |
| **Prioridade Alta** | Laranja Alerta | `#B44300` | Prioridade alta de encaminhamento | 5.3:1 (AA) |
| **Urgente / Erro** | Vermelho Perigo | `#B01C2E` | Sinais de perigo (`URGENTE`), erros de validação | 6.8:1 (AA) |
| **Offline / Local** | Cinzento Azulado | `#3D5266` | Banner offline, estado `Guardado localmente` | 8.0:1 (AAA) |

*Regra de acessibilidade:* Nenhuma cor transmite informação isoladamente; todas as prioridades e estados incluem rótulo textual explícito e ícone distinto.

### 2.3 Tipografia
Para evitar atrasos de carregamento de fontes externas em redes 2G/3G, utiliza-se uma **pilha de fontes de sistema moderna** (`system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif`):
* **Corpo de texto:** 16 px (`1rem`), altura de linha `1.5` (evita zoom automático indesejado em smartphones).
* **Títulos de ecrã (`h1`):** 24 px (`1.5rem`) em mobile, 28 px (`1.75rem`) em desktop, peso 700.
* **Subtítulos (`h2`/`h3`):** 20 px / 18 px, peso 600.
* **Rótulos de formulário e badges:** mínimo 14 px (`0.875rem`), peso 600.

---

## 3. Componentes de Interface e Padrões de Interacção

* **Navegação Adaptativa:**
  * *Mobile (inferior a 768 px):* Barra de navegação fixa inferior com no máximo 4 a 5 destinos principais (ícone + rótulo curto) e barra superior compacta com indicador de estado de rede/sincronização.
  * *Desktop/Tablet (768 px ou superior):* Barra lateral esquerda fixa com secções por módulo e barra superior de perfil/sincronização.
* **Formulários Simplificados:** Campos em coluna única no telemóvel, rótulos sempre visíveis acima do campo (nunca apenas placeholders), textos de ajuda curtos e validação inline com `aria-describedby`.
* **Wizard de Triagem:** Barra de progresso textual ("Passo 2 de 4"), cartões seleccionáveis de largura total com alvo táctil mínimo de 48 px de altura e botão claro de "Voltar" sem perda de respostas.
* **Estados de Carregamento:** Indicador visual leve (`htmx-indicator` com spinner CSS e texto "A carregar...") e desactivação temporária do botão de submissão para impedir cliques duplos.
* **Estados Offline e Sincronização:**
  * Banner persistente no topo quando `navigator.onLine === false`.
  * Cartão/drawer de fila de sincronização listando registos por estado (`Guardado localmente`, `Pendente de sincronização`, `Sincronizado`) e acção manual **"Sincronizar agora"**.
* **Mensagens de Erro Claras:** Estrutura fixa em duas partes: *O que aconteceu* + *O que fazer a seguir* (ex.: *"Este horário acabou de ser reservado por outro paciente. Escolha outro horário disponível abaixo."*).

---

## 4. Inventário de Ecrãs e Dashboards por Perfil

### 4.1 Ecrãs Públicos e Comuns
| ID Ecrã | Rota Base | Descrição | Suporte Offline |
|---|---|---|---|
| **UI-PUB-01** | `/` | Página inicial explicativa do MWENYU com acesso rápido a Entrar / Criar Conta e instalação PWA. | App Shell |
| **UI-PUB-02** | `/auth/login` | Início de sessão por telefone/email e palavra-passe. | Página informativa se offline |
| **UI-PUB-03** | `/auth/register` | Registo de Paciente em 2 passos com consentimento informado explícito. | Não (requer criação no servidor) |
| **UI-PUB-04** | `/offline` | Página de recurso offline indicando funcionalidades disponíveis localmente e fila pendente. | Sim (Cache-First) |
| **UI-COM-01** | `/profile` | Gestão de dados pessoais, alteração de palavra-passe e histórico de consentimentos. | Leitura básica |

### 4.2 Perfil Paciente
| ID Ecrã | Rota Base | Descrição e Componentes Principais | Suporte Offline |
|---|---|---|---|
| **UI-PAT-01** | `/patient/dashboard` | Dashboard focado em 4 acções rápidas: Iniciar Triagem, Pedir Teleconsulta, Carteira de Vacinação e Estado de Sincronização + resumo de próxima consulta/dose. | Parcial (mostra fila local) |
| **UI-PAT-02** | `/triage/new` | Wizard de triagem por etapas (queixa, sinais de perigo, sintomas/duração/intensidade, confirmação). | **Sim (IndexedDB)** |
| **UI-PAT-03** | `/triage/{id}/result` | Resultado da triagem, badge de prioridade, alerta de perigo (se aplicável), orientação não-diagnóstica e botão para pedir teleconsulta. | Parcial (resultado preliminar local) |
| **UI-PAT-04** | `/triage/history` | Lista cronológica das triagens do paciente com estado de sincronização e selo de revisão profissional. | Mostra pendentes locais |
| **UI-PAT-05** | `/telemedicine/book` | Pesquisa de disponibilidade, selecção de horário, associação opcional de triagem e submissão de pedido. | Rascunho local pendente |
| **UI-PAT-06** | `/telemedicine/appointments` | Lista de consultas futuras e passadas com filtros por estado e acções de cancelar/reagendar. | Não |
| **UI-PAT-07** | `/telemedicine/appointments/{id}` | Detalhe da consulta, botão de ligação externa para videochamada, mensagens assíncronas (HTMX) e orientações finais. | Rascunho de mensagem em fila |
| **UI-PAT-08** | `/vaccination/wallet` | Carteira digital do paciente: identificação, doses administradas, alertas de próximas doses previstas e botão de QR Code. | Snapshot opcional autorizado |
| **UI-PAT-09** | `/vaccination/qr` | Geração/visualização do QR Code seguro, contagem de validade e botão de revogação imediata. | Não (requer token do servidor) |

### 4.3 Perfil Profissional de Saúde
| ID Ecrã | Rota Base | Descrição e Componentes Principais | Suporte Offline |
|---|---|---|---|
| **UI-PRO-01** | `/professional/dashboard` | Painel operacional: consultas do dia, pedidos pendentes de confirmação, triagens prioritárias a rever e atalho de registo vacinal. | Não |
| **UI-PRO-02** | `/professional/triages` | Fila de triagens de pacientes autorizados ordenada por prioridade (`URGENTE` no topo) e estado de revisão. | Não |
| **UI-PRO-03** | `/professional/triages/{id}` | Detalhe completo das respostas de triagem, regra activada e formulário de avaliação/reclassificação profissional. | Não |
| **UI-PRO-04** | `/professional/availability` | Gestão de blocos de horários disponíveis e visualização de slots ocupados/livres. | Não |
| **UI-PRO-05** | `/professional/appointments/{id}` | Gestão da consulta: confirmar/recusar, inserir link externo validado de vídeo, trocar mensagens e registar observações clínicas. | Não |
| **UI-PRO-06** | `/professional/vaccination/record` | Pesquisa de paciente autorizado, consulta da carteira e formulário de registo de dose administrada. | Fila offline controlada (CP08) |
| **UI-PRO-07** | `/vaccination/verify` | Ecrã de verificação de QR Code com validação de token e exibição controlada da carteira do paciente. | Não |
| **UI-PRO-08** | `/epidemiology/report` | Formulário de registo de ocorrência epidemiológica (`SUSPEITO` / `CONFIRMADO`) com dados desidentificados. | Fila offline controlada (CP08) |

### 4.4 Perfil Administrador
| ID Ecrã | Rota Base | Descrição e Componentes Principais | Suporte Offline |
|---|---|---|---|
| **UI-ADM-01** | `/admin/dashboard` | Resumo institucional: utilizadores activos, profissionais pendentes de validação, unidades sanitárias e ligação ao painel epidemiológico. | Não |
| **UI-ADM-02** | `/admin/users` | Gestão de contas (filtros por perfil/estado, activação/suspensão). | Não |
| **UI-ADM-03** | `/admin/professionals` | Aprovação e verificação de profissionais de saúde e associação a unidades sanitárias. | Não |
| **UI-ADM-04** | `/admin/health-units` | CRUD de unidades sanitárias por província, município e comuna. | Não |
| **UI-ADM-05** | `/admin/catalogs` | Gestão de catálogo de vacinas, versões das regras de triagem e parâmetros gerais da plataforma. | Não |
| **UI-ADM-06** | `/epidemiology/dashboard` | Painel epidemiológico agregado: KPIs separados (`Triagens`, `Suspeitos`, `Confirmados`), filtros, comparação temporal e gráficos Chart.js. | Não |
| **UI-ADM-07** | `/admin/audit-logs` | Consulta pesquisável e filtrável de `AuditLog` (somente leitura). | Não |

---

## 5. Checklist de Acessibilidade WCAG 2.2 AA

* **Perceptível:** Contraste >= 4.5:1 (texto) e >= 3:1 (elementos gráficos/UI); atributos `alt` descritivos em ícones informativos e QR Code; tabelas de dados com `<thead>`, `<th scope="col">` e resumo acessível alternativo para gráficos Chart.js.
* **Operável:** Todos os fluxos navegáveis apenas por teclado (`Tab`, `Shift+Tab`, `Enter`, `Esc`); link "Saltar para o conteúdo principal"; indicadores de foco (`:focus-visible`) com contorno visível de 3 px; alvos tácteis >= 44×44 px.
* **Compreensível:** Atributo `<html lang="pt-PT">`; estrutura hierárquica correcta de cabeçalhos (`h1` único por página); mensagens de erro associadas aos campos via `aria-invalid` e `aria-describedby`.
* **Robusto:** HTML5 válido, regiões semânticas (`header`, `nav`, `main`, `footer`) e notificações dinâmicas HTMX/offline anunciadas via `role="status"` ou `role="alert"` (`aria-live`).
