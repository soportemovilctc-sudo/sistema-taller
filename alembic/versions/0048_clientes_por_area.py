"""Cartera de clientes por área (Celulares / Cómputo).

Cada cliente queda en el área de sus órdenes, ventas, cotizaciones y cuentas
por cobrar: solo Cómputo → «computo»; de las dos → «ambas»; lo demás,
«celulares». No toca órdenes ni montos.

Revision ID: 0048_clientes_por_area
Revises: 0047_servicios_rapidos_completos
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "0048_clientes_por_area"
down_revision = "0047_servicios_rapidos_completos"
branch_labels = None
depends_on = None

TABLAS = ("ordenes_servicio", "ventas", "cotizaciones", "cuentas_por_cobrar")


def _ids(area: str) -> str:
    return " UNION ".join(f"SELECT cliente_id FROM {t} WHERE area = '{area}' AND cliente_id IS NOT NULL" for t in TABLAS)


def upgrade() -> None:
    with op.batch_alter_table("clientes") as b:
        b.add_column(sa.Column("area", sa.String(20), nullable=False, server_default="celulares"))
    op.create_index("ix_clientes_area", "clientes", ["area"])
    op.execute(f"UPDATE clientes SET area = 'computo' WHERE id IN ({_ids('computo')})")
    op.execute(f"UPDATE clientes SET area = 'ambas' WHERE area = 'computo' AND id IN ({_ids('celulares')})")
    con = op.get_bind()
    filas = con.execute(sa.text("SELECT area, COUNT(*) FROM clientes GROUP BY area")).fetchall()
    print(f"[0048_clientes_por_area] clientes por área: {dict(filas)}")


def downgrade() -> None:
    op.drop_index("ix_clientes_area", "clientes")
    with op.batch_alter_table("clientes") as b:
        b.drop_column("area")
