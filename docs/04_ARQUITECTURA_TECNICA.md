# MWENYU Saúde Digital — Arquitectura Técnica

**Documento:** `docs/04_ARQUITECTURA_TECNICA.md`  
**Estado:** `EM VALIDAÇÃO (RECONSTRUÇÃO INTEGRAL CP00)`  
**Referências Cruzadas:** `docs/02_REQUISITOS_FUNCIONAIS.md`, `docs/03_REQUISITOS_NAO_FUNCIONAIS.md`, `docs/05_MODELO_DE_DADOS.md`, `docs/10_DECISOES_TECNICAS.md`

---

## 1. Estilo Arquitectónico e Camadas

O MWENYU adopta um **Monólito Modular em 3 Camadas** sobre Python 3.12 e FastAPI (`ADR-001`), concebido para máxima clareza estrutural, baixa sobrecarga operacional e desempenho consistente em redes limitadas.

### 1.1 Separação em Três Camadas

| Camada | Componentes Principais | Responsabilidades Estritas | Restrições |
|---|---|---|---|
| **1. Apresentação** | `app/routers/` (HTML/Jinja2/HTMX), `app/api/v1/` (JSON), `app/templates/`, `app/static/` (CSS, JS, PWA, Vendor) | Receber pedidos HTTP, validar entrada via `app/schemas/` (Pydantic), aplicar dependências de sessão/CSRF/RBAC e devolver HTML renderizado, fragmentos HTMX ou respostas JSON. | **Proibido** conter regras de negócio complexas ou queries SQL directas. |
| **2. Lógica de Negócio** | `app/services/` | Orquestrar casos de uso, executar o motor determinístico de triagem (`TriageEngine`), validar conflitos de agenda e regras de telemedicina (`TelemedicineService`), gerir vacinação/QR, agregações epidemiológicas (`EpidemiologyService`), sincronização idempotente e auditoria (`AuditService`). | **Proibido** depender de objectos HTTP/Request do FastAPI ou de renderização Jinja2. |
| **3. Persistência de Dados** | `app/models/`, `app/repositories/`, `app/core/database.py`, `migrations/` | Definir o modelo relacional SQLAlchemy 2, executar consultas parametrizadas, garantir integridade referencial (`PRAGMA foreign_keys = ON`) e gerir migrações Alembic. | **Proibido** tomar decisões de negócio fora das restrições de integridade de dados. |

---

## 2. Stack Tecnológica Prevista e Papel de Cada Tecnologia

| Camada / Função | Tecnologia | Papel Exacto no MWENYU |
|---|---|---|
| Linguagem e Runtime | **Python 3.12** | Base de execução do backend e dos testes. |
| Framework Web / API | **FastAPI** + **Uvicorn** | Servidor ASGI, roteamento web/API, injecção de dependências e documentação OpenAPI em desenvolvimento. |
| Validação e Contratos | **Pydantic** | Validação rigorosa de formulários, payloads JSON, sincronização offline e configurações (`pydantic-settings`). |
| Persistência e Migrações | **SQLite 3** + **SQLAlchemy 2** + **Alembic** | Base de dados relacional centralizada (modo WAL), ORM tipado com queries parametrizadas e migrações batch versionadas. |
| Apresentação e UI | **HTML5** + **Jinja2** + **Bootstrap 5** + **CSS3** | Renderização server-side mobile-first, acessível (WCAG 2.2 AA) e leve sem frameworks SPA. |
| Interactividade e Gráficos | **HTMX** + **JavaScript** + **Chart.js** | Actualizações parciais leves (mensagens, filtros, etapas), lógica offline/IndexedDB e gráficos epidemiológicos agregados. |
| Offline / Mobile | **PWA** + **Service Worker** + **IndexedDB** | Instalação em smartphones, cache selectiva de estáticos e fila local temporária de sincronização. |
| Segurança e QR | **Argon2** + **QRCode** | Hashing seguro de palavras-passe (Argon2id) e geração server-side de imagens QR para tokens opacos. |
| Qualidade e Versionamento | **Pytest** + **Git** | Testes unitários, integração, segurança e migrações; controlo de versões por checkpoint. |

*Exclusões deliberadas (`ADR-001`, `ADR-002`):* React, Next.js, microserviços e Kubernetes são excluídos por introduzirem complexidade, peso de bundle e custo operacional incompatíveis com o contexto remoto angolano e o âmbito académico do projecto.

---

## 3. Módulos Funcionais e Regras de Comunicação Interna

