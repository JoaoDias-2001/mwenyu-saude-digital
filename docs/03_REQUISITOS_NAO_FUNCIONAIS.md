# MWENYU Saúde Digital — Requisitos Não Funcionais, Segurança e Enquadramento Legal

**Documento:** `docs/03_REQUISITOS_NAO_FUNCIONAIS.md`  
**Estado:** `EM VALIDAÇÃO (RECONSTRUÇÃO INTEGRAL CP00)`  
**Referências Cruzadas:** `docs/04_ARQUITECTURA_TECNICA.md`, `docs/07_MAPA_DE_INTERFACES.md`, `docs/08_MATRIZ_DE_RASTREABILIDADE.md`, `docs/09_CRITERIOS_DE_ACEITACAO.md`, `docs/10_DECISOES_TECNICAS.md`

---

## 1. Requisitos de Arquitectura e Stack Tecnológica (`RNF-ARQ`)

| ID | Requisito | Critério Objectivo |
|---|---|---|
| **RNF-ARQ-01** | **Monólito Modular em 3 Camadas** | Separar rigorosamente Apresentação (Routers/Templates/HTMX), Lógica de Negócio (Services) e Persistência (Models/Repositories), sem dependências circulares entre módulos de domínio. |
| **RNF-ARQ-02** | **Conformidade Estrita com a Stack** | Utilizar exclusivamente Python 3.12, FastAPI, SQLite 3, SQLAlchemy 2, Alembic, Pydantic, HTML5, Jinja2, Bootstrap 5, CSS3, HTMX, JavaScript, PWA, Service Worker, IndexedDB, Chart.js, QRCode, Argon2, Pytest, Uvicorn e Git. Proibido introduzir React, Next.js, microserviços ou Kubernetes. |
| **RNF-ARQ-03** | **Persistência Centralizada e Integridade SQLite** | Centralizar 100% das escritas no SQLite 3 através da API FastAPI, com `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL` e `PRAGMA busy_timeout` activos em todas as ligações. |
| **RNF-ARQ-04** | **Evolução Controlada de Esquema** | Todas as alterações estruturais à base de dados devem ser versionadas via migrações Alembic em modo batch (`render_as_batch=True`), assegurando portabilidade futura para SGBD servidor (ex.: PostgreSQL) em produção. |

---

## 2. Requisitos de Interface, UX e Acessibilidade (`RNF-UX`)

| ID | Requisito | Critério Objectivo |
|---|---|---|
| **RNF-UX-01** | **Prioridade Mobile-First e Responsividade** | Todos os ecrãs devem funcionar integralmente sem scroll horizontal a partir de 360 px de largura (smartphones), adaptando-se de forma fluida a tablets (768 px) e computadores (1280 px ou superior). |
| **RNF-UX-02** | **Linguagem Simples em Português de Portugal** | Toda a interface deve estar em Português de Portugal (`lang="pt-PT"`), utilizando linguagem simples, directa e isenta de jargão clínico desnecessário nos ecrãs destinados a pacientes (especialmente na triagem e encaminhamento). |
| **RNF-UX-03** | **Acessibilidade WCAG 2.2 AA** | Cumprir contrastes mínimos de 4.5:1 para texto normal e 3:1 para elementos de interface, navegação integral por teclado, foco visível (`:focus-visible`), alvos tácteis de pelo menos 44×44 px, semântica HTML5 e anúncios `aria-live` para estados dinâmicos. |
| **RNF-UX-04** | **Desempenho em Redes 2G/3G e Autonomia de Assets** | Servir todas as bibliotecas frontend (Bootstrap 5, HTMX, Chart.js) localmente a partir de `app/static/vendor/` (zero dependências de CDNs externos), usar tipografia de sistema e manter páginas leves para carregamento rápido em ligações lentas. |
| **RNF-UX-05** | **Feedback Claro de Erros, Carregamento e Offline** | Exibir indicadores imediatos de carregamento (`htmx-indicator`), banners explícitos de estado offline/sincronização e mensagens de erro orientadas à acção, sem nunca expor stack traces técnicos ao utilizador final. |
| **RNF-UX-06** | **Dashboards Adaptados por Perfil** | Cada perfil (`Paciente`, `Profissional de Saúde`, `Administrador`) deve dispor de dashboard e navegação dedicados exclusivamente às suas acções prioritárias. |

---

## 3. Requisitos de Conectividade Limitada (`RNF-OFF`)

