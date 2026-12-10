"""Fase 3: clasificación por IA (clasificaciones, historial, reglas por proveedor, consumo y cola).

Solo crea tablas nuevas: no modifica ni borra datos existentes.

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa


revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def _fk(col: str, destino: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([col], [destino])


def upgrade() -> None:
    op.create_table(
        "ia_clasificaciones",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("documento_id", sa.Integer(), nullable=False),
        sa.Column("categoria_id", sa.Integer(), nullable=True),
        sa.Column("confianza", sa.Numeric(precision=4, scale=3), nullable=True),
        sa.Column("justificacion", sa.String(length=500), nullable=False),
        sa.Column("origen", sa.String(length=10), nullable=False),
        sa.Column("estado", sa.String(length=20), nullable=False),
        sa.Column("usuario_id", sa.Integer(), nullable=True),
        sa.Column("modelo", sa.String(length=60), nullable=True),
        sa.Column("tokens_entrada", sa.Integer(), nullable=False),
        sa.Column("tokens_salida", sa.Integer(), nullable=False),
        sa.Column("creado_en", sa.DateTime(), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(), nullable=False),
        _fk("documento_id", "documentos.id"), _fk("categoria_id", "categorias.id"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ia_clasificaciones_documento_id", "ia_clasificaciones", ["documento_id"], unique=True)

    op.create_table(
        "ia_clasificaciones_item",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("documento_id", sa.Integer(), nullable=False),
        sa.Column("documento_item_id", sa.Integer(), nullable=False),
        sa.Column("categoria_id", sa.Integer(), nullable=True),
        sa.Column("confianza", sa.Numeric(precision=4, scale=3), nullable=True),
        sa.Column("justificacion", sa.String(length=500), nullable=False),
        sa.Column("origen", sa.String(length=10), nullable=False),
        sa.Column("requiere_revision", sa.Boolean(), nullable=False),
        sa.Column("usuario_id", sa.Integer(), nullable=True),
        sa.Column("actualizado_en", sa.DateTime(), nullable=False),
        _fk("documento_id", "documentos.id"), _fk("documento_item_id", "documento_items.id"),
        _fk("categoria_id", "categorias.id"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("documento_item_id"),
    )
    op.create_index("ix_ia_clasificaciones_item_documento_id", "ia_clasificaciones_item", ["documento_id"])

    op.create_table(
        "ia_historial",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("documento_id", sa.Integer(), nullable=False),
        sa.Column("documento_item_id", sa.Integer(), nullable=True),
        sa.Column("accion", sa.String(length=20), nullable=False),
        sa.Column("categoria_anterior_id", sa.Integer(), nullable=True),
        sa.Column("categoria_nueva_id", sa.Integer(), nullable=True),
        sa.Column("origen_anterior", sa.String(length=10), nullable=True),
        sa.Column("origen_nuevo", sa.String(length=10), nullable=False),
        sa.Column("confianza", sa.Numeric(precision=4, scale=3), nullable=True),
        sa.Column("usuario_id", sa.Integer(), nullable=True),
        sa.Column("fecha", sa.DateTime(), nullable=False),
        _fk("documento_id", "documentos.id"), _fk("categoria_anterior_id", "categorias.id"),
        _fk("categoria_nueva_id", "categorias.id"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ia_historial_documento_id", "ia_historial", ["documento_id"])

    op.create_table(
        "ia_reglas",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("contribuyente_id", sa.Integer(), nullable=False),
        sa.Column("proveedor_ruc", sa.String(length=13), nullable=False),
        sa.Column("proveedor_nombre", sa.String(length=300), nullable=False),
        sa.Column("categoria_id", sa.Integer(), nullable=False),
        sa.Column("activa", sa.Boolean(), nullable=False),
        sa.Column("usos", sa.Integer(), nullable=False),
        sa.Column("creado_por", sa.Integer(), nullable=True),
        sa.Column("creado_en", sa.DateTime(), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(), nullable=False),
        sa.Column("eliminado_en", sa.DateTime(), nullable=True),
        sa.Column("eliminado_por", sa.Integer(), nullable=True),
        _fk("contribuyente_id", "contribuyentes.id"), _fk("categoria_id", "categorias.id"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("contribuyente_id", "proveedor_ruc", name="uq_regla_contribuyente_proveedor"),
    )
    op.create_index("ix_ia_reglas_contribuyente_id", "ia_reglas", ["contribuyente_id"])
    op.create_index("ix_ia_reglas_eliminado_en", "ia_reglas", ["eliminado_en"])

    op.create_table(
        "ia_consumo",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("usuario_id", sa.Integer(), nullable=False),
        sa.Column("documento_id", sa.Integer(), nullable=True),
        sa.Column("periodo", sa.String(length=7), nullable=False),
        sa.Column("modelo", sa.String(length=60), nullable=False),
        sa.Column("tokens_entrada", sa.Integer(), nullable=False),
        sa.Column("tokens_salida", sa.Integer(), nullable=False),
        sa.Column("costo_usd", sa.Numeric(precision=14, scale=8), nullable=False),
        sa.Column("resultado", sa.String(length=20), nullable=False),
        sa.Column("creado_en", sa.DateTime(), nullable=False),
        _fk("usuario_id", "usuarios.id"), _fk("documento_id", "documentos.id"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ia_consumo_usuario_id", "ia_consumo", ["usuario_id"])
    op.create_index("ix_ia_consumo_periodo", "ia_consumo", ["periodo"])

    op.create_table(
        "ia_cola",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("documento_id", sa.Integer(), nullable=False),
        sa.Column("solicitado_por", sa.Integer(), nullable=False),
        sa.Column("estado", sa.String(length=12), nullable=False),
        sa.Column("forzar", sa.Boolean(), nullable=False),
        sa.Column("sobrescribir_manual", sa.Boolean(), nullable=False),
        sa.Column("intentos", sa.Integer(), nullable=False),
        sa.Column("codigo_error", sa.String(length=30), nullable=True),
        sa.Column("mensaje", sa.String(length=500), nullable=False),
        sa.Column("creado_en", sa.DateTime(), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(), nullable=False),
        _fk("documento_id", "documentos.id"), _fk("solicitado_por", "usuarios.id"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ia_cola_documento_id", "ia_cola", ["documento_id"], unique=True)
    op.create_index("ix_ia_cola_solicitado_por", "ia_cola", ["solicitado_por"])
    op.create_index("ix_ia_cola_estado", "ia_cola", ["estado"])


def downgrade() -> None:
    for tabla in ["ia_cola", "ia_consumo", "ia_reglas", "ia_historial", "ia_clasificaciones_item", "ia_clasificaciones"]:
        op.drop_table(tabla)
