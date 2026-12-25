"""Sementeira controlada de entradas sintéticas DEMO_ACADEMICO para o catálogo vacinal (CP06).

PV-02 permanece PENDENTE DE VALIDAÇÃO: nenhuma vacina real do PAV angolano nem doença-alvo
clínica é inventada neste script.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.vaccination import VaccineCatalog
from app.repositories.vaccination_repository import VaccinationRepository

DEMO_VACCINES: list[dict] = [
    {
        "code": "VAC-DEMO-A",
        "name": "Vacina Demonstrativa Alfa (Simulação Académica)",
        "short_description": (
            "Entrada sintética de 2 doses com intervalo demonstrativo de 28 dias. "
            "Não representa protocolo oficial do PAV/MINSA (PV-02 pendente)."
        ),
        "expected_doses_count": 2,
        "interval_days_between_doses": 28,
    },
    {
        "code": "VAC-DEMO-B",
        "name": "Vacina Demonstrativa Beta (Dose Única Simulada)",
        "short_description": (
            "Entrada sintética de dose única para testes da carteira vacinal digital. "
            "Uso estritamente académico."
        ),
        "expected_doses_count": 1,
        "interval_days_between_doses": None,
    },
    {
        "code": "VAC-DEMO-C",
        "name": "Vacina Demonstrativa Gama (Sem Regra de Intervalo)",
        "short_description": (
            "Entrada sintética sem regra de intervalo configurada para validar a ausência "
            "de cálculo artificial de próxima dose (CT-VAC-06)."
        ),
        "expected_doses_count": None,
        "interval_days_between_doses": None,
    },
    {
        "code": "VAC-DEMO-D",
        "name": "Vacina Demonstrativa Delta (Esquema 3 Doses Simulado)",
        "short_description": (
            "Entrada sintética de 3 doses com intervalo demonstrativo de 30 dias. "
            "Aguarda validação clínica externa (PV-02)."
        ),
        "expected_doses_count": 3,
        "interval_days_between_doses": 30,
    },
]


def seed_demo_vaccines(db: Session) -> int:
    """Insere entradas sintéticas DEMO_ACADEMICO ausentes sem duplicar códigos existentes."""
    created = 0
    for item in DEMO_VACCINES:
        if VaccinationRepository.get_latest_vaccine_by_code(db, item["code"]) is not None:
            continue
        db.add(
            VaccineCatalog(
                code=item["code"],
                version=1,
                name=item["name"],
                short_description=item["short_description"],
                expected_doses_count=item["expected_doses_count"],
                interval_days_between_doses=item["interval_days_between_doses"],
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
        created = seed_demo_vaccines(db)
        print(f"[OK] {created} entradas sintéticas DEMO_ACADEMICO criadas em vaccine_catalog.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
