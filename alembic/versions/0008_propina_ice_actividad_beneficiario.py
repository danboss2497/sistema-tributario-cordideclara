"""Propina o servicio e ICE aparte, actividad del proveedor y persona beneficiaria (Vivienda) en los documentos.
Solo agrega columnas: las filas existentes quedan con propina e ICE en 0 y sin actividad ni beneficiario.

Revision ID: 0008
Revises: 0007
"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("documentos") as t:
        t.add_column(sa.Column("propina", sa.Numeric(14, 2), nullable=False, server_default="0"))
        t.add_column(sa.Column("ice", sa.Numeric(14, 2), nullable=False, server_default="0"))
        t.add_column(sa.Column("emisor_actividad", sa.String(length=200), nullable=True))
        t.add_column(sa.Column("beneficiario", sa.String(length=300), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("documentos") as t:
        for columna in ("beneficiario", "emisor_actividad", "ice", "propina"):
            t.drop_column(columna)
