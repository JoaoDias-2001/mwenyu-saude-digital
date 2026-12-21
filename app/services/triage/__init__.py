"""Pacote de domínio da Triagem de Sintomas (Módulo A — CP04)."""

from app.services.triage.engine import (
    NON_DIAGNOSTIC_DISCLAIMER_PT,
    RuleSnapshot,
    TriageAnswerDTO,
    TriageEngine,
    TriageEvaluationOutput,
)

__all__ = [
    "NON_DIAGNOSTIC_DISCLAIMER_PT",
    "RuleSnapshot",
    "TriageAnswerDTO",
    "TriageEngine",
    "TriageEvaluationOutput",
]
