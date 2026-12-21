"""Definições sintéticas de demonstração académica para o Módulo A (CP04).

ATENÇÃO (PV-01 — PENDENTE DE VALIDAÇÃO CLÍNICA):
Estes itens são estritamente sintéticos (DEMO_ACADEMICO) para validar e demonstrar
o funcionamento técnico do motor determinístico e do questionário por etapas.
Não representam protocolos clínicos oficiais nem substituem validação por profissionais de saúde.
"""

from __future__ import annotations

import json
from typing import Any

# Grupos de queixa demonstrativos (Etapa 1)
DEMO_CHIEF_COMPLAINTS: tuple[dict[str, str], ...] = (
    {
        "code": "QUEIXA_DEMO_GERAL",
        "label": "Queixa Demonstrativa A — Mal-estar Geral (Académico)",
        "description": "Cenário sintético de demonstração para sintomas gerais sem protocolo clínico real.",
    },
    {
        "code": "QUEIXA_DEMO_RESPIRATORIA",
        "label": "Queixa Demonstrativa B — Vias Respiratórias (Académico)",
        "description": "Cenário sintético de demonstração para queixas respiratórias académicas.",
    },
    {
        "code": "QUEIXA_DEMO_FEBRIL",
        "label": "Queixa Demonstrativa C — Episódio Febril (Académico)",
        "description": "Cenário sintético de demonstração para registo de queixa febril académica.",
    },
    {
        "code": "QUEIXA_DEMO_DIGESTIVA",
        "label": "Queixa Demonstrativa D — Desconforto Digestivo (Académico)",
        "description": "Cenário sintético de demonstração para queixa digestiva académica.",
    },
)

# Perguntas de Sinais de Perigo demonstrativas (Etapa 2 — Sim/Não)
DEMO_RED_FLAG_QUESTIONS: tuple[dict[str, str], ...] = (
    {
        "code": "RED_FLAG_DEMO_01",
        "label": "Sinal de alerta demonstrativo 1 (regra sintética académica — PV-01 pendente)",
        "help": "Seleccione 'Sim' apenas para testar o desvio prioritário URGENTE em demonstração académica.",
    },
    {
        "code": "RED_FLAG_DEMO_02",
        "label": "Sinal de alerta demonstrativo 2 (regra sintética académica — PV-01 pendente)",
        "help": "Segunda condição sintética configurada para demonstrar precedência de sinais de perigo.",
    },
)

# Sintomas complementares demonstrativos (Etapa 3)
DEMO_COMPLEMENTARY_SYMPTOMS: tuple[dict[str, str], ...] = (
    {
        "code": "SINTOMA_DEMO_01",
        "label": "Sintoma complementar demonstrativo 1 (Académico)",
    },
    {
        "code": "SINTOMA_DEMO_02",
        "label": "Sintoma complementar demonstrativo 2 (Académico)",
    },
    {
        "code": "SINTOMA_DEMO_03",
        "label": "Sintoma complementar demonstrativo 3 (Académico)",
    },
)

# Escalas padronizadas documentadas em docs/05 secção 3.7 e docs/06 secção 2.1
DURATION_OPTIONS: tuple[dict[str, str], ...] = (
    {"code": "MENOS_24H", "label": "Menos de 24 horas"},
    {"code": "1_A_3_DIAS", "label": "1 a 3 dias"},
    {"code": "MAIS_3_DIAS", "label": "Mais de 3 dias"},
)

INTENSITY_OPTIONS: tuple[dict[str, str], ...] = (
    {"code": "LIGEIRO", "label": "Ligeiro"},
    {"code": "MODERADO", "label": "Moderado"},
    {"code": "INTENSO", "label": "Intenso"},
)

CHIEF_COMPLAINT_CODES = {item["code"] for item in DEMO_CHIEF_COMPLAINTS}
RED_FLAG_CODES = {item["code"] for item in DEMO_RED_FLAG_QUESTIONS}
SYMPTOM_CODES = {item["code"] for item in DEMO_COMPLEMENTARY_SYMPTOMS}
DURATION_CODES = {item["code"] for item in DURATION_OPTIONS}
INTENSITY_CODES = {item["code"] for item in INTENSITY_OPTIONS}

CHIEF_COMPLAINT_LABELS = {item["code"]: item["label"] for item in DEMO_CHIEF_COMPLAINTS}
RED_FLAG_LABELS = {item["code"]: item["label"] for item in DEMO_RED_FLAG_QUESTIONS}
SYMPTOM_LABELS = {item["code"]: item["label"] for item in DEMO_COMPLEMENTARY_SYMPTOMS}
DURATION_LABELS = {item["code"]: item["label"] for item in DURATION_OPTIONS}
INTENSITY_LABELS = {item["code"]: item["label"] for item in INTENSITY_OPTIONS}

