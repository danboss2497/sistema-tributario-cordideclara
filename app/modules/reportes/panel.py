"""RF-REP-06: datos de los gráficos del Panel (barras en HTML/CSS, sin librerías externas)."""
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.contribuyente import Contribuyente
from app.models.documento import Documento, Sincronizacion
from app.models.usuario import Usuario
from app.modules.documentos import totales
from app.modules.reportes import consultas
from app.modules.reportes.modelo import MESES, Filtros
from app.modules.usuarios import contribuyentes as svc_contrib

CERO = Decimal("0.00")


def _porcentaje_de(valor: Decimal, maximo: Decimal) -> float:
    """Largo de la barra (0 a 100). Un valor negativo no se dibuja (se ve en el número)."""
    return round(float(max(valor, CERO) * 100 / maximo), 1) if maximo > 0 else 0


def datos(db: Session, usuario: Usuario, f: Filtros) -> dict:
    """`f` trae año (obligatorio), contribuyente y origen."""
    movimientos, _ = consultas.gastos_filtrados(db, usuario, f)
    total = sum((m.base + m.iva for m in movimientos), CERO)

    nombres = {c.id: c.nombre for c in consultas.categorias(db)} | {None: totales.SIN_CATEGORIA}
    por_cat = {k: base + iva for k, (base, iva) in consultas.sumar(movimientos, lambda m: m.categoria_id).items()}
    maximo = max(por_cat.values(), default=CERO)
    categorias = [{"nombre": nombres[k], "valor": por_cat[k], "ancho": _porcentaje_de(por_cat[k], maximo),
                   "parte": _porcentaje_de(por_cat[k], total)}
                  for k in nombres if k in por_cat]
    categorias.sort(key=lambda x: x["valor"], reverse=True)

    por_mes = {k: base + iva for k, (base, iva) in
               consultas.sumar(movimientos, lambda m: m.factura.fecha_emision.month).items()}
    maximo = max(por_mes.values(), default=CERO)
    meses = [{"corto": nombre[:3], "nombre": nombre, "valor": por_mes.get(n, CERO),
              "alto": _porcentaje_de(por_mes.get(n, CERO), maximo)} for n, nombre in enumerate(MESES, 1)]

    # Solo las categorías con valor de referencia configurado; si hay muchos contribuyentes, se ve en el reporte.
    uso = [(nombre, [x for x in filas if x["referencia"] is not None])
           for nombre, filas in consultas.uso_de_referencia(db, usuario, f)]
    uso = [(nombre, filas) for nombre, filas in uso if filas]

    condiciones = [Documento.fecha_emision >= date(f.anio, 1, 1), Documento.fecha_emision <= date(f.anio, 12, 31)]
    ids = svc_contrib.visibles(db, usuario).with_only_columns(Contribuyente.id)
    filtro_sync = [Sincronizacion.contribuyente_id.in_(ids)]
    if f.contribuyente_id:
        condiciones.append(Documento.contribuyente_id == f.contribuyente_id)
        filtro_sync.append(Sincronizacion.contribuyente_id == f.contribuyente_id)
    if f.origen:
        condiciones.append(Documento.origen == f.origen)
    documentos = db.scalar(select(func.count()).select_from(
        totales.vigentes_visibles(db, usuario, *condiciones).subquery())) or 0
    ultima = db.scalar(select(func.max(Sincronizacion.creado_en)).where(*filtro_sync))

    return {"anio": f.anio, "documentos_anio": documentos, "gasto_anio": total, "ultima_sincronizacion": ultima,
            "categorias": categorias, "meses": meses, "uso": uso[:5], "uso_omitidos": max(0, len(uso) - 5)}
