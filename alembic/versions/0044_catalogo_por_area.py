"""Marcas, modelos y listas del formulario de órdenes por área.

Las marcas y modelos que ya existen quedan en Celulares. Se agregan las
marcas de computadoras para Cómputo; si una ya existía (p. ej. Apple o
Samsung), queda en «ambas» y sus modelos de celular siguen solo en Celulares.

Revision ID: 0044_catalogo_por_area
Revises: 0043_nombre_computo
Create Date: 2026-12-10
"""
from alembic import op
import sqlalchemy as sa

revision = "0044_catalogo_por_area"
down_revision = "0043_nombre_computo"
branch_labels = None
depends_on = None

MARCAS_COMPUTO = ["HP", "DELL", "LENOVO", "ASUS", "ACER", "APPLE", "SAMSUNG", "TOSHIBA", "MSI", "HUAWEI", "MICROSOFT", "EPSON", "CANON", "GENÉRICA"]


def upgrade() -> None:
    with op.batch_alter_table("marcas_equipo") as b:
        b.add_column(sa.Column("area", sa.String(20), nullable=False, server_default="celulares"))
    with op.batch_alter_table("modelos_equipo") as b:
        b.add_column(sa.Column("area", sa.String(20), nullable=False, server_default="celulares"))
    con = op.get_bind()
    orden = con.execute(sa.text("SELECT COALESCE(MAX(orden), 0) FROM marcas_equipo")).scalar() or 0
    for nombre in MARCAS_COMPUTO:
        fila = con.execute(sa.text("SELECT id FROM marcas_equipo WHERE UPPER(nombre) = :n"), {"n": nombre}).first()
        if fila:
            con.execute(sa.text("UPDATE marcas_equipo SET area = 'ambas' WHERE id = :i"), {"i": fila[0]})
        else:
            orden += 1
            con.execute(sa.text("INSERT INTO marcas_equipo (nombre, orden, activo, area, creado_en) "
                                "VALUES (:n, :o, :a, 'computo', CURRENT_TIMESTAMP)"), {"n": nombre, "o": orden, "a": True})


def downgrade() -> None:
    with op.batch_alter_table("modelos_equipo") as b:
        b.drop_column("area")
    with op.batch_alter_table("marcas_equipo") as b:
        b.drop_column("area")