# Conjunto configurável de regras sintéticas DEMO_ACADEMICO gravadas em triage_rules
DEMO_TRIAGE_RULES_SEED: tuple[dict[str, Any], ...] = (
    {
        "code": "DEMO-RF-01",
        "version": 1,
        "name": "[DEMO ACADÉMICA] Sinal de Perigo Demonstrativo",
        "rule_type": "RED_FLAG",
        "condition_json": json.dumps(
            {"any_red_flags": ["RED_FLAG_DEMO_01", "RED_FLAG_DEMO_02"]},
            ensure_ascii=False,
        ),
        "priority_level": "URGENTE",
        "guidance_template_pt": (
            "[DEMONSTRAÇÃO ACADÉMICA] Foi activada uma regra sintética de sinal de perigo. "
            "Num sistema operacional clinicamente validado, esta prioridade orienta para procura "
            "imediata de atendimento presencial na unidade sanitária mais próxima."
        ),
        "validation_status": "DEMO_ACADEMICO",
        "is_active": True,
    },
    {
        "code": "DEMO-MAT-ALTA-01",
        "version": 1,
        "name": "[DEMO ACADÉMICA] Intensidade Elevada e Duração Prolongada",
        "rule_type": "SYMPTOM_MATRIX",
        "condition_json": json.dumps(
            {
                "requires_red_flags": False,
                "intensity_in": ["INTENSO"],
                "duration_in": ["1_A_3_DIAS", "MAIS_3_DIAS"],
                "min_symptoms": 1,
            },
            ensure_ascii=False,
        ),
        "priority_level": "ALTA",
        "guidance_template_pt": (
            "[DEMONSTRAÇÃO ACADÉMICA] Classificação demonstrativa de prioridade ALTA. "
            "Recomenda-se avaliação prioritária por um profissional de saúde na unidade sanitária."
        ),
        "validation_status": "DEMO_ACADEMICO",
        "is_active": True,
    },
    {
        "code": "DEMO-MAT-ALTA-02",
        "version": 1,
        "name": "[DEMO ACADÉMICA] Múltiplos Sintomas Intensos",
        "rule_type": "SYMPTOM_MATRIX",
        "condition_json": json.dumps(
            {
                "requires_red_flags": False,
                "intensity_in": ["INTENSO"],
                "min_symptoms": 2,
            },
            ensure_ascii=False,
        ),
        "priority_level": "ALTA",
        "guidance_template_pt": (
            "[DEMONSTRAÇÃO ACADÉMICA] Classificação demonstrativa de prioridade ALTA por "
            "combinação de múltiplos sintomas intensos sintéticos. Recomenda-se revisão prioritária."
        ),
        "validation_status": "DEMO_ACADEMICO",
        "is_active": True,
    },
    {
        "code": "DEMO-MAT-MEDIA-01",
        "version": 1,
        "name": "[DEMO ACADÉMICA] Intensidade Moderada ou Intensa Curta",
        "rule_type": "SYMPTOM_MATRIX",
        "condition_json": json.dumps(
            {
                "requires_red_flags": False,
                "intensity_in": ["MODERADO", "INTENSO"],
                "min_symptoms": 1,
            },
            ensure_ascii=False,
        ),
        "priority_level": "MEDIA",
        "guidance_template_pt": (
            "[DEMONSTRAÇÃO ACADÉMICA] Classificação demonstrativa de prioridade MÉDIA. "
            "Num ambiente completo (CP05), este resultado encaminha para pedido de teleconsulta "
            "ou avaliação programada numa unidade sanitária."
        ),
        "validation_status": "DEMO_ACADEMICO",
        "is_active": True,
    },
    {
        "code": "DEMO-MAT-MEDIA-02",
        "version": 1,
        "name": "[DEMO ACADÉMICA] Sintoma Ligeiro Persistente",
        "rule_type": "SYMPTOM_MATRIX",
        "condition_json": json.dumps(
            {
                "requires_red_flags": False,
                "intensity_in": ["LIGEIRO"],
                "duration_in": ["MAIS_3_DIAS"],
                "min_symptoms": 1,
            },
            ensure_ascii=False,
        ),
        "priority_level": "MEDIA",
        "guidance_template_pt": (
            "[DEMONSTRAÇÃO ACADÉMICA] Classificação demonstrativa de prioridade MÉDIA devido "
            "à duração prolongada do cenário sintético. Recomenda-se acompanhamento por profissional."
        ),
        "validation_status": "DEMO_ACADEMICO",
        "is_active": True,
    },
    {
        "code": "DEMO-SCORE-BAIXA-01",
        "version": 1,
        "name": "[DEMO ACADÉMICA] Pontuação Baixa em Sintoma Ligeiro Recente",
        "rule_type": "SCORE_THRESHOLD",
        "condition_json": json.dumps(
            {
                "requires_red_flags": False,
                "intensity_in": ["LIGEIRO"],
                "duration_in": ["MENOS_24H", "1_A_3_DIAS"],
                "min_score": 1,
                "max_score": 6,
            },
            ensure_ascii=False,
        ),
        "priority_level": "BAIXA",
        "guidance_template_pt": (
            "[DEMONSTRAÇÃO ACADÉMICA] Classificação demonstrativa de prioridade BAIXA. "
            "Mantenha atenção a eventuais alterações e procure um profissional de saúde caso necessário."
        ),
        "validation_status": "DEMO_ACADEMICO",
        "is_active": True,
    },
)
