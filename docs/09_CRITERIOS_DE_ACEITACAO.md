# MWENYU Saúde Digital — Planeamento de Testes e Critérios de Aceitação

**Documento:** `docs/09_CRITERIOS_DE_ACEITACAO.md`  
**Estado:** `EM VALIDAÇÃO (CP00)`  
**Ferramenta Principal:** Pytest (+ cliente HTTP/ASGI FastAPI e testes de simulação de rede no navegador)  
**Referências Cruzadas:** `docs/02_REQUISITOS_FUNCIONAIS.md`, `docs/03_REQUISITOS_NAO_FUNCIONAIS.md`, `docs/08_MATRIZ_DE_RASTREABILIDADE.md`

---

## 1. Estratégia Global de Testes

1. **Testes Unitários (Pytest):** Validação isolada do motor determinístico de triagem (`TriageEngine`), hashing Argon2, geração/verificação de hashes de tokens QR, cálculos de próximas doses vacinais, regras de supressão epidemiológica e resolução de conflitos de sincronização.
2. **Testes de Integração (Pytest + SQLite temporário):** Validação ponta-a-ponta de routers, serviços, repositórios, migrações Alembic, controlos RBAC e integridade transaccional.
3. **Testes de Segurança:** Verificação automatizada de CSRF, XSS, SQL Injection, IDOR, expiração/revogação de sessões e tokens QR, e cabeçalhos HTTP de protecção.
4. **Testes de Conectividade Limitada e Responsividade:** Simulação controlada em navegador (DevTools Network Throttling / Offline Mode) e validação multi-resolução (360 px, 768 px, 1280 px) e acessibilidade WCAG 2.2 AA.

---

## 2. Catálogo de Cenários de Teste

### 2.1 Autenticação (`CT-AUT`)
* **CT-AUT-01:** Registo de Paciente válido exige consentimento informado, persiste hash Argon2id (não texto simples) e cria `ConsentRecord` e `AuditLog`.
* **CT-AUT-02:** Tentativa de registo sem consentimento informado é rejeitada com erro claro de validação.
* **CT-AUT-03:** Login válido cria cookie de sessão com flags `HttpOnly` e `SameSite=Lax`; logout invalida a sessão no servidor.
* **CT-AUT-04:** 5 tentativas falhadas consecutivas activam bloqueio temporário e registam `LOGIN_FAILED` em `AuditLog`.
* **CT-AUT-05:** Profissional não verificado (`is_verified=False`) não consegue aceder a funcionalidades clínicas até aprovação pelo Administrador.

### 2.2 Permissões e Controlo de Acesso (`CT-PERM`)
* **CT-PERM-01:** Paciente A tenta aceder à triagem, consulta ou carteira vacinal do Paciente B (IDOR) → resposta HTTP 403 e registo `DENIED` em `AuditLog`.
* **CT-PERM-02:** Paciente tenta aceder a rotas administrativas (`/admin/*`) ou de registo vacinal → HTTP 403.
* **CT-PERM-03:** Administrador tenta aceder a mensagens privadas de teleconsulta ou notas clínicas individuais → HTTP 403.
* **CT-PERM-04:** Profissional tenta avaliar triagem ou consultar mensagens de paciente sem relação assistencial autorizada → HTTP 403.
* **CT-PERM-05:** Utilizador não autenticado é redireccionado para login em rotas web e recebe HTTP 401 em rotas `/api/v1/*`.

### 2.3 Triagem de Sintomas (`CT-TRI`)
* **CT-TRI-01:** Submissão de questionário por etapas com duração e intensidade válidas produz classificação determinística reprodutível (`TriageResult`).
* **CT-TRI-02:** Presença de sinal de perigo (red flag) sobrepõe regras secundárias e devolve prioridade `URGENTE` com alerta destacado.
* **CT-TRI-03:** O resultado exibe aviso explícito de que não constitui diagnóstico médico e grava `rule_snapshot_version`.
* **CT-TRI-04:** Alteração posterior de uma `TriageRule` cria nova versão e não altera retroactivamente resultados de triagens anteriores.
* **CT-TRI-05:** Profissional autorizado revê triagem e regista `professional_priority_override`, preservando a prioridade original.
* **CT-TRI-06:** Submissão incompleta ou com valores fora de escala é bloqueada com mensagem de erro compreensível.

