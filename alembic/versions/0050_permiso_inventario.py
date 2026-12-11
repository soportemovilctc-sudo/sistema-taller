"""Permiso «Inventario completo» por usuario: compras, ajustes, reorden,
proveedores, salidas y borrar productos sin ser administrador. Se le da a
ctc_computo (la caja/técnicos de Cómputo), si existe.

Revision ID: 0050_permiso_inventario
Revises: 0049_servicios_por_area
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "0050_permiso_inventario"
down_revision = "0049_servicios_por_area"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("usuarios") as b:
        b.add_column(sa.Column("inventario_completo", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute(sa.text("UPDATE usuarios SET inventario_completo = :v WHERE username = 'ctc_computo'").bindparams(v=True))


def downgrade() -> None:
    with op.batch_alter_table("usuarios") as b:
        b.drop_column("inventario_completo")
