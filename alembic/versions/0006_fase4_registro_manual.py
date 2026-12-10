"""Fase 4 (registro manual): anulación, respaldo adjunto y marca de registro manual en los documentos, y
las importaciones de Excel pendientes de confirmar. Solo agrega columnas (nulas) y una tabla: no toca datos.

Revision ID: 0006
Revises: 0005
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

COLUMNAS = (("registro_manual_en", sa.DateTime()), ("contraparte_tipo_id", sa.String(length=16)),
            ("adjunto_archivo", sa.String(length=64)), ("adjunto_tipo", sa.String(length=5)),
            ("anulado_en", sa.DateTime()), ("anulado_por", sa.Integer()),
            ("anulacion_motivo", sa.String(length=300)))


def upgrade() -> None:
    with op.batch_alter_table("documentos") as t:
        for nombre, tipo in COLUMNAS:
            t.add_column(sa.Column(nombre, tipo, nullable=True))
    op.create_table(
        "importaciones_excel",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("token", sa.String(length=64), nullable=False),
        sa.Column("usuario_id", sa.Integer(), nullable=False),
        sa.Column("contribuyente_id", sa.Integer(), nullable=False),
        sa.Column("tipo", sa.String(length=20), nullable=False),
        sa.Column("contenido_cifrado", sa.LargeBinary(), nullable=False),
        sa.Column("filas_validas", sa.Text(), nullable=False),
        sa.Column("creado_en", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["contribuyente_id"], ["contribuyentes.id"]),
        sa.ForeignKeyConstraint(["usuario_id"], ["usuarios.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token"),
    )
    op.create_index("ix_importaciones_excel_contribuyente_id", "importaciones_excel", ["contribuyente_id"])


def downgrade() -> None:
    op.drop_index("ix_importaciones_excel_contribuyente_id", table_name="importaciones_excel")
    op.drop_table("importaciones_excel")
    with op.batch_alter_table("documentos") as t:
        for nombre, _ in reversed(COLUMNAS):
            t.drop_column(nombre)
