"""Clave del Excel en las causas de paro, para que el importador las encuentre.

Revisión: 0002
Anterior: 0001
Creada: 2026-10-28
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("causa_paro", schema=None) as batch_op:
        batch_op.add_column(sa.Column("clave_excel", sa.String(length=200), nullable=True))
        batch_op.create_unique_constraint(batch_op.f("uq_causa_paro_clave_excel"), ["clave_excel"])


def downgrade() -> None:
    with op.batch_alter_table("causa_paro", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("uq_causa_paro_clave_excel"), type_="unique")
        batch_op.drop_column("clave_excel")
