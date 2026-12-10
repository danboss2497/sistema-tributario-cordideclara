"""Facturas escaneadas (RF-OCR): tablas de escaneos y de sus versiones, y la forma de pago en los documentos.
Solo crea tablas y agrega una columna nula: no toca datos.

Revision ID: 0007
Revises: 0006
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("documentos") as t:
        t.add_column(sa.Column("forma_pago", sa.String(length=60), nullable=True))
    op.create_table(
        "escaneos",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("contribuyente_id", sa.Integer(), nullable=False),
        sa.Column("usuario_id", sa.Integer(), nullable=False),
        sa.Column("lote", sa.String(length=32), nullable=False),
        sa.Column("nombre_original", sa.String(length=120), nullable=False),
        sa.Column("estado", sa.String(length=12), nullable=False),
        sa.Column("archivo", sa.String(length=64), nullable=True),
        sa.Column("tipo", sa.String(length=5), nullable=True),
        sa.Column("tamano", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("paginas", sa.Integer(), nullable=False),
        sa.Column("motor", sa.String(length=12), nullable=True),
        sa.Column("confianza", sa.Numeric(4, 3), nullable=True),
        sa.Column("datos", sa.Text(), nullable=False),
        sa.Column("confianzas", sa.Text(), nullable=False),
        sa.Column("avisos", sa.Text(), nullable=False),
        sa.Column("motivo", sa.String(length=500), nullable=False),
        sa.Column("operacion", sa.String(length=10), nullable=False),
        sa.Column("envio_ia_autorizado", sa.Boolean(), nullable=False),
        sa.Column("llamadas_ia", sa.Integer(), nullable=False),
        sa.Column("costo_ia_usd", sa.Numeric(14, 8), nullable=False),
        sa.Column("documento_id", sa.Integer(), nullable=True),
        sa.Column("duplicado_de_id", sa.Integer(), nullable=True),
        sa.Column("creado_en", sa.DateTime(), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(), nullable=False),
        sa.Column("procesado_en", sa.DateTime(), nullable=True),
        sa.Column("validado_en", sa.DateTime(), nullable=True),
        sa.Column("validado_por", sa.Integer(), nullable=True),
        sa.Column("eliminado_en", sa.DateTime(), nullable=True),
        sa.Column("eliminado_por", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["contribuyente_id"], ["contribuyentes.id"]),
        sa.ForeignKeyConstraint(["usuario_id"], ["usuarios.id"]),
        sa.ForeignKeyConstraint(["documento_id"], ["documentos.id"]),
        sa.ForeignKeyConstraint(["duplicado_de_id"], ["documentos.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for columna in ("contribuyente_id", "lote", "estado", "sha256", "documento_id", "eliminado_en"):
        op.create_index(f"ix_escaneos_{columna}", "escaneos", [columna])
    op.create_table(
        "escaneo_versiones",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("escaneo_id", sa.Integer(), nullable=False),
        sa.Column("tipo", sa.String(length=12), nullable=False),
        sa.Column("usuario_id", sa.Integer(), nullable=True),
        sa.Column("motor", sa.String(length=12), nullable=True),
        sa.Column("datos", sa.Text(), nullable=False),
        sa.Column("fecha", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["escaneo_id"], ["escaneos.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_escaneo_versiones_escaneo_id", "escaneo_versiones", ["escaneo_id"])


def downgrade() -> None:
    op.drop_index("ix_escaneo_versiones_escaneo_id", table_name="escaneo_versiones")
    op.drop_table("escaneo_versiones")
    for columna in ("contribuyente_id", "lote", "estado", "sha256", "documento_id", "eliminado_en"):
        op.drop_index(f"ix_escaneos_{columna}", table_name="escaneos")
    op.drop_table("escaneos")
    with op.batch_alter_table("documentos") as t:
        t.drop_column("forma_pago")
