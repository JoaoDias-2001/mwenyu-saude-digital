# MWENYU Saúde Digital — Especificação Implementada do CP04 (Triagem de Sintomas)

**Documento:** `docs/12_MODULO_TRIAGEM_CP04.md`  
**Checkpoint:** `CP04 — Triagem de Sintomas`  
**Referências Cruzadas:** `docs/02_REQUISITOS_FUNCIONAIS.md`, `docs/05_MODELO_DE_DADOS.md`, `docs/06_FLUXOS_DE_UTILIZADORES.md`, `docs/09_CRITERIOS_DE_ACEITACAO.md`, `docs/10_DECISOES_TECNICAS.md`, `docs/11_FICHA_VALIDACAO_CLINICA.md`

---

## 1. Modelo de Dados e Aditamento Documentado (`UNCLASSIFIED`)

Foram implementadas as 4 entidades especificadas em `docs/05_MODELO_DE_DADOS.md` (secções `3.5` a `3.8`) através da migração incremental e reversível **`20261221_0003_cp04_triage.py`** (`down_revision = 20261221_0002`):
* `triage_rules` (`TriageRule`)
* `triage_sessions` (`TriageSession`)
* `triage_answers` (`TriageAnswer`)
* `triage_results` (`TriageResult`)

### Lacuna Documental Identificada e Aditamento Seguro
Em `docs/05` secção `3.6`, `TriageSession.status` previa originalmente `('IN_PROGRESS', 'COMPLETED', 'REVIEWED')`, sem explicitar o estado a gravar quando nenhuma regra elegível corresponde às respostas (ou quando `DEMO_ACADEMIC_MODE=false` sem regras clinicamente validadas).  
Para cumprir a protecção contra classificação indevida (proibição absoluta de atribuir `BAIXA` arbitrariamente), foi adicionado o estado seguro **`UNCLASSIFIED`** a `TriageSession.status`, mantendo a cardinalidade documentada `1 : 0..1` com `TriageResult` (nenhum registo `TriageResult` com prioridade inventada é criado neste estado).

---

## 2. Política `DEMO_ACADEMICO` e Pendência Clínica `PV-01`

* Os itens `PV-01`, `PV-02` e `PV-03` permanecem **`PENDENTE DE VALIDAÇÃO`**.
* O módulo utiliza exclusivamente regras sintéticas (`DEMO-RF-01`, `DEMO-MAT-ALTA-01`, `DEMO-MAT-ALTA-02`, `DEMO-MAT-MEDIA-01`, `DEMO-MAT-MEDIA-02`, `DEMO-SCORE-BAIXA-01`), armazenadas na tabela `triage_rules` com `validation_status = 'DEMO_ACADEMICO'`.
* Se `DEMO_ACADEMIC_MODE=false` e não existirem regras com `validation_status = 'VALIDADO_CLINICAMENTE'`, o `TriageEngine` recusa efectuar classificação clínica operacional e coloca a sessão em estado seguro `UNCLASSIFIED`.
* Todos os ecrãs de triagem e resultado identificam visualmente o modo académico e exibem o aviso obrigatório não-diagnóstico.

---

## 3. Pontos de Integração Reservados (Sem Antecipação de CP05–CP08)

* **CP05 (Telemedicina):** O botão *"Pedir teleconsulta com esta triagem"* no resultado aparece preparado em estado desactivado (`Disponível no CP05`). Em `TriageService.is_professional_authorized_for_session()`, a autorização actual baseia-se na mesma `health_unit_id` (docs/06 secção 2.2) e será expandida no CP05 para incluir pacientes com `Appointment` associado.
* **CP07 (Monitoramento Epidemiológico):** Nenhuma tabela nem serviço epidemiológico foi criado no CP04; a publicação de eventos `TRIAGEM` desidentificados será ligada no CP07 a partir do ponto de fecho de `TriageService.submit_triage()`.
* **CP08 (Conectividade Limitada):** `TriageSession.client_operation_id` (UUIDv4 `UNIQUE`) e `sync_origin` já estão presentes e validados para idempotência, prontos para integração com IndexedDB e `POST /api/v1/sync/push` no CP08.

---

## 4. Rastreabilidade `RF-TRI-*` → Implementação → Testes `CT-TRI-*`

| Requisito | Implementação CP04 | Casos de Teste (`tests/test_triage_cp04.py`) |
|---|---|---|
| `RF-TRI-01`, `RF-TRI-02`, `RF-TRI-03`, `RF-TRI-04` | Wizard 4 etapas em `app/routers/triage.py` + `app/templates/triage/wizard.html` + `app/schemas/triage.py` | `CT-TRI-01`, `CT-TRI-06`, preservação de estado ao recuar |
| `RF-TRI-05` | Precedência `RED_FLAG` no `TriageEngine` + interrupção imediata na Etapa 2 | `CT-TRI-02` |
| `RF-TRI-06`, `RF-TRI-07` | `app/services/triage/engine.py` + versionamento em `TriageService.create_rule_version()` | `CT-TRI-01`, `CT-TRI-04`, guarda `UNCLASSIFIED` |
| `RF-TRI-08` | `app/templates/triage/result.html` + `NON_DIAGNOSTIC_DISCLAIMER_PT` + `rule_snapshot_version` | `CT-TRI-03` |
| `RF-TRI-09` | `GET /triage/history` + anti-IDOR em `TriageService.get_session_for_patient()` | Histórico próprio + bloqueio Paciente A -> B |
| `RF-TRI-10` | `GET /professional/triages`, `GET/POST /professional/triages/{id}` + `TriageService.review_session_by_professional()` | `CT-TRI-05`, bloqueio de não verificados e de outra unidade |
