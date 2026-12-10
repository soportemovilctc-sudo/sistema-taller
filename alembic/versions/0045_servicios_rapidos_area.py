"""Servicios rápidos por área (Celulares / Cómputo). Los que ya existen
quedan en Celulares.

Revision ID: 0045_servicios_rapidos_area
Revises: 0044_catalogo_por_area
Create Date: 2026-12-10
"""
from alembic import op
import sqlalchemy as sa

revision = "0045_servicios_rapidos_area"
down_revision = "0044_catalogo_por_area"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("servicios_rapidos") as b:
        b.add_column(sa.Column("area", sa.String(20), nullable=False, server_default="celulares"))
    op.create_index("ix_servicios_rapidos_area", "servicios_rapidos", ["area"])


def downgrade() -> None:
    op.drop_index("ix_servicios_rapidos_area", "servicios_rapidos")
    with op.batch_alter_table("servicios_rapidos") as b:
        b.drop_column("area")
