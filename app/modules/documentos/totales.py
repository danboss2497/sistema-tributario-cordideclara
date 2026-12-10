"""Totales: gasto por categoría (RF-DOC-05), ventas y retenciones registradas, y total neto de una factura
(RN-03). Lo anulado o eliminado no cuenta (RN-07).

Gasto por categoría:
- Se suman las facturas de compra repartidas según la categoría de sus líneas.
- Cada nota de crédito resta del año de la factura que modifica: con sus propias categorías si ya está clasificada,
  o en la misma proporción que la factura si todavía no lo está.
- Una nota de crédito sin factura registrada no se resta (no hay de qué) y se informa aparte.
"""
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.contribuyente import Contribuyente
from app.models.documento import Documento
from app.models.parametros import Categoria
from app.models.usuario import Usuario
from app.modules.ia import servicio as ia
from app.modules.usuarios import contribuyentes as svc_contrib

SIN_CATEGORIA = "Sin clasificar"
CERO = Decimal("0.00")


@dataclass
class Grupo:
    contribuyente: str
    anio: int
    filas: list[tuple[str, Decimal, Decimal, Decimal]] = field(default_factory=list)  # categoría, base, IVA, suma
    base: Decimal = CERO
    iva: Decimal = CERO


def _de_la_nota(nota: Documento, factura: Documento) -> list[tuple[int | None, Decimal, Decimal]]:
    """Cuánto resta la nota en cada categoría."""
    if nota.categoria_id is not None:
        return ia.distribucion(nota)
    reparto = ia.distribucion(factura)
    pesos_base = [max(CERO, base) for _, base, _ in reparto]
    pesos_iva = [max(CERO, iva) for _, _, iva in reparto]
    bases = ia.repartir(nota.base_imponible, pesos_base)
    ivas = ia.repartir(nota.iva, pesos_iva if sum(pesos_iva) > 0 else pesos_base)
    return [(cat, base, iva) for (cat, _, _), base, iva in zip(reparto, bases, ivas)]


# ------------------------------------------------------------------ total neto de una factura (RN-03)
def _notas_de(columna, factura_id: int, excluir_id: int | None):
    q = select(columna).where(Documento.factura_relacionada_id == factura_id, Documento.tipo == "nota_credito",
                              *Documento.vigentes())
    return q.where(Documento.id != excluir_id) if excluir_id else q


def notas_vigentes(db: Session, factura_id: int, excluir_id: int | None = None) -> int:
    return db.scalar(_notas_de(func.count(), factura_id, excluir_id)) or 0


def total_en_notas(db: Session, factura_id: int, excluir_id: int | None = None) -> Decimal:
    """Suma de las notas de crédito vigentes ligadas a la factura."""
    return sum(db.scalars(_notas_de(Documento.total, factura_id, excluir_id)), CERO)


def total_neto(db: Session, factura: Documento) -> Decimal:
    """Total de la factura menos sus notas de crédito (para reportes y consolidados)."""
    return factura.total - total_en_notas(db, factura.id)


# ------------------------------------------------------------------ ventas y retenciones de compra
@dataclass
class FilaVentas:
    contribuyente: str
    anio: int
    origen: str
    facturas: int = 0
    facturado: Decimal = CERO
    notas_credito: Decimal = CERO

    @property
    def neto(self) -> Decimal:
        return self.facturado - self.notas_credito


@dataclass
class FilaRetenciones:
    contribuyente: str
    periodo: str          # MM/AAAA, el del comprobante (RN-05)
    origen: str
    comprobantes: int = 0
    renta: Decimal = CERO
    iva: Decimal = CERO
    total: Decimal = CERO


def vigentes_visibles(db: Session, usuario: Usuario, *condiciones):
    ids = svc_contrib.visibles(db, usuario).with_only_columns(Contribuyente.id)
    return select(Documento).where(*Documento.vigentes(), Documento.contribuyente_id.in_(ids), *condiciones).options(
        selectinload(Documento.contribuyente))


def _de(contribuyente_id: int | None) -> tuple:
    return (Documento.contribuyente_id == contribuyente_id,) if contribuyente_id else ()


def ventas_registradas(db: Session, usuario: Usuario, origen: str = "",
                       contribuyente_id: int | None = None) -> tuple[list[FilaVentas], int]:
    """(ventas por contribuyente, año y origen de la factura; notas de crédito de venta sin factura registrada)."""
    docs = {d.id: d for d in db.scalars(vigentes_visibles(
        db, usuario, Documento.operacion == "venta", Documento.tipo.in_(("factura", "nota_credito")),
        *_de(contribuyente_id)))}
    filas: dict[tuple, FilaVentas] = {}
    sueltas = 0
    for d in docs.values():
        factura = d if d.tipo == "factura" else docs.get(d.factura_relacionada_id)
        if factura is None or factura.contribuyente_id != d.contribuyente_id:
            sueltas += 1
            continue
        if origen and factura.origen != origen:
            continue
        nombre, anio = factura.contribuyente.nombre, factura.fecha_emision.year
        fila = filas.setdefault((nombre, factura.contribuyente_id, -anio, factura.origen),
                                FilaVentas(nombre, anio, factura.origen))
        if d.tipo == "factura":
            fila.facturas += 1
            fila.facturado += d.total
        else:
            fila.notas_credito += d.total
    return [filas[k] for k in sorted(filas)], sueltas


