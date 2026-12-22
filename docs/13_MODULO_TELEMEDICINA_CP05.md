# Módulo B — Agendamento e Gestão de Teleconsultas (CP05)

**Estado:** Protótipo Académico (`DEMO_ACADEMIC_MODE=true`)  
**Migration Alembic:** `20261222_0004_cp05_telemedicine.py` (revisão `20261222_0004`, anterior `20261221_0003`)

---

## 1. Arquitectura e Modelos de Dados

O módulo segue estritamente a separação em 3 camadas do monólito modular FastAPI:

* **Modelos ORM (`app/models/appointment.py`):**
  * `ProfessionalAvailability` (`professional_availabilities`): períodos de atendimento configurados por profissionais verificados (`starts_at`, `ends_at`, `slot_duration_minutes`, `is_active`, `health_unit_id`, `notes`).
  * `Appointment` (`appointments`): ciclo de vida completo da marcação, incluindo `appointment_code`, `client_operation_id` (idempotência), `patient_id`, `professional_id`, `health_unit_id`, `availability_id`, `triage_session_id` (opcional — integração não intrusiva com o CP04), `rescheduled_from_id` (rastreabilidade de reagendamentos), timestamps UTC, ligação externa de vídeo e metadados de cancelamento.
  * `ConsultationMessage` (`consultation_messages` — **Aditamento Formal ADR-006**): canal assíncrono interno em texto simples (`1–2000` caracteres, append-only, sem anexos) restrito exclusivamente aos participantes autorizados da consulta.
* **Repositório (`app/repositories/appointment_repository.py`):** consultas parametrizadas SQLAlchemy 2 para profissionais elegíveis, janelas de disponibilidade, detecção de sobreposição, marcações e histórico de mensagens.
* **Serviços de Domínio:**
  * `app/services/appointments/service.py` (`AppointmentService`): cálculo de slots livres, prevenção transaccional de dupla marcação, máquina de estados, cancelamento, reagendamento e mensagens assíncronas.
  * `app/services/appointments/timezone_utils.py`: persistência obrigatória em **UTC** e interpretação/apresentação em **`Africa/Luanda` (WAT, UTC+1)**.
  * `app/services/telemedicine/service.py` (`TelemedicineService`): validação estrita de URLs HTTPS sem pedidos de rede externos, lista branca `ALLOWED_VIDEO_DOMAINS` e controlo de exposição do link.
* **Apresentação (`app/routers/appointments.py` e `app/templates/appointments/`):** rotas protegidas por RBAC + CSRF + `Cache-Control: no-store, private`, integradas no Design System WCAG 2.2 AA do CP03.

---

## 2. Parâmetros Provisórios e Lacunas Documentadas

1. **Duração padrão do slot (`appointment_default_duration_minutes = 30`, intervalo `15–120` min):** Valor provisório configurável em `Settings` e por período de disponibilidade, aguardando definição operacional institucional.
2. **Aditamento `ConsultationMessage` (ADR-006):** Formalizado na migração `20261222_0004` para assegurar continuidade da teleconsulta em cenários de indisponibilidade de vídeo ou baixa conectividade, sem constituir chat genérico nem substituir prontuário clínico.

---

## 3. Ciclo de Vida da Consulta e Prevenção de Dupla Marcação

### Transições Permitidas
| Estado Actual | Transições Permitidas |
|---|---|
| `REQUESTED` | `CONFIRMED`, `CANCELLED`, `RESCHEDULED` |
| `CONFIRMED` | `IN_PROGRESS`, `CANCELLED`, `RESCHEDULED`, `NO_SHOW` |
| `IN_PROGRESS` | `COMPLETED`, `CANCELLED` |
| `COMPLETED`, `CANCELLED`, `RESCHEDULED`, `NO_SHOW` | *(Estados terminais — sem regresso)* |

### Prevenção de Dupla Marcação (CT-APT-03)
* **Verificação de domínio:** Validação do slot dentro de uma `ProfessionalAvailability` activa e verificação de conflitos de sobreposição no servidor.
* **Garantia atómica na BD (SQLite 3):** Índice único parcial `uq_appointments_active_prof_slot` sobre `(professional_id, scheduled_start_at) WHERE status IN ('REQUESTED', 'CONFIRMED', 'IN_PROGRESS')`. Cancelar ou reagendar liberta automaticamente o slot.

---

## 4. Política de Videoconferência Externa (PV-05 / ADR-006)

