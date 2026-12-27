# Módulo D — Vigilância Epidemiológica e Inteligência de Saúde Pública (CP07)

**Estado:** Protótipo Académico (`DEMO_ACADEMIC_MODE=true`)  
**Migration Alembic:** `20261227_0006_cp07_epidemiology.py` (revisão `20261227_0006`, anterior `20261222_0005`)  
**Pendência Externa Preservada:** `PV-03` (taxonomia oficial, critérios de classificação, faixas etárias, granularidade geográfica e limiar definitivo de supressão).

---

## 1. Arquitectura do Módulo

* **Modelos (`app/models/epidemiology.py`):**
  * `EpidemiologyCondition` (`epidemiology_conditions`): taxonomia configurável e versionada (`UNIQUE(code, version)`, `DEMO_ACADEMICO`).
  * `EpidemiologyOccurrence` (`epidemiology_occurrences`): registos estritamente desidentificados (`SUSPECT` ou `CONFIRMED`, exigindo `confirmation_basis` para `CONFIRMED`), sem nome, telefone ou endereço de paciente.
  * `EpidemiologyAccessGrant` (`epidemiology_access_grants`): autorização granular explícita (`can_view_dashboard`, `can_export_reports`, `can_manage_taxonomy`) — nenhum administrador ou profissional adquire acesso automático.
* **Repositório (`app/repositories/epidemiology/repository.py`):** consultas SQL agregadas (`GROUP BY`) directamente sobre SQLite.
* **Serviços (`app/services/epidemiology/`):**
  * `privacy_service.py`: supressão primária (`0 < n < k`), **supressão complementar** (impede reconstrução por subtracção a partir do total) e neutralização anti-CSV Formula Injection.
  * `aggregation_service.py`: agregação com separação rigorosa `TRIAGE` vs. `SUSPECT` vs. `CONFIRMED`, separação de doses vacinais confirmadas vs. declarações sem cálculo artificial de cobertura, recuo automático de granularidade geográfica e comparação descritiva entre períodos.
  * `export_service.py`: exportação CSV exclusivamente agregada, auditada em `AuditLog`.
  * `access_service.py` e `taxonomy_service.py`: RBAC granular e versionamento imutável.
* **Apresentação e API:** `/api/v1/epidemiology/dashboard`, `/api/v1/epidemiology/export.csv`, `/epidemiology`, `/epidemiology/export`, `/epidemiology/taxonomy`, `/professional/epidemiology/occurrences/new` e `/admin/epidemiology/grants`, com **Chart.js 4.4.7 servido localmente** (`app/static/vendor/chartjs/chart.umd.min.js`, zero CDNs) e tabelas HTML acessíveis (WCAG 2.2 AA).

---

## 2. Definição de Indicadores, Fontes e Restrições

| Código | Fonte | Inclusão / Exclusão | Restrição |
|---|---|---|---|
| `EPI-TRIAGE-COUNT` | CP04 (`triage_sessions`) | `COMPLETED`/`REVIEWED`; exclui `UNCLASSIFIED` | Nunca contabilizado como doença confirmada |
| `EPI-SUSPECT-COUNT` | CP07 (`epidemiology_occurrences`) | `classification_origin = 'SUSPECT'` | Separado de `TRIAGE` e `CONFIRMED` |
| `EPI-CONFIRMED-COUNT` | CP07 (`epidemiology_occurrences`) | `classification_origin = 'CONFIRMED'` com base | Exige registo por profissional verificado |
| `EPI-VAC-CONFIRMED-DOSES` | CP06 (`vaccination_records`) | `PROFESSIONAL_CONFIRMED` (`CONFIRMED`/`CORRECTED`) | Conta doses (não pessoas nem cobertura vacinal) |

---

## 3. Política de Privacidade Estatística (`EPIDEMIO_SUPPRESSION_THRESHOLD`)

* Valor provisório: `k = 5` (sujeito a validação `PV-03`).
* Supressão aplicada no servidor **antes** da serialização HTML, API JSON, tooltips do Chart.js e exportação CSV (`count: null` em todas as células suprimidas).
* Supressão complementar assegura que nenhuma célula omitida pode ser recuperada por subtracção a partir do total.
* Recuo geográfico automático para nível superior (`comuna` → `município` → `província`) quando todas as subcélulas ficam abaixo de `k`, e rejeição no servidor de combinações excessivamente granulares envolvendo comuna.

---

## 4. Critérios de Aceitação (`CT-EPI-01` a `CT-EPI-11`)

Todos validados em `tests/test_epidemiology_core_cp07.py` e `tests/test_epidemiology_http_cp07.py`, preservando a regressão integral dos CP01–CP06.