def retenciones_de_compra(db: Session, usuario: Usuario, origen: str = "",
                          contribuyente_id: int | None = None) -> list[FilaRetenciones]:
    """Retenciones practicadas a proveedores, por contribuyente, periodo fiscal del comprobante y origen."""
    condiciones = [Documento.operacion == "compra", Documento.tipo == "retencion", *_de(contribuyente_id)]
    if origen:
        condiciones.append(Documento.origen == origen)
    filas: dict[tuple, FilaRetenciones] = {}
    for d in db.scalars(vigentes_visibles(db, usuario, *condiciones).options(selectinload(Documento.items))):
        periodo = d.periodo_fiscal or f"{d.fecha_emision:%Y-%m}"
        nombre = d.contribuyente.nombre
        fila = filas.setdefault((nombre, d.contribuyente_id, periodo, d.origen),
                                FilaRetenciones(nombre, f"{periodo[5:]}/{periodo[:4]}", d.origen))
        fila.comprobantes += 1
        fila.total += d.total
        fila.renta += sum((it.valor_retenido or CERO for it in d.items if it.impuesto == "renta"), CERO)
        fila.iva += sum((it.valor_retenido or CERO for it in d.items if it.impuesto == "iva"), CERO)
    return [filas[k] for k in sorted(filas)]


# ------------------------------------------------------------------ gasto por categoría
@dataclass
class Movimiento:
    """Lo que un documento suma (factura) o resta (nota de crédito) en una categoría.
    El periodo y el origen que cuentan son los de la factura."""
    factura: Documento
    documento: Documento
    categoria_id: int | None
    base: Decimal            # con signo
    iva: Decimal


def movimientos_de_gasto(db: Session, usuario: Usuario,
                         contribuyente_id: int | None = None) -> tuple[list[Movimiento], list[Documento]]:
    """RF-DOC-05 / RN-03: (movimientos de las facturas de compra y sus notas de crédito; notas sin factura)."""
    docs = {d.id: d for d in db.scalars(vigentes_visibles(
        db, usuario, Documento.operacion == "compra", Documento.tipo.in_(("factura", "nota_credito")),
        *_de(contribuyente_id)).options(selectinload(Documento.items)).order_by(Documento.fecha_emision, Documento.id))}
    movimientos: list[Movimiento] = []
    sueltas: list[Documento] = []
    for d in docs.values():
        if d.tipo == "factura":
            factura, signo, reparto = d, 1, ia.distribucion(d)
        else:
            factura = docs.get(d.factura_relacionada_id)
            if factura is None or factura.contribuyente_id != d.contribuyente_id:
                sueltas.append(d)
                continue
            signo, reparto = -1, _de_la_nota(d, factura)
        movimientos += [Movimiento(factura, d, cat, signo * base, signo * iva) for cat, base, iva in reparto]
    return movimientos, sueltas


def gasto_por_categoria(db: Session, usuario: Usuario, origen: str = "",
                        contribuyente_id: int | None = None) -> tuple[list[Grupo], int]:
    """(un grupo por contribuyente y año, notas de crédito sin factura registrada). Solo lo que el usuario puede ver."""
    movimientos, sueltas = movimientos_de_gasto(db, usuario, contribuyente_id)
    sumas: dict[tuple[int, int], dict[int | None, list[Decimal]]] = {}
    nombres_contrib: dict[int, str] = {}
    for m in movimientos:
        if origen and m.factura.origen != origen:
            continue
        clave = (m.factura.contribuyente_id, m.factura.fecha_emision.year)
        nombres_contrib[m.factura.contribuyente_id] = m.factura.contribuyente.nombre
        s = sumas.setdefault(clave, {}).setdefault(m.categoria_id, [CERO, CERO])
        s[0] += m.base
        s[1] += m.iva

    categorias = list(db.scalars(select(Categoria).order_by(Categoria.orden, Categoria.id)))
    grupos: list[Grupo] = []
    for (contrib, anio), por_categoria in sorted(sumas.items(), key=lambda x: (nombres_contrib[x[0][0]], -x[0][1])):
        g = Grupo(nombres_contrib[contrib], anio)
        for cat_id, nombre in [(c.id, c.nombre) for c in categorias] + [(None, SIN_CATEGORIA)]:
            if cat_id in por_categoria:
                base, iva = por_categoria[cat_id]
                g.filas.append((nombre, base, iva, base + iva))
                g.base += base
                g.iva += iva
        grupos.append(g)
    return grupos, len(sueltas)
