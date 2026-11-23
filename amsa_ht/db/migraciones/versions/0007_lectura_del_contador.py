"""Captura por lectura del contador de la DISA (entrega 2f-1).

- registro_turno.modo_moldes: 'contador' o 'moldes'. Los turnos que ya existen
quedan en 'moldes' para que su Hora x hora siga igual.
- registro_turno.contador_inicial: lectura al iniciar el turno.}
- produccion_hora.lectura: lectura al cierre de cada hora.

Revisión: 0007
Anterior: 0006
Creada: 2026-11-18
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

def upgrade() -> None:
    with op.batch_alter_table("registro_turno", schema=None) as batch_op:
        batch_op.add_column(sa.Column("modo_moldes", sa.String(length=10), server_default="moldes", nullable=False))
        batch_op.add_column(sa.Column("contador_inicial", sa.Integer(),nullable=True))
        batch_op.create_check_constraint(op.f("ck_registro_turno_modo_moldes_valido"),
                                         "modo_moldes IN ('contador', 'moldes')")

    with op.batch_alter_table("produccion_hora", schema=None) as batch_op:
        batch_op.add_column(sa.Column("lectura", sa.Integer(),nullable=True))
        batch_op.create_check_constraint(op.f("ck_produccion_hora_lectura_no_negativa"),
                                         "lectura IS NULL OR lectura >=0")

def downgrade() -> None:
    with op.batch_alter_table("produccion_hora", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_produccion_hora_lectura_no_negativa"), type_="check")
        batch_op.drop_column("lectura")

    with op.batch_alter_table("registro_turno", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_registro_turno_modo_moldes_valido"), type_="check")
        batch_op.drop_column("contador_inicial")
        batch_op.drop_column("modo_moldes")