| Código | Módulo | Responsabilidade Principal | Dependências Permitidas |
|---|---|---|---|
| `MOD-CORE` | Núcleo Transversal (`app/core/`) | Configurações, sessão SQLite/SQLAlchemy, Argon2/sessões/CSRF (`security.py`), RBAC (`permissions.py`), logging e `AuditService`. | Nenhuma dependência de módulos de domínio. |
| `MOD-AUTH` | Autenticação e Perfis | Registo, login/logout, gestão de `User`, `PatientProfile`, `ProfessionalProfile` e `ConsentRecord`. | `MOD-CORE`. |
| `MOD-ADMIN` | Administração | Gestão de utilizadores, verificação de profissionais, `HealthUnit`, catálogos (`Vaccine`, `TriageRule`), parâmetros e consulta de `AuditLog`. | `MOD-CORE`, `MOD-AUTH`. |
| `MOD-TRIAGE` | Módulo A — Triagem | Fluxo por etapas, `TriageEngine` determinístico, sinais de perigo, histórico e revisão profissional. | `MOD-CORE`, `MOD-AUTH`, publica evento/registo desidentificado para `MOD-EPIDEMIO` via serviço. |
| `MOD-TELEMED` | Módulo B — Telemedicina | Disponibilidades, agendamentos sem colisão, ciclo de estados, link vídeo validado, mensagens e observações. | `MOD-CORE`, `MOD-AUTH`, referência opcional de leitura a `TriageSession` (`MOD-TRIAGE`). |
| `MOD-VACCINE` | Módulo C — Vacinação | Catálogo, registo de doses, cálculo de próximas doses, geração e verificação auditada de QR Code (`QRAccessToken`). | `MOD-CORE`, `MOD-AUTH`, `MOD-ADMIN` (`HealthUnit`, `Vaccine`). |
| `MOD-EPIDEMIO` | Módulo D — Epidemiologia | Registo desidentificado (`TRIAGEM`, `SUSPEITO`, `CONFIRMADO`), agregações, supressão de células pequenas, filtros e séries Chart.js. | `MOD-CORE`, `MOD-ADMIN` (`HealthUnit`). **Proibido consultar `PatientProfile`.** |
| `MOD-SYNC` | Sincronização Offline | Endpoint `POST /api/v1/sync/push`, deduplicação por `client_operation_id`, encaminhamento para serviços de domínio e resolução de conflitos. | `MOD-CORE` + serviços de `MOD-TRIAGE`, `MOD-TELEMED`, `MOD-VACCINE`, `MOD-EPIDEMIO`. |

*Regra de desacoplamento:* Nenhum módulo acede directamente às tabelas privadas de outro módulo contornando a respectiva camada de serviço; dependências circulares entre serviços são proibidas.

---

## 4. Estrutura Modular de Pastas e Ficheiros

```text
mwenyu/
├── .env.example
├── .gitignore
├── alembic.ini
├── pyproject.toml
├── requirements.txt
├── docs/                                # Documentação completa (01 a 11)
├── migrations/
│   ├── env.py                           # Configurado com render_as_batch=True
│   ├── script.py.mako
│   └── versions/                        # Migrações Alembic versionadas por checkpoint
├── scripts/
│   ├── backup_sqlite.py                 # Backup consistente online SQLite (CP09)
│   └── seed_demo.py                     # Dados fictícios DEMO_ACADEMICO (CP11)
├── app/
│   ├── __init__.py
│   ├── main.py                          # Fábrica create_app(), middlewares, montagem static/routers
│   ├── core/
│   │   ├── config.py                    # Pydantic Settings + guardrails de produção
│   │   ├── database.py                  # Engine SQLAlchemy 2, PRAGMAs WAL/FK, get_db()
│   │   ├── logging.py                   # Logging estruturado sem dados clínicos
│   │   ├── security.py                  # Argon2id, sessões HttpOnly, CSRF, tokens SHA-256 (CP02)
│   │   └── permissions.py               # Dependências RBAC e verificação de titularidade (CP02)
│   ├── models/                          # Modelos ORM SQLAlchemy 2 (base.py + domínios)
│   ├── schemas/                         # Schemas Pydantic de entrada/saída por domínio
│   ├── repositories/                    # Acesso a dados parametrizado por domínio
│   ├── services/                        # Regras de negócio (TriageEngine, TelemedicineService,
│   │                                    # VaccinationService, EpidemiologyService, SyncService, AuditService)
│   ├── routers/                         # Routers HTML/Jinja2/HTMX (web.py, auth.py, triage.py,
│   │                                    # telemedicine.py, vaccination.py, epidemiology.py, admin.py)
│   ├── api/
│   │   └── v1/                          # Endpoints JSON (health.py, sync.py, epidemiology_api.py)
│   ├── templates/                       # Templates Jinja2 (base.html, partials/, por módulo)
│   └── static/
│       ├── css/                         # Estilos próprios (app.css)
│       ├── js/                          # JS leve (sync.js, indexeddb.js, charts.js, qr.js)
│       ├── vendor/                      # Assets locais (Bootstrap 5, HTMX, Chart.js — sem CDNs)
│       └── pwa/                         # manifest.webmanifest, sw.js, ícones PWA
└── tests/
    ├── conftest.py                      # BD SQLite temporária isolada (WAL + FK) e TestClient
    ├── test_health.py                   # Testes de fundação e segurança base (CP01)
    ├── test_migrations.py               # Testes reais de upgrade/downgrade Alembic (CP01)
    └── ...                              # Suites por módulo/segurança/sync (CP02–CP10)
```

