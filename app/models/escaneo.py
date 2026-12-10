"""Facturas escaneadas (RF-OCR): cada archivo cargado y el historial de lo leído y corregido."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.mixins import BorradoLogico
from app.models.usuario import ahora

ESTADOS_ESCANEO = {"en_cola": "En cola", "procesando": "Procesando", "por_revisar": "Por revisar",
                   "validado": "Validado", "rechazado": "Rechazado", "duplicado": "Duplicado",
                   "descartado": "Descartado", "anulado": "Anulado", "error": "Error"}
EN_MARCHA = ("en_cola", "procesando")
EDITABLES = ("por_revisar", "error")              # se pueden corregir y validar
MOTORES = {"texto_pdf": "Texto del PDF (sin IA)", "ocr_local": "OCR local (sin IA)", "vision": "Visión IA (OpenAI)",
           "manual": "Sin lectura automática"}


class Escaneo(BorradoLogico, Base):
    """Un archivo cargado. Descartarlo es borrado lógico (RN-07): fila y archivo se conservan."""
    __tablename__ = "escaneos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contribuyente_id: Mapped[int] = mapped_column(ForeignKey("contribuyentes.id"), index=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"))
    lote: Mapped[str] = mapped_column(String(32), index=True)
    nombre_original: Mapped[str] = mapped_column(String(120), default="")     # solo para reconocerlo; nunca es ruta
    estado: Mapped[str] = mapped_column(String(12), default="en_cola", index=True)
    # Archivo CIFRADO con nombre aleatorio (RF-SEG-02). Vacío si se rechazó al cargar.
    archivo: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tipo: Mapped[str | None] = mapped_column(String(5), nullable=True)         # pdf | png | jpg
    tamano: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    paginas: Mapped[int] = mapped_column(Integer, default=0)
    # Lectura
    motor: Mapped[str | None] = mapped_column(String(12), nullable=True)
    confianza: Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)
    datos: Mapped[str] = mapped_column(Text, default="")                       # JSON: datos vigentes (editables)
    confianzas: Mapped[str] = mapped_column(Text, default="")                  # JSON: confianza por campo
    avisos: Mapped[str] = mapped_column(Text, default="")                      # JSON: lista de avisos
    motivo: Mapped[str] = mapped_column(String(500), default="")               # rechazo, error o duplicado
    operacion: Mapped[str] = mapped_column(String(10), default="compra")
    # Gasto de la visión (RF-IA-08) y consentimiento para enviar la imagen a OpenAI
    envio_ia_autorizado: Mapped[bool] = mapped_column(Boolean, default=False)
    llamadas_ia: Mapped[int] = mapped_column(Integer, default=0)
    costo_ia_usd: Mapped[Decimal] = mapped_column(Numeric(14, 8), default=0)
    # Resultado
    documento_id: Mapped[int | None] = mapped_column(ForeignKey("documentos.id"), nullable=True, index=True)
    duplicado_de_id: Mapped[int | None] = mapped_column(ForeignKey("documentos.id"), nullable=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora, onupdate=ahora)
    procesado_en: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    validado_en: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    validado_por: Mapped[int | None] = mapped_column(Integer, nullable=True)

    contribuyente = relationship("Contribuyente")
    documento = relationship("Documento", foreign_keys=[documento_id])
    duplicado_de = relationship("Documento", foreign_keys=[duplicado_de_id])


class EscaneoVersion(Base):
    """Auditoría de los datos (solo se agrega): lo que se extrajo y cada corrección posterior."""
    __tablename__ = "escaneo_versiones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    escaneo_id: Mapped[int] = mapped_column(ForeignKey("escaneos.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(12))                   # extraccion | correccion | validacion
    usuario_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    motor: Mapped[str | None] = mapped_column(String(12), nullable=True)
    datos: Mapped[str] = mapped_column(Text, default="")            # JSON completo en ese momento
    fecha: Mapped[datetime] = mapped_column(DateTime, default=ahora)
