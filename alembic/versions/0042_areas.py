"""Áreas del taller: Celulares y Cómputo (ver app/utils/areas.py).

Agrega la columna `area` (celulares | computo) a órdenes, abonos, ventas,
facturas, cajas, movimientos, productos, compras, ajustes, CxC y técnicos,
y `usuarios.area`. Todo lo que ya existe queda en Celulares, menos las
órdenes de Laptop y PC, que pasan a Cómputo junto con lo que les cuelga
(abonos, repuestos y servicios de la orden, su venta, su factura y el
ingreso de esa factura). No se cambia ningún monto.

Revision ID: 0042_areas
Revises: 0041_mascota_ropa
Create Date: 2026-12-10
"""
from alembic import op
import sqlalchemy as sa

revision = "0042_areas"
down_revision = "0041_mascota_ropa"
branch_labels = None
depends_on = None

TABLAS = [
    "ordenes_servicio", "orden_repuestos", "orden_servicios_extra", "pagos", "productos",
    "movimientos_inventario", "ventas", "detalle_ventas", "movimientos_financieros", "facturas",
    "turnos_caja", "cotizaciones", "solicitudes_compra", "recepciones_compra", "ajustes_inventario",
    "cuentas_por_cobrar", "cxc_pagos", "tecnicos",
]


def upgrade() -> None:
    for t in TABLAS:
        with op.batch_alter_table(t) as b:
            b.add_column(sa.Column("area", sa.String(20), nullable=False, server_default="celulares"))
        op.create_index(f"ix_{t}_area", t, ["area"])
    with op.batch_alter_table("usuarios") as b:
        b.add_column(sa.Column("area", sa.String(20), nullable=True))

    # Lo de antes: Laptop y PC pasan a Cómputo con todo lo que les cuelga.
    op.execute("UPDATE ordenes_servicio SET area = 'computo' WHERE tipo_equipo IN ('Laptop', 'PC')")
    sub = "(SELECT id FROM ordenes_servicio WHERE area = 'computo')"
    for t in ("pagos", "orden_repuestos", "orden_servicios_extra", "ventas", "facturas"):
        op.execute(f"UPDATE {t} SET area = 'computo' WHERE orden_id IN {sub}")
    op.execute("UPDATE detalle_ventas SET area = 'computo' WHERE venta_id IN (SELECT id FROM ventas WHERE area = 'computo')")
    op.execute("UPDATE facturas SET area = 'computo' WHERE venta_id IN (SELECT id FROM ventas WHERE area = 'computo')")
    op.execute("UPDATE movimientos_financieros SET area = 'computo' WHERE factura_id IN (SELECT id FROM facturas WHERE area = 'computo')")
    n = op.get_bind().execute(sa.text("SELECT COUNT(*) FROM ordenes_servicio WHERE area = 'computo'")).scalar()
    print(f"[0042_areas] órdenes de Laptop/PC pasadas a Cómputo: {n}")


def downgrade() -> None:
    with op.batch_alter_table("usuarios") as b:
        b.drop_column("area")
    for t in TABLAS:
        op.drop_index(f"ix_{t}_area", t)
        with op.batch_alter_table(t) as b:
            b.drop_column("area")
