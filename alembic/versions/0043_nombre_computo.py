"""Nombre propio del área de Cómputo: «Centro Técnico en Computación».

Revision ID: 0043_nombre_computo
Revises: 0042_areas
Create Date: 2026-12-10
"""
from alembic import op
import sqlalchemy as sa

revision = "0043_nombre_computo"
down_revision = "0042_areas"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("configuracion") as b:
        b.add_column(sa.Column("nombre_computo", sa.String(150), nullable=True))
    # Solo en CTC (el área de cómputo es suya); en los otros talleres queda
    # vacío y Cómputo usa el mismo nombre del taller.
    op.execute("UPDATE configuracion SET nombre_computo = 'CENTRO TÉCNICO EN COMPUTACIÓN' "
               "WHERE nombre_computo IS NULL AND UPPER(nombre_taller) LIKE '%CTC%'")


def downgrade() -> None:
    with op.batch_alter_table("configuracion") as b:
        b.drop_column("nombre_computo")