| ID | Requisito | Critério Objectivo |
|---|---|---|
| **RNF-OFF-01** | **Funcionamento Offline Parcial e Instalação PWA** | Fornecer `manifest.webmanifest` válido, ícones PWA e Service Worker registado que assegurem abertura da interface base e acesso à fila/formulários suportados mesmo sem cobertura de rede. |
| **RNF-OFF-02** | **Idempotência de Sincronização** | Garantir que a reexecução de um pedido de sincronização com o mesmo `client_operation_id` produz exactamente um registo persistido na base de dados. |
| **RNF-OFF-03** | **Resiliência a Interrupções e Recuperação Automática** | Quedas súbitas de rede durante o preenchimento ou submissão não podem causar perda de dados; o regresso da ligação deve retomar automaticamente a sincronização pendente. |
| **RNF-OFF-04** | **Proibição de Cache Clínica Indiscriminada** | O Service Worker **nunca** pode armazenar respostas de endpoints clínicos/API; todos os endpoints clínicos devem devolver `Cache-Control: no-store, private` e o encerramento de sessão deve limpar as stores sensíveis do IndexedDB. |
| **RNF-OFF-05** | **Isolamento de Escrita na Base de Dados** | Dispositivos clientes nunca escrevem directamente na base de dados SQLite; toda a persistência definitiva ocorre via FastAPI com validação Pydantic e controlo transaccional. |

---

## 4. Requisitos de Segurança, Privacidade e Integridade (`RNF-SEG`)

| ID | Requisito | Mecanismo Obrigatório |
|---|---|---|
| **RNF-SEG-01** | **Hashing Seguro de Palavras-Passe** | Utilizar exclusivamente **Argon2** (variante Argon2id via `argon2-cffi`) com parâmetros seguros; proibir armazenamento ou logging de palavras-passe em texto simples. |
| **RNF-SEG-02** | **Gestão Segura de Sessões** | Emitir cookies de sessão assinados/opacos com flags `HttpOnly`, `SameSite=Lax` e `Secure` (em HTTPS), rotação de identificador no login, expiração por inactividade configurável e invalidação efectiva no logout. |
| **RNF-SEG-03** | **Protecção contra CSRF** | Validar token CSRF sincronizado em todas as acções mutáveis (`POST`, `PUT`, `PATCH`, `DELETE`), tanto em formulários HTML como em pedidos HTMX via cabeçalho dedicado. |
| **RNF-SEG-04** | **Prevenção de XSS** | Manter auto-escaping activo no Jinja2, aplicar `Content-Security-Policy` restritiva (`default-src 'self'`), validar/sanitizar entradas e proibir injecção directa de HTML não confiável. |
| **RNF-SEG-05** | **Prevenção de SQL Injection** | Utilizar exclusivamente consultas parametrizadas via ORM/Core do SQLAlchemy 2; proibir concatenação directa de strings em comandos SQL. |
| **RNF-SEG-06** | **Validação Rigorosa e Cabeçalhos HTTP** | Validar 100% das entradas através de schemas Pydantic e aplicar cabeçalhos `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy` e `Cache-Control: no-store, private` nas rotas sensíveis. |
| **RNF-SEG-07** | **Controlo de Permissões e Anti-IDOR** | Centralizar verificações de perfil em `app/core/permissions.py` e validar titularidade/vínculo assistencial na camada de serviço antes de qualquer leitura ou escrita de recurso clínico. |
| **RNF-SEG-08** | **Protecção de Dados Clínicos, Consentimentos e Desidentificação** | Minimizar recolha de dados pessoais, registar consentimentos imutáveis em `ConsentRecord`, isolar observações clínicas de perfis administrativos e manter `EpidemiologicalRecord` estruturalmente desidentificado com supressão de células pequenas. |
| **RNF-SEG-09** | **Auditoria Imutável (`AuditLog`)** | Registar em modo append-only eventos críticos (autenticação, acessos negados, alterações de perfil/regras, consultas QR, registos vacinais e revisões de triagem), sem incluir dados clínicos sensíveis nos metadados de log e sem rota de eliminação. |
| **RNF-SEG-10** | **Backups e Integridade da Base de Dados** | Disponibilizar mecanismo de backup consistente do ficheiro SQLite (API de backup online SQLite, nunca cópia bruta sob escrita activa) acompanhado de verificação `PRAGMA integrity_check`. |
| **RNF-SEG-11** | **Protecção dos Identificadores QR** | Gerar tokens aleatórios criptograficamente seguros (256 bits), armazenar apenas o hash SHA-256 em `QRAccessToken`, aplicar validade limitada, revogação imediata e rate limiting no endpoint de verificação, sem expor dados clínicos no código QR. |