### 2.4 Agendamentos de Telemedicina (`CT-TEL`)
* **CT-TEL-01:** Profissional cria bloco de disponibilidade; sistema bloqueia criação de bloco sobreposto para o mesmo profissional.
* **CT-TEL-02:** Paciente solicita consulta num slot livre associando triagem recente → estado `REQUESTED`.
* **CT-TEL-03:** Tentativa concorrente de dois pacientes reservarem o mesmo slot → apenas o primeiro sucede; o segundo recebe conflito claro (HTTP 409).
* **CT-TEL-04:** Profissional confirma consulta e insere URL externa de vídeo de domínio autorizado; URL de domínio não autorizado é rejeitada.
* **CT-TEL-05:** Cancelamento e reagendamento exigem motivo (no cancelamento/recusa), actualizam o estado e libertam o slot anterior.

### 2.5 Comunicação e Observações (`CT-COM`)
* **CT-COM-01:** Paciente e Profissional atribuído trocam mensagens assíncronas na consulta confirmada, preservando ordem cronológica.
* **CT-COM-02:** Envio de mensagem em consulta cancelada ou pertencente a terceiros é rejeitado.
* **CT-COM-03:** Profissional regista `clinical_observations` e `patient_guidance_summary`; o paciente visualiza apenas o resumo de orientações partilhado.

### 2.6 Carteira Digital de Vacinação (`CT-VAC`)
* **CT-VAC-01:** Profissional regista administração de dose válida; sistema grava profissional responsável, unidade sanitária e calcula `next_due_date`.
* **CT-VAC-02:** Tentativa de duplicar exactamente a mesma dose na mesma data para o mesmo paciente é impedida por restrição de integridade.
* **CT-VAC-03:** Paciente visualiza histórico cronológico e alertas visuais de próximas doses previstas.
* **CT-VAC-04:** Paciente não consegue criar, editar ou apagar os seus próprios registos vacinais.

### 2.7 QR Code Seguro (`CT-QR`)
* **CT-QR-01:** Conteúdo decodificado do QR Code contém apenas a URL de verificação com token opaco (verificação automática de ausência de nome, data de nascimento ou vacinas no payload do QR).
* **CT-QR-02:** A base de dados armazena exclusivamente o hash SHA-256 do token, nunca o token em texto limpo.
* **CT-QR-03:** Token válido apresentado por Profissional autenticado exibe a carteira do paciente e cria registo `QR_VERIFY` em `AuditLog`.
* **CT-QR-04:** Token expirado ou revogado manualmente pelo paciente devolve acesso negado e não expõe quaisquer dados.
* **CT-QR-05:** Múltiplas tentativas inválidas no endpoint `/vaccination/verify` accionam limitação de taxa (rate limiting).

### 2.8 Indicadores Epidemiológicos (`CT-EPI`)
* **CT-EPI-01:** O painel separa explicitamente contagens e séries de `TRIAGEM`, `SUSPEITO` e `CONFIRMADO` (nunca somadas sem discriminação).
* **CT-EPI-02:** Filtros combinados (condição, província, município, intervalo de datas) devolvem totais exactos face à base de dados.
* **CT-EPI-03:** Modo de comparação temporal calcula correctamente a variação entre dois períodos seleccionados.
* **CT-EPI-04:** Respostas JSON do painel não contêm qualquer campo identificativo de pacientes (nome, telefone, BI, ID de paciente).
* **CT-EPI-05:** Grupos com contagem inferior ao limiar configurado são suprimidos/agrupados para prevenir reidentificação.

### 2.9 Sincronização Offline (`CT-SYNC`)
* **CT-SYNC-01:** Operação criada offline entra em IndexedDB como `Guardado localmente` e passa a `Pendente de sincronização` após submissão.
* **CT-SYNC-02:** Envio via `POST /api/v1/sync/push` persiste no SQLite central e transita o registo para `Sincronizado`.
* **CT-SYNC-03:** Reenvio do mesmo lote com o mesmo `client_operation_id` não cria duplicados na BD e devolve confirmação idempotente.
* **CT-SYNC-04:** Conflito de agendamento devolve HTTP 409 estruturado, mantendo os dados no cliente para ajuste pelo utilizador.
* **CT-SYNC-05:** Conflito de versão optimista (`expected_version` desactualizada) impede sobrescrita silenciosa.
* **CT-SYNC-06:** Nenhuma rota clínica é armazenada na Cache API do Service Worker e o logout limpa as stores sensíveis do IndexedDB.
* **CT-SYNC-07:** Sessão expirada (HTTP 401) durante sincronização preserva a fila pendente sem perda de dados até reautenticação.

