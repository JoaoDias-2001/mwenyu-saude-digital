# MWENYU Saúde Digital — Matriz de Rastreabilidade

**Documento:** `docs/08_MATRIZ_DE_RASTREABILIDADE.md`  
**Estado:** `EM VALIDAÇÃO (CP00)`  
**Finalidade:** Garantir rastreabilidade bidireccional completa entre objectivos académicos, requisitos funcionais/não funcionais, módulos arquitectónicos, entidades de dados, checkpoints e casos de teste.

---

## 1. Matriz Principal de Rastreabilidade (Objectivos → Requisitos → Módulos → Testes)

| Objectivo | Requisitos Associados | Módulo | Entidades Principais | Checkpoint | Casos de Teste (`docs/09`) |
|---|---|---|---|---|---|
| **OBJ-01** (Triagem determinística de sintomas) | `RF-TRI-01` a `RF-TRI-10`, `RNF-UX-02` | `MOD-TRIAGE` | `TriageRule`, `TriageSession`, `TriageAnswer`, `TriageResult` | `CP04` | `CT-TRI-01` a `CT-TRI-06`, `CT-INT-01` |
| **OBJ-02** (Telemedicina e gestão de consultas) | `RF-TEL-01` a `RF-TEL-09` | `MOD-TELEMED` | `ProfessionalAvailability`, `Appointment`, `ConsultationMessage` | `CP05` | `CT-TEL-01` a `CT-TEL-05`, `CT-COM-01` a `CT-COM-03` |
| **OBJ-03** (Carteira digital de vacinação e QR) | `RF-VAC-01` a `RF-VAC-09`, `RNF-SEG-11` | `MOD-VACCINE` | `Vaccine`, `VaccinationRecord`, `QRAccessToken`, `AuditLog` | `CP06`, `CP09` | `CT-VAC-01` a `CT-VAC-04`, `CT-QR-01` a `CT-QR-05` |
| **OBJ-04** (Monitoramento epidemiológico agregado) | `RF-EPI-01` a `RF-EPI-08`, `RNF-SEG-08` | `MOD-EPIDEMIO` | `EpidemiologicalRecord`, `HealthUnit` | `CP07` | `CT-EPI-01` a `CT-EPI-05` |
| **OBJ-05** (Conectividade limitada e sincronização) | `RF-OFF-01` a `RF-OFF-07`, `RNF-OFF-01` a `RNF-OFF-05` | `MOD-SYNC` | `TriageSession`, `Appointment`, `ConsultationMessage`, `VaccinationRecord`, `EpidemiologicalRecord` (`client_operation_id`) | `CP08`, `CP10` | `CT-SYNC-01` a `CT-SYNC-07`, `SIM-NET-01` a `SIM-NET-06` |
| **OBJ-06** (Segurança, RBAC, auditoria e UX acessível) | `RF-AUT-01` a `RF-AUT-06`, `RF-ADM-01` a `RF-ADM-06`, `RNF-ARQ-01` a `RNF-ARQ-04`, `RNF-UX-01` a `RNF-UX-06`, `RNF-SEG-01` a `RNF-SEG-11`, `RNF-MAN-01` a `RNF-MAN-03` | `MOD-CORE`, `MOD-AUTH`, `MOD-ADMIN` | `User`, `PatientProfile`, `ProfessionalProfile`, `HealthUnit`, `ConsentRecord`, `AuditLog` | `CP01`, `CP02`, `CP03`, `CP09`, `CP10`, `CP11` | `CT-AUT-01` a `CT-AUT-05`, `CT-PERM-01` a `CT-PERM-05`, `CT-SEG-01` a `CT-SEG-07`, `CT-UX-01` a `CT-UX-04`, `CT-INT-02`, `CT-INT-03` |

---

## 2. Rastreabilidade Detalhada por Requisito Crítico de Segurança e Integridade

| Requisito | Mecanismo Arquitectónico (`docs/04`) | Controlo de Dados (`docs/05`) | Verificação (`docs/09`) |
|---|---|---|---|
| `RNF-SEG-01` (Argon2) | `app/core/security.py` | `User.password_hash` | `CT-AUT-01`, `CT-SEG-01` |
| `RNF-SEG-02` (Sessões) | Cookie `HttpOnly`, `SameSite=Lax`, expiração | Gestão de sessão / rotação | `CT-AUT-03`, `CT-SEG-02` |
| `RNF-SEG-03` (CSRF) | Middleware/dependência CSRF + header HTMX | Token por sessão | `CT-SEG-03` |
| `RNF-SEG-04` (XSS) | Auto-escaping Jinja2 + CSP | Validação Pydantic | `CT-SEG-04` |
| `RNF-SEG-05` (SQLi) | Queries parametrizadas SQLAlchemy 2 | ORM/Core tipado | `CT-SEG-05` |
| `RNF-SEG-07` (RBAC/IDOR) | `app/core/permissions.py` + checks nos Services | FK de titularidade | `CT-PERM-01` a `CT-PERM-05` |
| `RNF-SEG-09` (Auditoria) | `AuditService` append-only | `AuditLog` sem rota de delete | `CT-SEG-06`, `CT-INT-03` |
| `RNF-SEG-11` (QR Seguro) | Token 256-bit opaco; zero dados clínicos no QR | `QRAccessToken.token_hash` (SHA-256) | `CT-QR-01` a `CT-QR-05` |
| `RNF-OFF-04` (Cache Clínica) | SW exclui endpoints clínicos + `Cache-Control: no-store` | Limpeza IndexedDB no logout | `CT-SYNC-06`, `CT-SEG-07` |
| `RF-OFF-04` (Deduplicação) | `POST /api/v1/sync/push` idempotente | `UNIQUE(client_operation_id)` | `CT-SYNC-03`, `SIM-NET-05` |

---

## 3. Verificação de Completude da Matriz
* Todos os **6 objectivos específicos** (`OBJ-01` a `OBJ-06`) estão mapeados em requisitos mensuráveis.
* Todos os **4 módulos funcionais** e o **núcleo transversal** têm checkpoints, entidades e casos de teste atribuídos.
* Nenhum requisito crítico de segurança, privacidade ou conectividade limitada ficou sem critério de verificação objectivo.
