"""RF-USR-06: categorías, porcentajes de IVA y valores de referencia anuales (los edita el administrador)."""
import re
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.parametros import Categoria, PorcentajeIVA, ValorReferencia

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def categorias(db: Session, solo_activas: bool = False) -> list[Categoria]:
    q = select(Categoria).order_by(Categoria.orden, Categoria.id)
    if solo_activas:
        q = q.where(Categoria.activa.is_(True))
    return list(db.scalars(q))


def porcentajes_iva(db: Session) -> list[PorcentajeIVA]:
    return list(db.scalars(select(PorcentajeIVA).order_by(PorcentajeIVA.porcentaje)))


def iva_predeterminado(db: Session) -> PorcentajeIVA | None:
    return db.scalar(select(PorcentajeIVA).where(PorcentajeIVA.predeterminado.is_(True)))


def valores_referencia(db: Session) -> list[ValorReferencia]:
    return list(db.scalars(select(ValorReferencia).order_by(ValorReferencia.anio.desc(), ValorReferencia.categoria_id)))


# ---------------------------------------------------------------- validaciones
def validar_nombre_categoria(nombre: str) -> tuple[str, str | None]:
    n = re.sub(r"\s+", " ", (nombre or "").strip())
    if not (2 <= len(n) <= 60) or _CONTROL.search(n):
        return n, "El nombre de la categoría debe tener entre 2 y 60 caracteres."
    return n, None


def _decimal(texto: str) -> Decimal | None:
    try:
        v = Decimal((texto or "").strip().replace(",", "."))
    except InvalidOperation:
        return None
    return v if v.is_finite() else None


def validar_porcentaje(texto: str) -> tuple[Decimal | None, str | None]:
    v = _decimal(texto)
    if v is None or v < 0 or v > 100 or v != v.quantize(Decimal("0.01")):
        return None, "Ingrese un porcentaje entre 0 y 100 (máximo 2 decimales)."
    return v.quantize(Decimal("0.01")), None


def validar_anio(texto: str) -> tuple[int | None, str | None]:
    t = (texto or "").strip()
    if not t.isascii() or not t.isdigit() or not (2000 <= int(t) <= 2100):
        return None, "Ingrese un año entre 2000 y 2100."
    return int(t), None


def validar_monto(texto: str) -> tuple[Decimal | None, str | None]:
    v = _decimal(texto)
    if v is None or v < 0 or v > Decimal("999999999.99") or v != v.quantize(Decimal("0.01")):
        return None, "Ingrese un monto válido, mayor o igual a 0 y con máximo 2 decimales."
    return v.quantize(Decimal("0.01")), None
