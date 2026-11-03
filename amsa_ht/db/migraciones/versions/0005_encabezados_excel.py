"""Varios encabezados de Excel por causa: tabla encabezado_excel.

La columna causa_paro.clave_excel (una por causa) pasa a la tabla nueva, que
admite varios por causa (fusiones y encabezados vinculados al cargar reportes).

Revisión: 0005
Anterior: 0004
Creada: 2026-11-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "encabezado_excel",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("clave", sa.String(length=200), nullable=False),
        sa.Column("causa_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["causa_id"], ["causa_paro.id"], name=op.f("fk_encabezado_excel_causa_id_causa_paro")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_encabezado_excel")),
        sa.UniqueConstraint("clave", name=op.f("uq_encabezado_excel_clave")),
    )
    op.execute("INSERT INTO encabezado_excel (clave, causa_id) "
               "SELECT clave_excel, id FROM causa_paro WHERE clave_excel IS NOT NULL ORDER BY id")
    with op.batch_alter_table("causa_paro", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("uq_causa_paro_clave_excel"), type_="unique")
        batch_op.drop_column("clave_excel")


def downgrade() -> None:
    with op.batch_alter_table("causa_paro", schema=None) as batch_op:
        batch_op.add_column(sa.Column("clave_excel", sa.String(length=200), nullable=True))
        batch_op.create_unique_constraint(batch_op.f("uq_causa_paro_clave_excel"), ["clave_excel"])
    op.execute("UPDATE causa_paro SET clave_excel = (SELECT MIN(e.clave) FROM encabezado_excel e "
               "WHERE e.causa_id = causa_paro.id)")
    op.drop_table("encabezado_excel")
