"""RF-USR-06: parámetros editables por el administrador."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.usuario import ahora


class Categoria(Base):
    __tablename__ = "categorias"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nombre: Mapped[str] = mapped_column(String(60), unique=True)
    activa: Mapped[bool] = mapped_column(Boolean, default=True)  # no se borran: se desactivan (RN-07)
    orden: Mapped[int] = mapped_column(Integer, default=0)


class PorcentajeIVA(Base):
    __tablename__ = "porcentajes_iva"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    porcentaje: Mapped[Decimal] = mapped_column(Numeric(5, 2), unique=True)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    predeterminado: Mapped[bool] = mapped_column(Boolean, default=False)


class ValorReferencia(Base):
    """Valor de referencia anual de gastos personales por categoría (RN-06: cambia cada año)."""
    __tablename__ = "valores_referencia"
    __table_args__ = (UniqueConstraint("anio", "categoria_id", name="uq_valor_ref_anio_categoria"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    anio: Mapped[int] = mapped_column(Integer, index=True)
    categoria_id: Mapped[int] = mapped_column(ForeignKey("categorias.id"))
    monto: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora, onupdate=ahora)

    categoria: Mapped[Categoria] = relationship()
