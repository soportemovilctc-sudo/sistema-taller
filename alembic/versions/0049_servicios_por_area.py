"""Catálogo de servicios por área: cada servicio sale en las listas del
área donde se usa (solo Cómputo → «computo»; las dos → «ambas»; lo demás,
«celulares»). El nombre sigue siendo único. No toca órdenes.

Revision ID: 0049_servicios_por_area
Revises: 0048_clientes_por_area
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "0049_servicios_por_area"
down_revision = "0048_clientes_por_area"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("servicios") as b:
        b.add_column(sa.Column("area", sa.String(20), nullable=False, server_default="celulares"))
    op.execute("UPDATE servicios SET area = 'computo' WHERE id IN "
               "(SELECT servicio_id FROM orden_servicios_extra WHERE area = 'computo' AND servicio_id IS NOT NULL)")
    op.execute("UPDATE servicios SET area = 'ambas' WHERE area = 'computo' AND id IN "
               "(SELECT servicio_id FROM orden_servicios_extra WHERE area = 'celulares' AND servicio_id IS NOT NULL)")


def downgrade() -> None:
    with op.batch_alter_table("servicios") as b:
        b.drop_column("area")
