"""Fase 1: contribuyentes, credenciales, consentimientos, parámetros, auditoría.

Revision ID: 0002
Revises: 0001
"""
from datetime import datetime

from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

CATEGORIAS = ["Alimentación", "Vivienda", "Salud (medicina)", "Educación", "Vestimenta", "Turismo",
              "Otros / No deducible"]
IVA = [(0, False), (5, False), (15, True)]


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("usuarios")}
    with op.batch_alter_table("usuarios") as t:
        if "openai_token_cifrado" not in cols:
            t.add_column(sa.Column("openai_token_cifrado", sa.Text(), nullable=True))
        if "openai_token_actualizado" not in cols:
            t.add_column(sa.Column("openai_token_actualizado", sa.DateTime(), nullable=True))

    op.create_table(
        "contribuyentes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("usuario_id", sa.Integer(), sa.ForeignKey("usuarios.id"), nullable=False),
        sa.Column("identificacion", sa.String(13), nullable=False),
        sa.Column("nombre", sa.String(200), nullable=False),
        sa.Column("tipo", sa.String(20), nullable=False),
        sa.Column("correo_titular", sa.String(254), nullable=True),
        sa.Column("activo", sa.Boolean(), nullable=False),
        sa.Column("creado_en", sa.DateTime(), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(), nullable=False),
        sa.Column("eliminado_en", sa.DateTime(), nullable=True),
        sa.Column("eliminado_por", sa.Integer(), nullable=True),
    )
    op.create_index("ix_contribuyentes_usuario_id", "contribuyentes", ["usuario_id"])
    op.create_index("ix_contribuyentes_identificacion", "contribuyentes", ["identificacion"])
    op.create_index("ix_contribuyentes_correo_titular", "contribuyentes", ["correo_titular"])
    op.create_index("ix_contribuyentes_eliminado_en", "contribuyentes", ["eliminado_en"])

    op.create_table(
        "credenciales_sri",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("contribuyente_id", sa.Integer(), sa.ForeignKey("contribuyentes.id"), nullable=False, unique=True),
        sa.Column("usuario_cifrado", sa.Text(), nullable=False),
        sa.Column("clave_cifrada", sa.Text(), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(), nullable=False),
    )

    op.create_table(
        "consentimientos",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("contribuyente_id", sa.Integer(), sa.ForeignKey("contribuyentes.id"), nullable=False),
        sa.Column("registrado_por", sa.Integer(), sa.ForeignKey("usuarios.id"), nullable=False),
        sa.Column("version_texto", sa.String(20), nullable=False),
        sa.Column("huella_texto", sa.String(64), nullable=False),
        sa.Column("aceptado_en", sa.DateTime(), nullable=False),
        sa.Column("revocado_en", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_consentimientos_contribuyente_id", "consentimientos", ["contribuyente_id"])

    categorias = op.create_table(
        "categorias",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("nombre", sa.String(60), nullable=False, unique=True),
        sa.Column("activa", sa.Boolean(), nullable=False),
        sa.Column("orden", sa.Integer(), nullable=False),
    )
    iva = op.create_table(
        "porcentajes_iva",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("porcentaje", sa.Numeric(5, 2), nullable=False, unique=True),
        sa.Column("activo", sa.Boolean(), nullable=False),
        sa.Column("predeterminado", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "valores_referencia",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("anio", sa.Integer(), nullable=False),
        sa.Column("categoria_id", sa.Integer(), sa.ForeignKey("categorias.id"), nullable=False),
        sa.Column("monto", sa.Numeric(12, 2), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("anio", "categoria_id", name="uq_valor_ref_anio_categoria"),
    )
    op.create_index("ix_valores_referencia_anio", "valores_referencia", ["anio"])

    op.create_table(
        "auditoria",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("fecha", sa.DateTime(), nullable=False),
        sa.Column("usuario_id", sa.Integer(), nullable=True),
        sa.Column("accion", sa.String(60), nullable=False),
        sa.Column("entidad", sa.String(40), nullable=False),
        sa.Column("entidad_id", sa.String(40), nullable=True),
        sa.Column("detalle", sa.Text(), nullable=False),
        sa.Column("ip", sa.String(45), nullable=True),
    )
    op.create_index("ix_auditoria_fecha", "auditoria", ["fecha"])
    op.create_index("ix_auditoria_usuario_id", "auditoria", ["usuario_id"])
    op.create_index("ix_auditoria_accion", "auditoria", ["accion"])

    # Datos iniciales: las 7 categorías del PDF y los porcentajes de IVA habituales.
    # (No se inventan valores de referencia anuales: los define el administrador.)
    op.bulk_insert(categorias, [{"nombre": n, "activa": True, "orden": i} for i, n in enumerate(CATEGORIAS, 1)])
    op.bulk_insert(iva, [{"porcentaje": p, "activo": True, "predeterminado": d} for p, d in IVA])

    # Bases creadas antes de existir los roles: el usuario más antiguo pasa a administrador.
    op.execute(
        "UPDATE usuarios SET rol = 'administrador' "
        "WHERE id = (SELECT MIN(id) FROM (SELECT id FROM usuarios) AS u) "
        "AND NOT EXISTS (SELECT 1 FROM (SELECT rol FROM usuarios WHERE rol = 'administrador') AS a)")


def downgrade() -> None:
    for tabla in ["auditoria", "valores_referencia", "porcentajes_iva", "categorias", "consentimientos",
                  "credenciales_sri", "contribuyentes"]:
        op.drop_table(tabla)
    with op.batch_alter_table("usuarios") as t:
        t.drop_column("openai_token_actualizado")
        t.drop_column("openai_token_cifrado")
