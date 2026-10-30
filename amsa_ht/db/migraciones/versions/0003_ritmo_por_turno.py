"""Ritmo de la DISA por turno, para el Hora × hora.

Revisión: 0003
Anterior: 0002
Creada: 2026-10-29
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("registro_turno", schema=None) as batch_op:
        batch_op.add_column(sa.Column("ritmo_moldes_h", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("registro_turno", schema=None) as batch_op:
        batch_op.drop_column("ritmo_moldes_h")
