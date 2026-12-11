"""Las marcas de computadoras e impresoras que ya venían en el catálogo
(HP, Dell, Lenovo, Toshiba, Acer, Apple Mac, Canon, Epson...) pasan a
Cómputo con sus modelos, para que salgan en el buscador de Cómputo y no en
el de Celulares. No toca órdenes.

Revision ID: 0046_modelos_computo
Revises: 0045_servicios_rapidos_area
Create Date: 2026-12-11
"""
from alembic import op

revision = "0046_modelos_computo"
down_revision = "0045_servicios_rapidos_area"
branch_labels = None
depends_on = None

MARCAS = ("HP", "DELL", "LENOVO", "TOSHIBA", "ACER", "APPLE MAC", "CANON", "EPSON", "MSI")


def upgrade() -> None:
    lista = ", ".join(f"'{m}'" for m in MARCAS)
    op.execute(f"UPDATE marcas_equipo SET area = 'computo' WHERE UPPER(nombre) IN ({lista})")
    op.execute(f"UPDATE modelos_equipo SET area = 'computo' WHERE marca_id IN "
               f"(SELECT id FROM marcas_equipo WHERE UPPER(nombre) IN ({lista}))")


def downgrade() -> None:
    pass