---

## 5. Arquitectura de Conectividade Limitada (`MOD-SYNC`)

### 5.1 Separação Estrita de Armazenamento no Cliente
1. **Service Worker (`app/static/pwa/sw.js`) — Apenas Estáticos:**
   * Estratégia *Cache-First* apenas para o App Shell (`/offline`, CSS, JS próprios, `vendor/`, ícones e manifesto).
   * Estratégia *Network-Only* obrigatória para todas as rotas `/api/*`, `/auth/*`, `/triage/*`, `/telemedicine/*`, `/vaccination/*`, `/epidemiology/*` e `/admin/*`. **Nenhuma resposta clínica entra na Cache API.**
2. **IndexedDB (`mwenyu_offline_db`) — Apenas Fila Estruturada e Metadados Mínimos:**
   * `sync_queue`: operações criadas offline contendo `client_operation_id` (UUIDv4), `operation_type`, `payload`, `expected_version`, `state`, `created_at` e `last_error`.
   * `triage_rules_cache`: versão pública das regras determinísticas de triagem activas para permitir orientação preliminar offline.
   * `wallet_snapshot` *(opcional, apenas com consentimento explícito `OFFLINE_LOCAL_CACHE`)*: resumo mínimo da própria carteira.
   * **Limpeza Obrigatória:** Ao terminar sessão (`logout`) ou trocar de conta no dispositivo, o cliente limpa integralmente `sync_queue` (avisando antes se houver pendências) e `wallet_snapshot`.

### 5.2 Máquina de Estados de Sincronização (3 Estados Obrigatórios)
1. **`Guardado localmente`:** Operação persistida em IndexedDB enquanto o utilizador ainda edita/revê ou aguarda confirmação de submissão.
2. **`Pendente de sincronização`:** Operação finalizada pelo utilizador e colocada em `sync_queue`, pronta a ser enviada assim que exista conectividade.
3. **`Sincronizado`:** Operação aceite e confirmada de forma transaccional pelo servidor FastAPI (ou reconhecida como já sincronizada por idempotência).

### 5.3 Protocolo de Sincronização, Deduplicação e Conflitos
1. **Envio Centralizado:** Quando o evento `online` é detectado (ou por acção manual), `sync.js` envia as operações pendentes por ordem cronológica para `POST /api/v1/sync/push` com cookie de sessão e token CSRF válidos.
2. **Idempotência:** O servidor verifica `client_operation_id` na tabela destino. Se já existir para o mesmo utilizador, devolve estado `ALREADY_SYNCED` sem duplicar dados; se não existir, executa a operação dentro de transacção ACID no SQLite.
3. **Política de Conflitos (`ADR-010`):**
   * *Operações append-only* (nova triagem, mensagem de consulta, registo vacinal/epidemiológico): idempotência por `client_operation_id`.
   * *Colisão de recurso partilhado* (ex.: slot de teleconsulta já reservado por outro paciente): servidor devolve HTTP 409 com código estruturado (`SLOT_CONFLICT`); o cliente preserva os dados preenchidos e permite escolher outro horário.
   * *Edição concorrente de registo mutável*: verificação de `expected_version` contra a coluna `version` no servidor; divergência devolve HTTP 409 (`VERSION_CONFLICT`) sem sobrescrita silenciosa.
   * *Sessão expirada*: resposta HTTP 401 interrompe o lote mantendo todos os itens em `Pendente de sincronização` até nova autenticação.

---

## 6. Arquitectura de Segurança Transversal

* **Autenticação e Sessões:** `app/core/security.py` encapsula Argon2id, assinatura/validação de cookies de sessão `HttpOnly` + `SameSite=Lax`, geração/validação de tokens CSRF e hash SHA-256 para tokens QR.
* **Autorização em Profundidade:** `app/core/permissions.py` valida papel e estado `is_active`/`is_verified` nas rotas, enquanto cada Service valida titularidade ou vínculo assistencial ao nível do registo.
* **Protecção HTTP:** Middleware em `app/main.py` aplica `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Content-Security-Policy` e `Cache-Control: no-store, private` em rotas sensíveis.
* **Auditoria Centralizada:** `AuditService` grava registos imutáveis em `AuditLog` dentro da camada de serviço sem incluir payloads clínicos sensíveis.
