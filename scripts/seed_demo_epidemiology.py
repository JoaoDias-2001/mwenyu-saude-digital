"""Sementeira controlada de taxonomia sintética DEMO_ACADEMICO para vigilância epidemiológica (CP07).

PV-03 permanece PENDENTE DE VALIDAÇÃO: nenhuma doença oficial monitorizada pelo MINSA
nem critério diagnóstico clínico é inventado neste script.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.epidemiology import EpidemiologyCondition
from app.repositories.epidemiology.repository import EpidemiologyRepository

DEMO_CONDITIONS: list[dict] = [
    {
        "code": "EPI-DEMO-FEBRIL",
        "name": "Síndrome Febril Demonstrativa (Simulação Académica)",
        "category": "SINDROME_FEBRIL_DEMO",
        "description": "Categoria sintética para testes de agregação temporal e geográfica (PV-03 pendente).",
        "triage_complaint_code": "FEBRE_DEMO",
    },
    {
        "code": "EPI-DEMO-RESP",
        "name": "Síndrome Respiratória Demonstrativa (Simulação Académica)",
        "category": "SINDROME_RESPIRATORIA_DEMO",
        "description": "Categoria sintética associável a triagens respiratórias demonstrativas (PV-03 pendente).",
        "triage_complaint_code": "RESPIRATORIA_DEMO",
    },
    {
        "code": "EPI-DEMO-GASTRO",
        "name": "Síndrome Gastrointestinal Demonstrativa (Simulação Académica)",
        "category": "SINDROME_GASTRO_DEMO",
        "description": "Categoria sintética para validação de privacidade e supressão estatística (PV-03 pendente).",
        "triage_complaint_code": "GASTRO_DEMO",
    },
    {
        "code": "EPI-DEMO-GERAL",
        "name": "Ocorrência Demonstrativa Geral (Simulação Académica)",
        "category": "OUTRO_DEMO",
        "description": "Categoria sintética genérica para testes de ocorrências suspeitas e confirmadas.",
        "triage_complaint_code": None,
    },
]


def seed_demo_epidemiology_conditions(db: Session) -> int:
    created = 0
    for item in DEMO_CONDITIONS:
        if EpidemiologyRepository.get_latest_condition_by_code(db, item["code"]) is not None:
            continue
        db.add(
            EpidemiologyCondition(
                code=item["code"],
                version=1,
                name=item["name"],
                category=item["category"],
                description=item["description"],
                triage_complaint_code=item["triage_complaint_code"],
                validation_status="DEMO_ACADEMICO",
                is_active=True,
            )
        )
        created += 1
    if created:
        db.commit()
    return created


def main() -> int:
    db = SessionLocal()
    try:
        created = seed_demo_epidemiology_conditions(db)
        print(f"[OK] {created} condições sintéticas DEMO_ACADEMICO criadas em epidemiology_conditions.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
