"""cp01_base_inicial

Revision ID: 20261218_0001
Revises:
Create Date: 2026-12-18 16:00:00
"""
from typing import Sequence, Union

revision: str = "20261218_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Revisão âncora da fundação técnica (CP01); tabelas de domínio entram a partir do CP02."""
    pass


def downgrade() -> None:
    pass