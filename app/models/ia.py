"""Fase 3 (RF-IA): clasificación de documentos e ítems, historial, reglas por proveedor, consumo y cola."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (Boolean, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.mixins import BorradoLogico
from app.models.usuario import ahora

# De dónde salió la categoría (RF-IA-06). «factura» = nota de crédito que hereda de su factura (RN-03).
ORIGENES_CLASIFICACION = {"ia": "IA", "manual": "Manual", "regla": "Regla del proveedor", "factura": "Heredada de la factura"}
ESTADOS_CLASIFICACION = {"clasificado": "Clasificado", "requiere_revision": "Requiere revisión (baja confianza)",
                         "revision_manual": "Pendiente de revisión manual", "revisado": "Revisado por un usuario"}
ESTADOS_COLA = {"pendiente": "En cola", "en_proceso": "En proceso", "error": "Error", "clasificado": "Clasificado"}


class Clasificacion(Base):
    """Clasificación vigente de un documento (una por documento; los cambios quedan en el historial)."""
    __tablename__ = "ia_clasificaciones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    documento_id: Mapped[int] = mapped_column(ForeignKey("documentos.id"), unique=True, index=True)
    categoria_id: Mapped[int | None] = mapped_column(ForeignKey("categorias.id"), nullable=True)  # la de mayor base
    confianza: Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)               # la menor de sus ítems
    justificacion: Mapped[str] = mapped_column(String(500), default="")
    origen: Mapped[str] = mapped_column(String(10))                 # ia | manual | regla | factura
    estado: Mapped[str] = mapped_column(String(20))                 # ver ESTADOS_CLASIFICACION
    usuario_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    modelo: Mapped[str | None] = mapped_column(String(60), nullable=True)
    tokens_entrada: Mapped[int] = mapped_column(Integer, default=0)
    tokens_salida: Mapped[int] = mapped_column(Integer, default=0)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora, onupdate=ahora)

    categoria = relationship("Categoria")


class ClasificacionItem(Base):
    """RF-IA-04: categoría de cada línea cuando una factura mezcla categorías."""
    __tablename__ = "ia_clasificaciones_item"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    documento_id: Mapped[int] = mapped_column(ForeignKey("documentos.id"), index=True)
    documento_item_id: Mapped[int] = mapped_column(ForeignKey("documento_items.id"), unique=True)
    categoria_id: Mapped[int | None] = mapped_column(ForeignKey("categorias.id"), nullable=True)
    confianza: Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)
    justificacion: Mapped[str] = mapped_column(String(500), default="")
    origen: Mapped[str] = mapped_column(String(10))
    requiere_revision: Mapped[bool] = mapped_column(Boolean, default=False)
    usuario_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora, onupdate=ahora)

    categoria = relationship("Categoria")


class HistorialClasificacion(Base):
    """RF-IA-06: cada cambio de categoría (quién, cuándo, de qué a qué y con qué origen)."""
    __tablename__ = "ia_historial"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    documento_id: Mapped[int] = mapped_column(ForeignKey("documentos.id"), index=True)
    documento_item_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # sin FK: se conserva siempre
    accion: Mapped[str] = mapped_column(String(20))   # clasificar | corregir | confirmar | validar
    categoria_anterior_id: Mapped[int | None] = mapped_column(ForeignKey("categorias.id"), nullable=True)
    categoria_nueva_id: Mapped[int | None] = mapped_column(ForeignKey("categorias.id"), nullable=True)
    origen_anterior: Mapped[str | None] = mapped_column(String(10), nullable=True)
    origen_nuevo: Mapped[str] = mapped_column(String(10))
    confianza: Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)
    usuario_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fecha: Mapped[datetime] = mapped_column(DateTime, default=ahora)

    categoria_anterior = relationship("Categoria", foreign_keys=[categoria_anterior_id])
    categoria_nueva = relationship("Categoria", foreign_keys=[categoria_nueva_id])


class ReglaProveedor(BorradoLogico, Base):
    """RF-IA-07: «lo de este proveedor es de tal categoría», por contribuyente. Se aplica antes de consultar a la IA."""
    __tablename__ = "ia_reglas"
    __table_args__ = (UniqueConstraint("contribuyente_id", "proveedor_ruc", name="uq_regla_contribuyente_proveedor"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contribuyente_id: Mapped[int] = mapped_column(ForeignKey("contribuyentes.id"), index=True)
    proveedor_ruc: Mapped[str] = mapped_column(String(13))
    proveedor_nombre: Mapped[str] = mapped_column(String(300))
    categoria_id: Mapped[int] = mapped_column(ForeignKey("categorias.id"))
    activa: Mapped[bool] = mapped_column(Boolean, default=True)
    usos: Mapped[int] = mapped_column(Integer, default=0)
    creado_por: Mapped[int | None] = mapped_column(Integer, nullable=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora, onupdate=ahora)

    categoria = relationship("Categoria")
    contribuyente = relationship("Contribuyente")


class ConsumoIA(Base):
    """RF-IA-08: una fila por llamada a la API con su consumo y costo ESTIMADO."""
    __tablename__ = "ia_consumo"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), index=True)
    documento_id: Mapped[int | None] = mapped_column(ForeignKey("documentos.id"), nullable=True)
    periodo: Mapped[str] = mapped_column(String(7), index=True)     # AAAA-MM (UTC)
    modelo: Mapped[str] = mapped_column(String(60))
    tokens_entrada: Mapped[int] = mapped_column(Integer, default=0)
    tokens_salida: Mapped[int] = mapped_column(Integer, default=0)
    costo_usd: Mapped[Decimal] = mapped_column(Numeric(14, 8), default=0)
    resultado: Mapped[str] = mapped_column(String(20), default="ok")  # ok | respuesta_invalida
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora)


class ColaIA(Base):
    """RF-IA-09: cola de clasificación persistida, para no perder documentos ante errores o reinicios."""
    __tablename__ = "ia_cola"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    documento_id: Mapped[int] = mapped_column(ForeignKey("documentos.id"), unique=True, index=True)
    solicitado_por: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), index=True)
    estado: Mapped[str] = mapped_column(String(12), default="pendiente", index=True)
    forzar: Mapped[bool] = mapped_column(Boolean, default=False)              # reclasificar lo ya clasificado
    sobrescribir_manual: Mapped[bool] = mapped_column(Boolean, default=False)  # confirmado por el usuario
    intentos: Mapped[int] = mapped_column(Integer, default=0)
    codigo_error: Mapped[str | None] = mapped_column(String(30), nullable=True)
    mensaje: Mapped[str] = mapped_column(String(500), default="")             # NUNCA claves ni texto de la API
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora, onupdate=ahora)
