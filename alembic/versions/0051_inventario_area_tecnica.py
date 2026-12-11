"""El permiso «Inventario completo» es para area_tecnica (Celulares), no
para ctc_computo. Solo cambia esa casilla en esos dos usuarios.

Revision ID: 0051_inventario_area_tecnica
Revises: 0050_permiso_inventario
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "0051_inventario_area_tecnica"
down_revision = "0050_permiso_inventario"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("UPDATE usuarios SET inventario_completo = :v WHERE username = 'ctc_computo'").bindparams(v=False))
    op.execute(sa.text("UPDATE usuarios SET inventario_completo = :v WHERE username = 'area_tecnica'").bindparams(v=True))


def downgrade() -> None:
    pass
