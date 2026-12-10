"""Base: tabla de usuarios (RF-USR-01).

Si la tabla ya existe (base creada por la versión anterior con create_all) no se toca.

Revision ID: 0001
Revises:
"""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("usuarios"):
        return
    op.create_table(
        "usuarios",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("nombre", sa.String(120), nullable=False),
        sa.Column("correo", sa.String(254), nullable=False),
        sa.Column("hash_contrasena", sa.String(255), nullable=False),
        sa.Column("rol", sa.String(20), nullable=False),
        sa.Column("intentos_fallidos", sa.Integer(), nullable=False),
        sa.Column("bloqueado_hasta", sa.DateTime(), nullable=True),
        sa.Column("creado_en", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_usuarios_correo", "usuarios", ["correo"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_usuarios_correo", table_name="usuarios")
    op.drop_table("usuarios")