### 2.10 Integridade de Dados (`CT-INT`)
* **CT-INT-01:** `PRAGMA foreign_keys = ON` impede inserção de registos órfãos (ex.: `TriageAnswer` sem `TriageSession`, `VaccinationRecord` sem `Vaccine`).
* **CT-INT-02:** Falha intermédia numa operação composta (ex.: criação de `TriageSession` + `TriageAnswer` + `TriageResult`) executa rollback transaccional completo.
* **CT-INT-03:** `PRAGMA integrity_check` retorna `ok` após ciclos de escrita concorrente e restauração de backup SQLite.

### 2.11 Segurança (`CT-SEG`)
* **CT-SEG-01:** Verificação de parâmetros Argon2 e ausência de palavras-passe em logs ou respostas.
* **CT-SEG-02:** Expiração automática de sessão por inactividade e rotação de cookie após login.
* **CT-SEG-03:** Pedidos `POST`/`PUT`/`DELETE` sem token CSRF válido (HTML ou HTMX) são rejeitados com HTTP 403.
* **CT-SEG-04:** Injecção de payloads XSS (`script`, atributos `onerror`) em mensagens, nomes e observações é neutralizada no HTML renderizado e bloqueada por CSP.
* **CT-SEG-05:** Payloads de SQL Injection em filtros de pesquisa, login e parâmetros de URL são neutralizados pelas queries parametrizadas.
* **CT-SEG-06:** Tentativas de apagar ou alterar `AuditLog` via aplicação são impossíveis.
* **CT-SEG-07:** Todos os endpoints clínicos devolvem cabeçalhos `Cache-Control: no-store, private`, `X-Content-Type-Options: nosniff` e `X-Frame-Options: DENY`.

### 2.12 Responsividade e Acessibilidade (`CT-UX`)
* **CT-UX-01:** Verificação visual e funcional em 360×800 px (smartphone), 768×1024 px (tablet) e 1366×768 px (desktop) sem overflow horizontal.
* **CT-UX-02:** Navegação integral dos fluxos críticos apenas por teclado, com foco visível.
* **CT-UX-03:** Auditoria de contraste WCAG 2.2 AA e áreas tácteis >= 44×44 px.
* **CT-UX-04:** Confirmação de terminologia em Português de Portugal e ausência de mensagens técnicas cruas para o utilizador.

---

## 3. Simulações Obrigatórias de Conectividade Limitada

| ID | Cenário Simulado | Procedimento de Execução | Resultado Esperado |
|---|---|---|---|
| **SIM-NET-01** | **Ligação lenta (Slow 3G / 2G)** | Aplicar throttling (ex.: 400 kbps, latência 600 ms) no navegador e percorrer login, triagem e carteira. | Indicadores de carregamento visíveis, interacções HTMX funcionais sem timeouts prematuros e payload reduzido. |
| **SIM-NET-02** | **Interrupção súbita da Internet** | Cortar rede a meio do preenchimento de uma triagem e concluir a submissão. | Banner offline surge imediatamente; triagem é salva em IndexedDB como `Guardado localmente` → `Pendente de sincronização` sem erro fatal. |
| **SIM-NET-03** | **Recuperação automática da ligação** | Restabelecer conectividade mantendo a aplicação aberta. | `sync.js` detecta retorno da rede, sincroniza automaticamente a fila e actualiza o estado para `Sincronizado`. |
| **SIM-NET-04** | **Sincronização de múltiplas operações pendentes** | Acumular 3 operações offline (ex.: triagem + 2 mensagens) e restabelecer rede. | Todas são sincronizadas por ordem cronológica, com actualização progressiva do contador até zero pendências. |
| **SIM-NET-05** | **Tentativa de duplicação** | Interromper rede imediatamente após o servidor receber o pedido (antes do cliente receber HTTP 200) e forçar reenvio do mesmo lote. | Servidor reconhece `client_operation_id`, devolve `ALREADY_SYNCED` e existe exactamente 1 registo no SQLite. |
| **SIM-NET-06** | **Conflito de actualização / agendamento** | Offline: Paciente A pede slot 10:00. Online: Paciente B reserva slot 10:00. Paciente A recupera rede e sincroniza. | Servidor devolve HTTP 409; Paciente A não perde dados preenchidos, vê aviso claro e escolhe novo horário. |

