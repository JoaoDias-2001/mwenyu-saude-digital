"""Modelos ORM SQLAlchemy 2 (entidades de domínio serão adicionadas nos CP02–CP07)."""

from app.models.base import Base, TimestampMixin

__all__ = ["Base", "TimestampMixin"]