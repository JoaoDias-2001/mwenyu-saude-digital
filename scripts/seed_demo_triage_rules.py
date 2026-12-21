"""Semeia regras sintéticas DEMO_ACADEMICO para o Módulo A (CP04).

Não cria protocolos clínicos reais e só actua quando DEMO_ACADEMIC_MODE=true.
"""

from __future__ import annotations

import sys
from app.core.config import settings
from app.core.database import SessionLocal
from app.services.triage.service import TriageService


def main() -> int:
    if not settings.demo_academic_mode:
        print(
            "Aviso: DEMO_ACADEMIC_MODE está desactivado. Nenhuma regra de demonstração foi criada.",
            file=sys.stderr,
        )
        return 1

    db = SessionLocal()
    try:
        created = TriageService.ensure_demo_rules(db, demo_academic_mode=True)
        if created:
            print(f"[OK] {created} regras sintéticas DEMO_ACADEMICO criadas em triage_rules.")
        else:
            print("[OK] Já existem regras configuradas em triage_rules (nenhuma duplicação criada).")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
