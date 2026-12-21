from sqlalchemy import asc, select
from sqlalchemy.orm import Session

from app.models.health_unit import HealthUnit


class HealthUnitRepository:
    """Acesso a dados parametrizado para unidades sanitárias."""

    @staticmethod
    def create(db: Session, unit: HealthUnit) -> HealthUnit:
        db.add(unit)
        db.flush()
        return unit

    @staticmethod
    def get_by_id(db: Session, unit_id: int) -> HealthUnit | None:
        return db.get(HealthUnit, unit_id)

    @staticmethod
    def get_by_code(db: Session, code: str) -> HealthUnit | None:
        stmt = select(HealthUnit).where(HealthUnit.code == code.strip().upper())
        return db.scalar(stmt)

    @staticmethod
    def list_units(
        db: Session,
        *,
        province: str | None = None,
        municipality: str | None = None,
        only_active: bool = False,
    ) -> list[HealthUnit]:
        stmt = select(HealthUnit)
        if province:
            stmt = stmt.where(HealthUnit.province == province.strip())
        if municipality:
            stmt = stmt.where(HealthUnit.municipality == municipality.strip())
        if only_active:
            stmt = stmt.where(HealthUnit.is_active.is_(True))
        stmt = stmt.order_by(asc(HealthUnit.province), asc(HealthUnit.name))
        return list(db.scalars(stmt).all())