* **Lista branca centralizada:** `Settings.allowed_video_domains` (`meet.jit.si`, `meet.google.com`, `teams.microsoft.com`, `zoom.us`), com `meet.jit.si` como fornecedor predefinido do protótipo e pronto para futura instância institucional auto-alojada.
* **Validação estrita sem SSRF:** Aceita apenas `https://` (porta padrão 443), rejeita `http://`, `javascript:`, `data:`, IPs directos, credenciais embutidas, domínios fora da lista branca e subdomínios falsificados (ex.: `meet.jit.si.evil.example`). Não realiza pedidos HTTP externos.
* **Abertura segura:** Todas as ligações externas abrem em nova aba com `target="_blank" rel="noopener noreferrer"`, sem `iframe`.
* **Controlo de acesso:** Apenas o profissional verificado atribuído pode definir/alterar a ligação; apenas os participantes autorizados visualizam o link, e exclusivamente nos estados `CONFIRMED` e `IN_PROGRESS` (nunca em consultas canceladas, concluídas ou quando `video_unavailable=True`).


### Aditamento Formal ADR-006 — Incorporação Controlada de Videoconferência em `<iframe>`
* **Motivação UX:** Evitar quebra de contexto durante a teleconsulta mantendo paciente e profissional dentro da página da consulta (junto ao resumo operacional e às mensagens assíncronas).
* **Restrição de Segurança (CSP Escopada):** A directiva `frame-src` **não** é relaxada globalmente; é aplicada exclusivamente nas rotas de detalhe de consulta (`/appointments/{id}` e `/professional/appointments/{id}`), limitada à intersecção `EMBEDDABLE_VIDEO_DOMAINS ∩ ALLOWED_VIDEO_DOMAINS` (por omissão `https://meet.jit.si`, preparável para instância institucional Jitsi auto-alojada).
* **Isolamento e Privacidade:** O `<iframe>` é renderizado apenas para participantes autorizados em estado `CONFIRMED` ou `IN_PROGRESS` (com `video_unavailable=False`), usa `referrerpolicy="no-referrer"`, `allow="camera; microphone; fullscreen; display-capture"` e nunca altera `frame-ancestors 'none'`.
* **Fallback Multi-Fornecedor:** Fornecedores que bloqueiam incorporação (`meet.google.com`, `teams.microsoft.com`, `zoom.us`) abrem automaticamente em separador dedicado com `target="_blank" rel="noopener noreferrer"`, que também se mantém disponível como botão alternativo para salas Jitsi.

---

## 5. Matriz de Rastreabilidade e Critérios de Aceitação (CP05)

| Critério | Descrição | Evidência Automatizada |
|---|---|---|
| `CT-APT-01` | Consulta de disponibilidade de profissionais elegíveis em `Africa/Luanda` | `tests/test_services_cp05.py`, `tests/test_appointments_cp05.py` |
| `CT-APT-02` | Criação de marcação pelo paciente com validação no servidor e CSRF | `tests/test_services_cp05.py`, `tests/test_appointments_cp05.py` |
| `CT-APT-03` | Prevenção de dupla marcação (HTTP + concorrência multi-thread SQLite) | `tests/test_models_cp05.py`, `tests/test_services_cp05.py`, `tests/test_appointments_cp05.py` |
| `CT-APT-04` | Gestão de disponibilidade e consultas por profissional verificado | `tests/test_services_cp05.py`, `tests/test_appointments_cp05.py` |
| `CT-APT-05` | Cancelamento válido liberta slot e desactiva link de vídeo | `tests/test_services_cp05.py`, `tests/test_appointments_cp05.py` |
| `CT-APT-06` | Reagendamento preserva `rescheduled_from_id` e histórico | `tests/test_services_cp05.py`, `tests/test_appointments_cp05.py` |
| `CT-TEL-01..03` | Validação estrita HTTPS e rejeição de esquemas/IPs/domínios falsificados | `tests/test_services_cp05.py`, `tests/test_appointments_cp05.py` |
| `CT-TEL-04..05` | Abertura `target="_blank" rel="noopener noreferrer"` e isolamento do link | `tests/test_services_cp05.py`, `tests/test_appointments_cp05.py` |
| `CT-MSG-01..03` | Comunicação assíncrona entre participantes, isolamento e anti-XSS | `tests/test_services_cp05.py`, `tests/test_appointments_cp05.py` |

---

## 6. Limitações e Riscos Conhecidos

* O uso de fornecedores externos de videoconferência (Jitsi Meet, Google Meet, Microsoft Teams, Zoom) não equivale por si só a conformidade legal/clínica para dados reais de saúde (`PV-06` permanece pendente antes de uso em produção).
* Anexos de ficheiros, notificações SMS/push e pagamentos permanecem explicitamente fora do âmbito do CP05.
