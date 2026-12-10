"""Fase 2: documentos, ítems, sincronizaciones y programaciones del SRI.

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa


revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('programaciones_sync',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('contribuyente_id', sa.Integer(), nullable=False),
    sa.Column('usuario_id', sa.Integer(), nullable=False),
    sa.Column('tipo_documento', sa.String(length=20), nullable=False),
    sa.Column('frecuencia', sa.String(length=10), nullable=False),
    sa.Column('hora', sa.String(length=5), nullable=False),
    sa.Column('dia_semana', sa.Integer(), nullable=True),
    sa.Column('dia_mes', sa.Integer(), nullable=True),
    sa.Column('activa', sa.Boolean(), nullable=False),
    sa.Column('proxima_ejecucion', sa.DateTime(), nullable=True),
    sa.Column('ultima_ejecucion', sa.DateTime(), nullable=True),
    sa.Column('ultimo_estado', sa.String(length=30), nullable=True),
    sa.Column('pausada_motivo', sa.String(length=200), nullable=True),
    sa.Column('creado_en', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['contribuyente_id'], ['contribuyentes.id'], ),
    sa.ForeignKeyConstraint(['usuario_id'], ['usuarios.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('programaciones_sync', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_programaciones_sync_activa'), ['activa'], unique=False)
        batch_op.create_index(batch_op.f('ix_programaciones_sync_contribuyente_id'), ['contribuyente_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_programaciones_sync_proxima_ejecucion'), ['proxima_ejecucion'], unique=False)

    op.create_table('sincronizaciones',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('contribuyente_id', sa.Integer(), nullable=False),
    sa.Column('usuario_id', sa.Integer(), nullable=True),
    sa.Column('programacion_id', sa.Integer(), nullable=True),
    sa.Column('canal', sa.String(length=12), nullable=False),
    sa.Column('disparador', sa.String(length=12), nullable=False),
    sa.Column('tipo_documento', sa.String(length=20), nullable=True),
    sa.Column('anio', sa.Integer(), nullable=True),
    sa.Column('mes', sa.Integer(), nullable=True),
    sa.Column('fecha_desde', sa.Date(), nullable=True),
    sa.Column('fecha_hasta', sa.Date(), nullable=True),
    sa.Column('estado', sa.String(length=30), nullable=False),
    sa.Column('codigo_error', sa.String(length=30), nullable=True),
    sa.Column('atendida', sa.Boolean(), nullable=False),
    sa.Column('encontrados', sa.Integer(), nullable=False),
    sa.Column('descargados', sa.Integer(), nullable=False),
    sa.Column('duplicados', sa.Integer(), nullable=False),
    sa.Column('errores', sa.Integer(), nullable=False),
    sa.Column('intentos', sa.Integer(), nullable=False),
    sa.Column('mensaje', sa.String(length=500), nullable=False),
    sa.Column('detalle_errores', sa.Text(), nullable=False),
    sa.Column('creado_en', sa.DateTime(), nullable=False),
    sa.Column('iniciado_en', sa.DateTime(), nullable=True),
    sa.Column('finalizado_en', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['contribuyente_id'], ['contribuyentes.id'], ),
    sa.ForeignKeyConstraint(['programacion_id'], ['programaciones_sync.id'], ),
    sa.ForeignKeyConstraint(['usuario_id'], ['usuarios.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('sincronizaciones', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_sincronizaciones_contribuyente_id'), ['contribuyente_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_sincronizaciones_creado_en'), ['creado_en'], unique=False)
        batch_op.create_index(batch_op.f('ix_sincronizaciones_estado'), ['estado'], unique=False)
        batch_op.create_index(batch_op.f('ix_sincronizaciones_usuario_id'), ['usuario_id'], unique=False)

    op.create_table('documentos',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('contribuyente_id', sa.Integer(), nullable=False),
    sa.Column('tipo', sa.String(length=20), nullable=False),
    sa.Column('operacion', sa.String(length=10), nullable=False),
    sa.Column('origen', sa.String(length=12), nullable=False),
    sa.Column('via', sa.String(length=20), nullable=True),
    sa.Column('clave_acceso', sa.String(length=49), nullable=True),
    sa.Column('numero', sa.String(length=17), nullable=False),
    sa.Column('fecha_emision', sa.Date(), nullable=False),
    sa.Column('emisor_ruc', sa.String(length=13), nullable=False),
    sa.Column('emisor_razon_social', sa.String(length=300), nullable=False),
    sa.Column('receptor_identificacion', sa.String(length=20), nullable=True),
    sa.Column('receptor_nombre', sa.String(length=300), nullable=True),
    sa.Column('base_imponible', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('iva', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('total', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('estado', sa.String(length=30), nullable=False),
    sa.Column('categoria_id', sa.Integer(), nullable=True),
    sa.Column('periodo_fiscal', sa.String(length=7), nullable=True),
    sa.Column('numero_autorizacion', sa.String(length=49), nullable=True),
    sa.Column('fecha_autorizacion', sa.DateTime(), nullable=True),
    sa.Column('motivo', sa.String(length=300), nullable=True),
    sa.Column('cod_doc_modificado', sa.String(length=2), nullable=True),
    sa.Column('numero_modificado', sa.String(length=17), nullable=True),
    sa.Column('fecha_modificado', sa.Date(), nullable=True),
    sa.Column('factura_relacionada_id', sa.Integer(), nullable=True),
    sa.Column('xml_archivo', sa.String(length=64), nullable=True),
    sa.Column('ride_archivo', sa.String(length=64), nullable=True),
    sa.Column('xml_sha256', sa.String(length=64), nullable=True),
    sa.Column('sincronizacion_id', sa.Integer(), nullable=True),
    sa.Column('creado_por', sa.Integer(), nullable=True),
    sa.Column('creado_en', sa.DateTime(), nullable=False),
    sa.Column('actualizado_en', sa.DateTime(), nullable=False),
    sa.Column('eliminado_en', sa.DateTime(), nullable=True),
    sa.Column('eliminado_por', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['categoria_id'], ['categorias.id'], ),
    sa.ForeignKeyConstraint(['contribuyente_id'], ['contribuyentes.id'], ),
    sa.ForeignKeyConstraint(['factura_relacionada_id'], ['documentos.id'], ),
    sa.ForeignKeyConstraint(['sincronizacion_id'], ['sincronizaciones.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('contribuyente_id', 'clave_acceso', name='uq_documento_contribuyente_clave')
    )
    with op.batch_alter_table('documentos', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_documentos_categoria_id'), ['categoria_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_documentos_clave_acceso'), ['clave_acceso'], unique=False)
        batch_op.create_index('ix_documentos_contrib_fecha', ['contribuyente_id', 'fecha_emision'], unique=False)
        batch_op.create_index(batch_op.f('ix_documentos_contribuyente_id'), ['contribuyente_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_documentos_eliminado_en'), ['eliminado_en'], unique=False)
        batch_op.create_index(batch_op.f('ix_documentos_emisor_ruc'), ['emisor_ruc'], unique=False)
        batch_op.create_index(batch_op.f('ix_documentos_estado'), ['estado'], unique=False)
        batch_op.create_index(batch_op.f('ix_documentos_factura_relacionada_id'), ['factura_relacionada_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_documentos_fecha_emision'), ['fecha_emision'], unique=False)
        batch_op.create_index(batch_op.f('ix_documentos_numero'), ['numero'], unique=False)
        batch_op.create_index(batch_op.f('ix_documentos_origen'), ['origen'], unique=False)
        batch_op.create_index(batch_op.f('ix_documentos_sincronizacion_id'), ['sincronizacion_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_documentos_tipo'), ['tipo'], unique=False)

    op.create_table('documento_items',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('documento_id', sa.Integer(), nullable=False),
    sa.Column('orden', sa.Integer(), nullable=False),
    sa.Column('codigo', sa.String(length=60), nullable=True),
    sa.Column('descripcion', sa.String(length=500), nullable=False),
    sa.Column('cantidad', sa.Numeric(precision=14, scale=6), nullable=False),
    sa.Column('precio_unitario', sa.Numeric(precision=16, scale=6), nullable=False),
    sa.Column('descuento', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('base_imponible', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('iva_porcentaje', sa.Numeric(precision=5, scale=2), nullable=True),
    sa.Column('iva_valor', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('categoria_id', sa.Integer(), nullable=True),
    sa.Column('impuesto', sa.String(length=10), nullable=True),
    sa.Column('codigo_retencion', sa.String(length=10), nullable=True),
    sa.Column('porcentaje_retenido', sa.Numeric(precision=7, scale=2), nullable=True),
    sa.Column('valor_retenido', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('doc_sustento_numero', sa.String(length=17), nullable=True),
    sa.Column('doc_sustento_fecha', sa.Date(), nullable=True),
    sa.ForeignKeyConstraint(['categoria_id'], ['categorias.id'], ),
    sa.ForeignKeyConstraint(['documento_id'], ['documentos.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('documento_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_documento_items_documento_id'), ['documento_id'], unique=False)



def downgrade() -> None:
    with op.batch_alter_table('documento_items', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_documento_items_documento_id'))

    op.drop_table('documento_items')
    with op.batch_alter_table('documentos', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_documentos_tipo'))
        batch_op.drop_index(batch_op.f('ix_documentos_sincronizacion_id'))
        batch_op.drop_index(batch_op.f('ix_documentos_origen'))
        batch_op.drop_index(batch_op.f('ix_documentos_numero'))
        batch_op.drop_index(batch_op.f('ix_documentos_fecha_emision'))
        batch_op.drop_index(batch_op.f('ix_documentos_factura_relacionada_id'))
        batch_op.drop_index(batch_op.f('ix_documentos_estado'))
        batch_op.drop_index(batch_op.f('ix_documentos_emisor_ruc'))
        batch_op.drop_index(batch_op.f('ix_documentos_eliminado_en'))
        batch_op.drop_index(batch_op.f('ix_documentos_contribuyente_id'))
        batch_op.drop_index('ix_documentos_contrib_fecha')
        batch_op.drop_index(batch_op.f('ix_documentos_clave_acceso'))
        batch_op.drop_index(batch_op.f('ix_documentos_categoria_id'))

    op.drop_table('documentos')
    with op.batch_alter_table('sincronizaciones', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_sincronizaciones_usuario_id'))
        batch_op.drop_index(batch_op.f('ix_sincronizaciones_estado'))
        batch_op.drop_index(batch_op.f('ix_sincronizaciones_creado_en'))
        batch_op.drop_index(batch_op.f('ix_sincronizaciones_contribuyente_id'))

    op.drop_table('sincronizaciones')
    with op.batch_alter_table('programaciones_sync', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_programaciones_sync_proxima_ejecucion'))
        batch_op.drop_index(batch_op.f('ix_programaciones_sync_contribuyente_id'))
        batch_op.drop_index(batch_op.f('ix_programaciones_sync_activa'))

    op.drop_table('programaciones_sync')
