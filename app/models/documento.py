"""Documentos (comprobantes) y sus ítems, bitácora/programación de sincronizaciones con el SRI (Fase 2) y lo propio
del registro manual (Fase 4)."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (Boolean, Date, DateTime, ForeignKey, Index, Integer, LargeBinary, Numeric, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.mixins import BorradoLogico
from app.models.usuario import ahora

# Tipos de comprobante soportados (código SRI entre paréntesis): factura (01), nota de crédito (04), retención (07)
TIPOS_DOCUMENTO = {"factura": "Factura", "nota_credito": "Nota de crédito", "retencion": "Retención"}
ORIGENES = {"sri": "SRI", "escaneado": "Escaneado", "manual": "Manual"}
# RF-DOC-04: estados del documento
ESTADOS = {"pendiente_clasificacion": "Pendiente de clasificación", "clasificado": "Clasificado",
           "requiere_revision": "Requiere revisión", "validado": "Validado"}


class Documento(BorradoLogico, Base):
    """Comprobante de un contribuyente. RN-01: se identifica por su clave de acceso (49 dígitos), sin duplicados."""
    __tablename__ = "documentos"
    __table_args__ = (
        # La clave es única por contribuyente (el mismo comprobante puede existir en el comprador y en el vendedor).
        UniqueConstraint("contribuyente_id", "clave_acceso", name="uq_documento_contribuyente_clave"),
        Index("ix_documentos_contrib_fecha", "contribuyente_id", "fecha_emision"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contribuyente_id: Mapped[int] = mapped_column(ForeignKey("contribuyentes.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(20), index=True)            # factura | nota_credito | retencion
    operacion: Mapped[str] = mapped_column(String(10), default="compra")  # compra | venta (desde el punto de vista del contribuyente)
    origen: Mapped[str] = mapped_column(String(12), default="sri", index=True)  # RF-REG-07: sri | escaneado | manual
    via: Mapped[str | None] = mapped_column(String(20), nullable=True)   # portal | xml_manual | formulario | excel (cómo llegó)
    clave_acceso: Mapped[str | None] = mapped_column(String(49), nullable=True, index=True)  # nulo solo en manual/escaneado
    numero: Mapped[str] = mapped_column(String(17), index=True)          # 001-002-000012345
    fecha_emision: Mapped[date] = mapped_column(Date, index=True)
    emisor_ruc: Mapped[str] = mapped_column(String(13), index=True)
    emisor_razon_social: Mapped[str] = mapped_column(String(300))
    receptor_identificacion: Mapped[str | None] = mapped_column(String(20), nullable=True)
    receptor_nombre: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Importes (siempre positivos; las notas de crédito restan al calcular reportes). En una retención:
    # base_imponible = 0, iva = 0 y total = total retenido (renta + IVA + ISD).
    base_imponible: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    iva: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    total: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    # Aparte de la base y del IVA: base + IVA + ICE + propina = total.
    propina: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, server_default="0")   # propina o servicio
    ice: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, server_default="0")       # ICE y otros que no son IVA
    emisor_actividad: Mapped[str | None] = mapped_column(String(200), nullable=True)          # ayuda a clasificar (RF-IA-01)
    beneficiario: Mapped[str | None] = mapped_column(String(300), nullable=True)              # solo gastos de Vivienda
    estado: Mapped[str] = mapped_column(String(30), default="pendiente_clasificacion", index=True)
    categoria_id: Mapped[int | None] = mapped_column(ForeignKey("categorias.id"), nullable=True, index=True)
    periodo_fiscal: Mapped[str | None] = mapped_column(String(7), nullable=True)  # AAAA-MM (retenciones, RN-05)
    numero_autorizacion: Mapped[str | None] = mapped_column(String(49), nullable=True)
    forma_pago: Mapped[str | None] = mapped_column(String(60), nullable=True)      # facturas escaneadas (RF-OCR-02)
    fecha_autorizacion: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Notas de crédito (RF-SRI-10 / RN-03): datos del documento que modifican y vínculo con la factura.
    motivo: Mapped[str | None] = mapped_column(String(300), nullable=True)
    cod_doc_modificado: Mapped[str | None] = mapped_column(String(2), nullable=True)
    numero_modificado: Mapped[str | None] = mapped_column(String(17), nullable=True)
    fecha_modificado: Mapped[date | None] = mapped_column(Date, nullable=True)
    factura_relacionada_id: Mapped[int | None] = mapped_column(ForeignKey("documentos.id"), nullable=True, index=True)
    # Respaldo original (RF-SRI-04), SIEMPRE cifrado en disco (RF-SEG-02): ver app/security/archivos.py
    xml_archivo: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ride_archivo: Mapped[str | None] = mapped_column(String(64), nullable=True)
    xml_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sincronizacion_id: Mapped[int | None] = mapped_column(ForeignKey("sincronizaciones.id"), nullable=True, index=True)
    # Registro manual (RF-REG). Se conserva aunque después llegue el XML del SRI (RN-02).
    registro_manual_en: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # cuándo se ingresó a mano
    contraparte_tipo_id: Mapped[str | None] = mapped_column(String(16), nullable=True)    # cedula | ruc | pasaporte...
    adjunto_archivo: Mapped[str | None] = mapped_column(String(64), nullable=True)        # respaldo cifrado (RF-REG-06)
    adjunto_tipo: Mapped[str | None] = mapped_column(String(5), nullable=True)            # pdf | png | jpg
    # Anulación (RN-07): el registro se conserva y se ve, pero no cuenta en los totales.
    anulado_en: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    anulado_por: Mapped[int | None] = mapped_column(Integer, nullable=True)
    anulacion_motivo: Mapped[str | None] = mapped_column(String(300), nullable=True)
    creado_por: Mapped[int | None] = mapped_column(Integer, nullable=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora, onupdate=ahora)

    items: Mapped[list["DocumentoItem"]] = relationship(back_populates="documento", cascade="all, delete-orphan",
                                                        order_by="DocumentoItem.orden")
    categoria = relationship("Categoria")
    contribuyente = relationship("Contribuyente")
    factura_relacionada: Mapped["Documento | None"] = relationship(remote_side="Documento.id")

    @classmethod
    def vigentes(cls) -> tuple:
        """Condiciones de lo que cuenta en totales y procesos: ni eliminado ni anulado (RN-07)."""
        return cls.eliminado_en.is_(None), cls.anulado_en.is_(None)

    @property
    def vigente(self) -> bool:
        return self.eliminado_en is None and self.anulado_en is None

    @property
    def contraparte(self) -> str:
        """La otra parte del comprobante: proveedor o cliente (en una retención recibida, el agente que retuvo)."""
        emisor_soy_yo = (self.operacion == "venta") if self.tipo != "retencion" else (self.operacion == "compra")
        if emisor_soy_yo:
            return self.receptor_nombre or self.receptor_identificacion or "—"
        return self.emisor_razon_social

    @property
    def importe_firmado(self) -> Decimal:
        """Las notas de crédito se muestran restando."""
        return -self.total if self.tipo == "nota_credito" else self.total


class DocumentoItem(Base):
    """Línea de detalle. En retenciones cada línea es un impuesto retenido (renta, IVA o ISD)."""
    __tablename__ = "documento_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    documento_id: Mapped[int] = mapped_column(ForeignKey("documentos.id"), index=True)
    orden: Mapped[int] = mapped_column(Integer, default=0)
    codigo: Mapped[str | None] = mapped_column(String(60), nullable=True)
    descripcion: Mapped[str] = mapped_column(String(500), default="")
    cantidad: Mapped[Decimal] = mapped_column(Numeric(14, 6), default=0)
    precio_unitario: Mapped[Decimal] = mapped_column(Numeric(16, 6), default=0)
    descuento: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    base_imponible: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    iva_porcentaje: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    iva_valor: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    categoria_id: Mapped[int | None] = mapped_column(ForeignKey("categorias.id"), nullable=True)  # clasificación por ítem (RF-IA)
    # Solo retenciones:
    impuesto: Mapped[str | None] = mapped_column(String(10), nullable=True)           # renta | iva | isd
    codigo_retencion: Mapped[str | None] = mapped_column(String(10), nullable=True)
    porcentaje_retenido: Mapped[Decimal | None] = mapped_column(Numeric(7, 2), nullable=True)
    valor_retenido: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    doc_sustento_numero: Mapped[str | None] = mapped_column(String(17), nullable=True)
    doc_sustento_fecha: Mapped[date | None] = mapped_column(Date, nullable=True)

    documento: Mapped[Documento] = relationship(back_populates="items")


# ----------------------------------------------------------------------- sincronización con el SRI
TIPOS_SYNC = {"compras": "Facturas de compra", "retenciones": "Retenciones de ventas",
              "notas_credito": "Notas de crédito de compras"}
FRECUENCIAS = {"manual": "Solo manual", "diaria": "Diaria", "semanal": "Semanal", "mensual": "Mensual"}
# Estados de una sincronización (RF-SRI-07/09)
ESTADOS_SYNC = {"en_cola": "En cola", "en_curso": "En curso", "completada": "Completada",
                "completada_con_errores": "Completada con errores", "fallida": "Fallida",
                "requiere_intervencion": "Requiere intervención"}


class Sincronizacion(Base):
    """RF-SRI-09: bitácora de cada sincronización (o carga de XML) con su resultado."""
    __tablename__ = "sincronizaciones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contribuyente_id: Mapped[int] = mapped_column(ForeignKey("contribuyentes.id"), index=True)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True, index=True)
    programacion_id: Mapped[int | None] = mapped_column(ForeignKey("programaciones_sync.id"), nullable=True)
    canal: Mapped[str] = mapped_column(String(12), default="portal")           # portal | xml_manual | claves
    disparador: Mapped[str] = mapped_column(String(12), default="manual")      # manual | programada
    tipo_documento: Mapped[str | None] = mapped_column(String(20), nullable=True)  # compras | retenciones | notas_credito
    anio: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mes: Mapped[int | None] = mapped_column(Integer, nullable=True)            # nulo = todo el año
    fecha_desde: Mapped[date | None] = mapped_column(Date, nullable=True)
    fecha_hasta: Mapped[date | None] = mapped_column(Date, nullable=True)
    estado: Mapped[str] = mapped_column(String(30), default="en_cola", index=True)
    codigo_error: Mapped[str | None] = mapped_column(String(30), nullable=True)  # captcha | credenciales | cambio_portal ...
    atendida: Mapped[bool] = mapped_column(Boolean, default=False)             # el usuario ya vio el aviso de intervención
    encontrados: Mapped[int] = mapped_column(Integer, default=0)
    descargados: Mapped[int] = mapped_column(Integer, default=0)               # comprobantes nuevos guardados
    duplicados: Mapped[int] = mapped_column(Integer, default=0)                # omitidos por clave de acceso repetida
    errores: Mapped[int] = mapped_column(Integer, default=0)
    intentos: Mapped[int] = mapped_column(Integer, default=0)
    mensaje: Mapped[str] = mapped_column(String(500), default="")              # NUNCA credenciales
    detalle_errores: Mapped[str] = mapped_column(Text, default="")             # una línea por error (máx. 50)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora, index=True)
    iniciado_en: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finalizado_en: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    contribuyente = relationship("Contribuyente")
    usuario = relationship("Usuario")


class ProgramacionSync(Base):
    """RF-SRI-08: sincronización periódica (diaria, semanal o mensual). Hora local del servidor."""
    __tablename__ = "programaciones_sync"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contribuyente_id: Mapped[int] = mapped_column(ForeignKey("contribuyentes.id"), index=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"))
    tipo_documento: Mapped[str] = mapped_column(String(20))
    frecuencia: Mapped[str] = mapped_column(String(10))                       # diaria | semanal | mensual
    hora: Mapped[str] = mapped_column(String(5), default="02:00")             # HH:MM
    dia_semana: Mapped[int | None] = mapped_column(Integer, nullable=True)    # 0 = lunes (semanal)
    dia_mes: Mapped[int | None] = mapped_column(Integer, nullable=True)       # 1..28 (mensual)
    activa: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    proxima_ejecucion: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    ultima_ejecucion: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ultimo_estado: Mapped[str | None] = mapped_column(String(30), nullable=True)
    pausada_motivo: Mapped[str | None] = mapped_column(String(200), nullable=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora)

    contribuyente = relationship("Contribuyente")


# ----------------------------------------------------------------------- registro manual (Fase 4)
class ImportacionExcel(Base):
    """Archivo Excel ya revisado que espera la confirmación del usuario. El contenido va cifrado y caduca."""
    __tablename__ = "importaciones_excel"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token: Mapped[str] = mapped_column(String(64), unique=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"))
    contribuyente_id: Mapped[int] = mapped_column(ForeignKey("contribuyentes.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(20))
    contenido_cifrado: Mapped[bytes] = mapped_column(LargeBinary)
    filas_validas: Mapped[str] = mapped_column(Text, default="")   # filas que se mostraron como válidas («2,3,7»)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora)
