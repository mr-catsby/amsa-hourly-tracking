"""Cuentas locales: contraseña temporal y último acceso.

Revisión: 0004
Anterior: 0003
Creada: 2026-10-29
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("usuario", schema=None) as batch_op:
        batch_op.add_column(sa.Column("debe_cambiar_contrasena", sa.Boolean(), server_default="0", nullable=False))
        batch_op.add_column(sa.Column("ultimo_acceso", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("usuario", schema=None) as batch_op:
        batch_op.drop_column("ultimo_acceso")
        batch_op.drop_column("debe_cambiar_contrasena")