---

## 4. Critérios Objectivos de Aprovação por Checkpoint (`CP00` a `CP11`)

| Checkpoint | Objectivos | Critérios Objectivos de Aprovação (Definition of Done) |
|---|---|---|
| **CP00 — Especificação e arquitectura** | Definir requisitos, arquitectura, modelo de dados, UX/UI, segurança, testes e decisões técnicas. | Os 10 documentos em `docs/` completos, interligados e consistentes; itens clínicos/legais não validados marcados como `PENDENTE DE VALIDAÇÃO`; zero código de aplicação criado antes da aprovação formal. |
| **CP01 — Fundação técnica** | Criar estrutura modular, configuração FastAPI, SQLite (WAL/FK), SQLAlchemy 2, Alembic e Pytest. | Aplicação arranca com Uvicorn (`/api/v1/health` responde HTTP 200); `alembic upgrade head` cria esquema base limpo; `pytest` executa com sucesso. |
| **CP02 — Autenticação e utilizadores** | Implementar perfis, Argon2, sessões seguras, CSRF, RBAC, consentimentos e `AuditLog`. | Todos os cenários `CT-AUT-*` e `CT-PERM-*` base a passar; gestão de unidades e verificação de profissionais operacionais. |
| **CP03 — Interface e UX** | Implementar layout mobile-first, identidade visual, navegação por perfil, componentes HTMX e WCAG 2.2 AA. | Ecrãs base validados em 360 px / 768 px / 1366 px; `CT-UX-01` a `CT-UX-04` conformes; todos os assets servidos localmente sem CDNs. |
| **CP04 — Triagem de sintomas** | Implementar wizard por etapas, `TriageEngine` determinístico, sinais de perigo, histórico e avaliação profissional. | `CT-TRI-01` a `CT-TRI-06` a passar; regras de demonstração claramente identificadas como académicas/configuráveis. |
| **CP05 — Telemedicina** | Implementar disponibilidade, pedidos, confirmação/cancelamento/reagendamento, mensagens, link vídeo externo e observações. | `CT-TEL-01` a `CT-TEL-05` e `CT-COM-01` a `CT-COM-03` a passar; zero double-booking; validação estrita de URL externa. |
| **CP06 — Carteira digital de vacinação** | Implementar catálogo, registo de doses, próximas doses previstas, QR Code seguro e consulta autorizada. | `CT-VAC-01` a `CT-VAC-04` e `CT-QR-01` a `CT-QR-05` a passar; zero dados clínicos no QR Code; auditoria activa. |
| **CP07 — Monitoramento epidemiológico** | Implementar registo, desidentificação, agregações, supressão, filtros, comparação temporal e gráficos Chart.js. | `CT-EPI-01` a `CT-EPI-05` a passar; distinção inequívoca entre `TRIAGEM`, `SUSPEITO` e `CONFIRMADO`. |
| **CP08 — Conectividade limitada e sincronização** | Implementar PWA instalável, SW selectivo, IndexedDB, 3 estados de sincronização, deduplicação e resolução de conflitos. | `CT-SYNC-01` a `CT-SYNC-07` e `SIM-NET-01` a `SIM-NET-06` validados com sucesso; zero cache clínica no SW. |
| **CP09 — Segurança e integridade** | Endurecer controlos de segurança, headers, rate limiting, auditoria completa e script de backup SQLite. | `CT-SEG-01` a `CT-SEG-07` e `CT-INT-01` a `CT-INT-03` a passar a 100%; teste de backup e restauro validado. |
| **CP10 — Testes e validação** | Executar regressão completa Pytest, simulações de rede, acessibilidade e revisão contra matriz de rastreabilidade. | 100% da suite automatizada verde; zero defeitos críticos ou elevados abertos; relatório de validação concluído. |
| **CP11 — Finalização e demonstração** | Preparar dados fictícios de demonstração (`seed_demo.py`), guia de instalação/execução e revisão final dos artefactos TFC. | Demonstração completa dos 4 módulos + modo offline reproduzível em ambiente limpo; documentação final alinhada com o código. |
