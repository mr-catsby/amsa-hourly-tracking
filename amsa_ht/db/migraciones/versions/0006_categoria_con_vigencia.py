"""Categoría del área con fecha de vigencia: tabla categoria_area.

Revisión: 0006
Anterior: 0005
Creada: 2026-11-05
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "categoria_area",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("area_id", sa.Integer(), nullable=False),
        sa.Column("categoria", sa.String(length=20), nullable=False),
        sa.Column("vigente_desde", sa.Date(), nullable=False),
        sa.Column("motivo", sa.String(length=300), nullable=False),
        sa.Column("creado_por_id", sa.Integer(), nullable=True),
        sa.Column("creado_en", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.CheckConstraint("categoria IN ('no_planificado', 'planificado')", name=op.f("ck_categoria_area_categoria_valida")),
        sa.ForeignKeyConstraint(["area_id"], ["area_paro.id"], name=op.f("fk_categoria_area_area_id_area_paro")),
        sa.ForeignKeyConstraint(["creado_por_id"], ["usuario.id"], name=op.f("fk_categoria_area_creado_por_id_usuario")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_categoria_area")),
        sa.UniqueConstraint("area_id", "vigente_desde", name=op.f("uq_categoria_area_area_id_vigente_desde")),
    )


def downgrade() -> None:
    op.drop_table("categoria_area")