---

## 5. Requisitos de Manutenibilidade e Qualidade (`RNF-MAN`)

| ID | Requisito | Critério Objectivo |
|---|---|---|
| **RNF-MAN-01** | **Código Modular e Legível** | Tipagem estática Python (`type hints`), separação clara de responsabilidades por ficheiro/módulo e configuração externa por variáveis de ambiente (`.env`). |
| **RNF-MAN-02** | **Testabilidade Automatizada (Pytest)** | Suite de testes unitários, de integração, de segurança e de migrações executável com `pytest` sobre base de dados temporária isolada. |
| **RNF-MAN-03** | **Controlo de Versões e Rastreabilidade** | Repositório Git organizado por checkpoints (`CP00` a `CP11`) e documentação mantida sincronizada com a matriz de rastreabilidade (`docs/08`). |

---

## 6. Distinção: Protótipo Académico vs. Implementação Real em Serviços de Saúde

| Dimensão | Protótipo Académico (TFC — CP00 a CP11) | Implementação Real em Produção (Serviços de Saúde) |
|---|---|---|
| **Dados Utilizados** | Exclusivamente dados fictícios (`DEMO_ACADEMICO`); proibida introdução de dados reais de pacientes. | Dados pessoais e clínicos reais sob enquadramento legal e consentimento validado juridicamente. |
| **Base de Dados** | SQLite 3 centralizado em modo WAL com backups locais automatizados por script. | SGBD cliente-servidor dedicado (ex.: PostgreSQL) com replicação, encriptação em repouso (TDE/volume) e política de retenção/disaster recovery. |
| **Transporte e Rede** | Desenvolvimento local (`Uvicorn`); HTTPS obrigatório em demonstração externa. | HTTPS/TLS 1.3 obrigatório com HSTS, proxy reverso endurecido (Nginx/Caddy), WAF e gestão centralizada de certificados. |
| **Autenticação e Acesso** | Argon2id, cookies `HttpOnly`, bloqueio por falhas, RBAC e verificação administrativa de profissionais. | Adição de MFA (autenticação multifactor) para profissionais e administradores, rotação formal de segredos (KMS/Vault) e revisão periódica de acessos. |
| **Protocolos Clínicos** | Regras de demonstração configuráveis rotuladas como `DEMO_ACADEMICO`. | Regras de triagem, catálogo PAV e taxonomia epidemiológica formalmente aprovados por profissionais e autoridades sanitárias. |
| **Videoconferência** | Ligação externa validada (`meet.jit.si` ou equivalente autorizado). | Instância institucional dedicada/auto-alojada com garantias contratuais de privacidade e conformidade de saúde. |
| **Monitorização e Operação** | Logging estruturado local e `AuditLog` consultável pelo Administrador. | SIEM centralizado, alertas automáticos de intrusão, testes de penetração independentes e SLA institucional. |

---

## 7. Enquadramento Legal Angolano e Requisitos Institucionais (`PENDENTE DE VALIDAÇÃO` — `PV-06`)

Antes de qualquer piloto ou entrada em funcionamento com cidadãos reais em Angola, é obrigatória uma análise jurídica e institucional formal (**sem invocar nem inventar referências legais específicas nesta fase**), cobrindo:

1. **Legislação Angolana de Protecção de Dados Pessoais:**
   * Enquadramento dos **dados relativos à saúde como dados sensíveis**, exigindo base de licitude reforçada, consentimento explícito e informado, minimização de dados, definição de prazos de conservação e direitos dos titulares (acesso, rectificação e revogação).
   * Verificação da necessidade de notificação ou autorização prévia junto da **Agência de Protecção de Dados (APD)** de Angola para o tratamento de dados sensíveis de saúde e para eventuais transferências internacionais de dados (particularmente no uso de serviços externos de videoconferência).
2. **Enquadramento Sectorial de Saúde e Telemedicina:**
   * Validação junto do **Ministério da Saúde (MINSA)** quanto aos protocolos clínicos de triagem, alinhamento oficial com o Programa Alargado de Vacinação (PAV) e integração com os fluxos de vigilância epidemiológica nacionais.
   * Análise dos requisitos deontológicos e de validação de cédulas profissionais junto das **ordens profissionais de saúde** competentes em Angola, bem como das normas aplicáveis à prática de telemedicina e à guarda de registos clínicos.
3. **Requisitos Institucionais de Governação:**
   * Definição formal do responsável pelo tratamento de dados, encarregado de protecção de dados, política de resposta a incidentes de segurança e termos de responsabilidade das unidades sanitárias participantes.
