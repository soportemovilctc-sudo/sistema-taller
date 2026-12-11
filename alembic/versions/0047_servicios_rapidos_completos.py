"""Servicios rápidos que llenan casi toda la orden: tipo de equipo,
condición al recibir, diagnóstico, el cobro como servicio y si lleva
repuesto. A los 19 servicios rápidos que ya existen en CTC se les ponen
esos datos (solo si los encuentra por nombre). No toca órdenes.

Revision ID: 0047_servicios_rapidos_completos
Revises: 0046_modelos_computo
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "0047_servicios_rapidos_completos"
down_revision = "0046_modelos_computo"
branch_labels = None
depends_on = None

S = "Sin daños visibles"
# nombre: (tipo, condiciones, diagnóstico, cobro_nombre, lleva_repuesto, repuesto_buscar)
DATOS = {
    "Cambio de pantalla": ("Celular", "Pantalla dañada", "Pantalla dañada, requiere cambio", None, True, "pantal"),
    "Puerto de carga": ("Celular", S, "Puerto de carga dañado", "PUERTO", False, None),
    "Quitar cuenta": ("Celular", S, "Equipo con cuenta Google bloqueada", "CUENTA", False, None),
    "Revisión": ("Celular", None, None, None, False, None),
    "No enciende": ("Celular", "Apagado", "Equipo no enciende: revisar batería y placa", None, False, None),
    "Liberación": ("Celular", S, "Equipo bloqueado por operador", "LIBERACION", False, None),
    "Cambio de batería": ("Celular", "Batería dañada", "Batería en mal estado, requiere cambio", None, True, "bater"),
    "Cambio de tapadera": ("Celular", "Housing dañado", "Tapadera dañada, requiere cambio", None, True, None),
    "Equipo mojado": ("Celular", "Mojado", "Equipo mojado: limpieza y revisión de placa", None, False, None),
    "Cuenta ISP": ("Celular", S, "Equipo con cuenta bloqueada, se quita por ISP", "CUENTA ISP", False, None),
    "Bypass": ("Celular", S, "Equipo bloqueado, se hace bypass", "BYPASS", False, None),
    "Botón": ("Celular", S, "Botón dañado", "BOTON", False, None),
    "Mantenimiento / formateo": ("Celular", S, "Mantenimiento y formateo", "MANTENIMIENTO", False, None),
    "Activación de Office": ("Laptop", S, "Office sin activar", "ACTIVACION DE OFFICE", False, None),
    "Actualización de Office": ("Laptop", S, "Office desactualizado", "ACTUALIZACION DE OFFICE", False, None),
    "Activación de Windows": ("Laptop", S, "Windows sin activar", "ACTIVACION DE WINDOWS", False, None),
    "Actualización de sistema": ("Laptop", S, "Sistema desactualizado", "ACTUALIZACION DE SISTEMA", False, None),
    "Diagnóstico de computadora": ("Laptop", None, None, "DIAGNOSTICO", False, None),
    "Computadora no enciende": ("Laptop", "No enciende", "Equipo no enciende: revisar fuente, batería y placa", "DIAGNOSTICO", False, None),
}


def upgrade() -> None:
    with op.batch_alter_table("servicios_rapidos") as b:
        b.add_column(sa.Column("tipo_equipo", sa.String(30), nullable=True))
        b.add_column(sa.Column("condiciones", sa.Text(), nullable=True))
        b.add_column(sa.Column("diagnostico", sa.Text(), nullable=True))
        b.add_column(sa.Column("cobro_nombre", sa.String(120), nullable=True))
        b.add_column(sa.Column("lleva_repuesto", sa.Boolean(), nullable=False, server_default=sa.false()))
        b.add_column(sa.Column("repuesto_buscar", sa.String(60), nullable=True))
    con = op.get_bind()
    for nombre, (tipo, conds, diag, cobro, rep, buscar) in DATOS.items():
        con.execute(sa.text(
            "UPDATE servicios_rapidos SET tipo_equipo = :t, condiciones = :c, diagnostico = :d, cobro_nombre = :n, "
            "lleva_repuesto = :r, repuesto_buscar = :b WHERE nombre = :nombre"),
            {"t": tipo, "c": conds, "d": diag, "n": cobro, "r": rep, "b": buscar, "nombre": nombre})


def downgrade() -> None:
    with op.batch_alter_table("servicios_rapidos") as b:
        for c in ("repuesto_buscar", "lleva_repuesto", "cobro_nombre", "diagnostico", "condiciones", "tipo_equipo"):
            b.drop_column(c)
