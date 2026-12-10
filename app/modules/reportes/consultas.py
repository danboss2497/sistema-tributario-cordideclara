"""RF-REP-01..04 y 07. Todo se limita a los contribuyentes que el usuario puede ver; lo anulado o eliminado no
cuenta (RN-07) y las notas de crédito restan de su factura (RF-DOC-05 / RN-03)."""
from collections import Counter
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.contribuyente import Contribuyente
from app.models.documento import ESTADOS, ORIGENES, TIPOS_DOCUMENTO, Documento
from app.models.escaneo import ESTADOS_ESCANEO, Escaneo
from app.models.parametros import Categoria, ValorReferencia
from app.models.usuario import Usuario, ahora
from app.modules.documentos import totales
from app.modules.reportes.modelo import MESES, Filtros, Reporte, Seccion
from app.modules.usuarios import contribuyentes as svc_contrib
from app.security import roles

CERO = Decimal("0.00")
CENTAVO = Decimal("0.01")
SIN_CATEGORIA = totales.SIN_CATEGORIA
TIPOS_REPORTE = {
    "gastos": "Gastos por categoría",
    "referencia": "Comparación con valores de referencia",
    "retenciones_recibidas": "Retenciones de ventas recibidas",
    "ventas": "Ventas y retenciones de compra",
    "inconsistencias": "Inconsistencias",
}


# ------------------------------------------------------------------ filtros
def anios_con_datos(db: Session, usuario: Usuario) -> list[int]:
    """Años con documentos vigentes (por fecha de emisión o por periodo fiscal), del más reciente al más antiguo."""
    q = totales.vigentes_visibles(db, usuario).with_only_columns(Documento.fecha_emision, Documento.periodo_fiscal)
    anios = set()
    for fecha, periodo in db.execute(q.distinct()):
        anios.add(fecha.year)
        if periodo:
            anios.add(int(periodo[:4]))
    return sorted(anios, reverse=True)


def anio_por_defecto(db: Session, usuario: Usuario) -> int:
    """El más reciente con datos; sin datos, el actual."""
    return next(iter(anios_con_datos(db, usuario)), ahora().year)


def _entero(v: str) -> int | None:
    v = (v or "").strip()
    return int(v) if v.isascii() and v.isdigit() and len(v) < 10 else None


def leer_filtros(db: Session, usuario: Usuario, contribuyente: str = "", anio: str = "", mes: str = "",
                 origen: str = "") -> Filtros | None:
    """Lo inválido se ignora. None si se pidió un contribuyente que el usuario no puede ver.
    Año vacío = el más reciente con datos; «todos» = sin límite."""
    cid = _entero(contribuyente)
    if cid is not None and svc_contrib.obtener(db, usuario, cid) is None:
        return None
    a = None
    if anio != "todos":
        a = _entero(anio)
        if a is None or not 2000 <= a <= 2100:
            a = anio_por_defecto(db, usuario)
    m = _entero(mes)
    return Filtros(contribuyente_id=cid, anio=a, mes=m if a is not None and m and 1 <= m <= 12 else None,
                   origen=origen if origen in ORIGENES else "")


def _subtitulo(db: Session, usuario: Usuario, f: Filtros, periodo: str | None = None) -> str:
    quien = "Todos los contribuyentes"
    if f.contribuyente_id:
        c = svc_contrib.obtener(db, usuario, f.contribuyente_id)
        quien = f"{c.nombre} ({c.identificacion})"
    return f"{quien} · {periodo or f.periodo} · Origen: {ORIGENES.get(f.origen, 'Todos')}"


def _documentos(db: Session, usuario: Usuario, f: Filtros, *condiciones) -> list[Documento]:
    if f.contribuyente_id:
        condiciones += (Documento.contribuyente_id == f.contribuyente_id,)
    q = totales.vigentes_visibles(db, usuario, *condiciones).options(selectinload(Documento.items))
    return list(db.scalars(q.order_by(Documento.fecha_emision, Documento.id)))


def _suma(valores) -> Decimal:
    return sum(valores, CERO)


def _seccion(titulo: str, columnas, filas, **extra) -> Seccion:
    """Sección con fila de total: suma las columnas de dinero y las de enteros."""
    total = None
    if filas:
        total = [_suma(f[i] for f in filas) if tipo == "dinero" else
                 sum(f[i] for f in filas) if tipo == "entero" else None
                 for i, (_, tipo) in enumerate(columnas)]
        total[0] = "Total"
    return Seccion(titulo, columnas, filas, total, **extra)


# ------------------------------------------------------------------ gasto por categoría (RF-REP-01)
def categorias(db: Session) -> list[Categoria]:
    return list(db.scalars(select(Categoria).order_by(Categoria.orden, Categoria.id)))


def gastos_filtrados(db: Session, usuario: Usuario, f: Filtros):
    """(movimientos del periodo, notas de crédito sin factura del periodo)."""
    movimientos, sueltas = totales.movimientos_de_gasto(db, usuario, f.contribuyente_id)
    movimientos = [m for m in movimientos if f.fecha_en_periodo(m.factura.fecha_emision)
                   and (not f.origen or m.factura.origen == f.origen)]
    sueltas = [d for d in sueltas if f.fecha_en_periodo(d.fecha_emision) and (not f.origen or d.origen == f.origen)]
    return movimientos, sueltas


def sumar(movimientos, clave) -> dict:
    """{clave(movimiento): [base, IVA]}."""
    sumas: dict = {}
    for m in movimientos:
        s = sumas.setdefault(clave(m), [CERO, CERO])
        s[0] += m.base
        s[1] += m.iva
    return sumas


def gastos(db: Session, usuario: Usuario, f: Filtros) -> Reporte:
    movimientos, sueltas = gastos_filtrados(db, usuario, f)
    cats = categorias(db)
    nombres = {c.id: c.nombre for c in cats} | {None: SIN_CATEGORIA}
    posicion = {c.id: i for i, c in enumerate(cats)} | {None: len(cats)}
    r = Reporte("gastos", TIPOS_REPORTE["gastos"], _subtitulo(db, usuario, f))
    importes = [("Base imponible", "dinero"), ("IVA", "dinero"), ("Total", "dinero")]

    grupos: dict[tuple, list] = {}
    for m in movimientos:
        grupos.setdefault((m.factura.contribuyente.nombre, m.factura.contribuyente_id,
                           m.factura.fecha_emision.year), []).append(m)
    for (nombre, _, anio), suyos in sorted(grupos.items(), key=lambda x: (x[0][0], x[0][1], -x[0][2])):
        encabezado = f"{nombre} · {MESES[f.mes - 1]} {anio}" if f.mes else f"{nombre} · {anio}"
        por_cat = sumar(suyos, lambda m: m.categoria_id)
        # Las categorías activas salen siempre (aunque estén en cero); las demás, solo si tienen valores.
        claves = [c.id for c in cats if c.activa or c.id in por_cat] + ([None] if None in por_cat else [])
        filas = []
        for k in claves:
            base, iva = por_cat.get(k, (CERO, CERO))
            filas.append([nombres[k], base, iva, base + iva])
        r.secciones.append(_seccion(f"Por categoría — {encabezado}", [("Categoría", "texto"), *importes], filas))
        mensual = sumar(suyos, lambda m: (m.factura.fecha_emision.month, posicion[m.categoria_id], m.categoria_id))
        filas = [[MESES[mes - 1], nombres[cat], base, iva, base + iva]
                 for (mes, _, cat), (base, iva) in sorted(mensual.items(), key=lambda x: x[0][:2])]
        r.secciones.append(_seccion(f"Por mes — {encabezado}",
                                    [("Mes", "texto"), ("Categoría", "texto"), *importes], filas))

    detalle: dict[int, list] = {}
    for m in movimientos:
        detalle.setdefault(m.documento.id, []).append(m)
    columnas = [("Contribuyente", "texto"), ("Fecha", "texto"), ("Tipo", "texto"), ("Número", "texto"),
                ("Proveedor", "texto"), ("Categoría", "texto"), ("Origen", "texto"), *importes]
    filas, enlaces = [], []
    for suyos in sorted(detalle.values(), key=lambda x: (x[0].factura.contribuyente.nombre,
                                                         x[0].documento.fecha_emision, x[0].documento.id)):
        d = suyos[0].documento
        base, iva = _suma(m.base for m in suyos), _suma(m.iva for m in suyos)
        usadas = dict.fromkeys(nombres[m.categoria_id] for m in suyos)
        filas.append([d.contribuyente.nombre, d.fecha_emision.isoformat(), TIPOS_DOCUMENTO[d.tipo], d.numero,
                      d.emisor_razon_social, ", ".join(usadas), ORIGENES.get(d.origen, d.origen), base, iva,
                      base + iva])
        enlaces.append(f"/documentos/{d.id}")
    r.secciones.append(_seccion("Documentos incluidos", columnas, filas, enlaces=enlaces,
                                vacio="No hay facturas de compra con estos filtros."))

    r.notas.append("Facturas de compra menos sus notas de crédito. La nota de crédito resta en el mes y año de la "
                   "factura que modifica.")
    por_revisar = len({m.documento.id for m in movimientos if m.documento.estado == "requiere_revision"})
    if por_revisar:
        r.notas.append(f"Incluye {por_revisar} documento(s) con categoría que todavía requiere revisión.")
    if sueltas:
        r.notas.append(f"Notas de crédito sin su factura registrada (no restadas): {len(sueltas)}.")
    return r


# ------------------------------------------------------------------ valores de referencia (RF-REP-02 / RN-06)
def uso_de_referencia(db: Session, usuario: Usuario, f: Filtros) -> list[tuple[str, list[dict]]]:
    """[(contribuyente, filas por categoría)] del año de `f`, acumulado de enero al mes elegido (o todo el año)."""
    movimientos, _ = gastos_filtrados(db, usuario, Filtros(f.contribuyente_id, f.anio, None, f.origen))
    movimientos = [m for m in movimientos if f.mes is None or m.factura.fecha_emision.month <= f.mes]
    cats = categorias(db)
    valores = {v.categoria_id: v.monto for v in db.scalars(
        select(ValorReferencia).where(ValorReferencia.anio == f.anio))}
    contribs = {m.factura.contribuyente_id: m.factura.contribuyente.nombre for m in movimientos}
    if f.contribuyente_id:   # el elegido aparece aunque todavía no tenga gastos
        contribs[f.contribuyente_id] = svc_contrib.obtener(db, usuario, f.contribuyente_id).nombre
    sumas = sumar(movimientos, lambda m: (m.factura.contribuyente_id, m.categoria_id))

    salida = []
    for cid, nombre in sorted(contribs.items(), key=lambda x: (x[1], x[0])):
        claves = [(c.id, c.nombre) for c in cats if c.activa or (cid, c.id) in sumas or c.id in valores]
        if (cid, None) in sumas:
            claves.append((None, SIN_CATEGORIA))
        filas = []
        for cat_id, categoria in claves:
            gasto = _suma(sumas.get((cid, cat_id), []))
            referencia_ = valores.get(cat_id)
            pct = (gasto * 100 / referencia_).quantize(CENTAVO) if referencia_ else None
            if referencia_ is None:
                estado = "Sin valor configurado"
            else:
                estado = "Excedido" if gasto > referencia_ else "Dentro del valor"
            filas.append({"categoria": categoria, "gasto": gasto, "referencia": referencia_, "porcentaje": pct,
                          "disponible": None if referencia_ is None else referencia_ - gasto, "estado": estado})
        salida.append((nombre, filas))
    return salida


def referencia(db: Session, usuario: Usuario, f: Filtros) -> Reporte:
    if f.anio is None:       # los valores son anuales: hace falta un año
        f = Filtros(f.contribuyente_id, anio_por_defecto(db, usuario), None, f.origen)
    periodo = f"Acumulado enero – {MESES[f.mes - 1].lower()} {f.anio}" if f.mes else f"Año {f.anio}"
    r = Reporte("referencia", TIPOS_REPORTE["referencia"], _subtitulo(db, usuario, f, periodo))
    columnas = [("Categoría", "texto"), ("Gasto acumulado", "dinero"), ("Valor de referencia", "dinero"),
                ("% utilizado", "porcentaje"), ("Disponible", "dinero"), ("Situación", "texto")]
    for nombre, filas in uso_de_referencia(db, usuario, f):
        con = [x for x in filas if x["referencia"] is not None]
        total = None
        if con:
            gasto, ref = _suma(x["gasto"] for x in con), _suma(x["referencia"] for x in con)
            total = ["Total con valor", gasto, ref, (gasto * 100 / ref).quantize(CENTAVO) if ref else None,
                     ref - gasto, None]
        r.secciones.append(Seccion(f"{nombre} · {f.anio}", columnas, [list(x.values()) for x in filas], total))
    if not r.secciones:
        r.secciones.append(Seccion(f"Año {f.anio}", columnas, vacio="No hay gastos en este año."))
    if not db.scalar(select(ValorReferencia.id).where(ValorReferencia.anio == f.anio).limit(1)):
        r.notas.append(f"No hay valores de referencia para {f.anio}. El administrador los agrega en "
                       "Configuración → Parámetros.")
    r.notas.append("Gasto = base imponible + IVA de las facturas de compra menos sus notas de crédito.")
    return r


# ------------------------------------------------------------------ retenciones (RF-REP-03 y 04)
def _periodo_de(d: Documento) -> tuple[int, int]:
    """RN-05: el periodo fiscal indicado en el comprobante (si no lo trae, el de su fecha)."""
    if d.periodo_fiscal:
        return int(d.periodo_fiscal[:4]), int(d.periodo_fiscal[5:7])
    return d.fecha_emision.year, d.fecha_emision.month


def _retenciones(db: Session, usuario: Usuario, f: Filtros, operacion: str) -> list[Documento]:
    condiciones = (Documento.tipo == "retencion", Documento.operacion == operacion)
    if f.origen:
        condiciones += (Documento.origen == f.origen,)
    return [d for d in _documentos(db, usuario, f, *condiciones) if f.en_periodo(*_periodo_de(d))]


def _otra_parte(d: Documento, recibidas: bool) -> tuple[str, str]:
    """(RUC, nombre) de quien retuvo (recibidas) o del proveedor retenido (compras)."""
    if recibidas:
        return d.emisor_ruc, d.emisor_razon_social
    return d.receptor_identificacion or "—", d.receptor_nombre or "—"


def _impuesto(d: Documento, impuesto: str) -> Decimal:
    return _suma(i.valor_retenido or CERO for i in d.items if i.impuesto == impuesto)


def _secciones_retenciones(docs: list[Documento], recibidas: bool) -> list[Seccion]:
    parte = "Agente de retención" if recibidas else "Proveedor"
    importes = [("Comprobantes", "entero"), ("Renta", "dinero"), ("IVA", "dinero"), ("ISD", "dinero"),
                ("Total retenido", "dinero")]

    def agrupar(con_periodo: bool) -> list[list]:
        grupos: dict[tuple, list] = {}
        for d in docs:
            ruc, nombre = _otra_parte(d, recibidas)
            anio, mes = _periodo_de(d)
            clave = (d.contribuyente.nombre, d.contribuyente_id, f"{anio}-{mes:02d}" if con_periodo else "", ruc)
            grupos.setdefault(clave, [nombre, []])[1].append(d)
        return [[contrib, *([f"{periodo[5:]}/{periodo[:4]}"] if con_periodo else []), ruc, nombre, len(suyos),
                 *[_suma(_impuesto(d, i) for d in suyos) for i in ("renta", "iva", "isd")],
                 _suma(d.total for d in suyos)]
                for (contrib, _, periodo, ruc), (nombre, suyos) in sorted(grupos.items())]

    cabeza = [("Contribuyente", "texto")]
    quien = [("RUC / identificación", "texto"), (parte, "texto")]
    vacio = ("No hay retenciones recibidas con estos filtros." if recibidas
             else "No hay retenciones de compra con estos filtros.")
    sufijo = "" if recibidas else " (retenciones de compra)"
    secciones = [_seccion(f"Por periodo y {parte.lower()}{sufijo}",
                          [*cabeza, ("Periodo fiscal", "texto"), *quien, *importes], agrupar(True), vacio=vacio)]
    if recibidas:
        secciones.append(_seccion("Total por agente de retención", [*cabeza, *quien, *importes], agrupar(False),
                                  vacio=vacio))

    columnas = [*cabeza, ("Periodo fiscal", "texto"), ("Fecha", "texto"), ("Número", "texto"), (parte, "texto"),
                ("Impuesto", "texto"), ("Código", "texto"), ("%", "porcentaje"), ("Base", "dinero"),
                ("Valor retenido", "dinero"), ("Sustento", "texto"), ("Origen", "texto")]
    filas, enlaces = [], []
    for d in sorted(docs, key=lambda x: (x.contribuyente.nombre, _periodo_de(x), x.fecha_emision, x.id)):
        anio, mes = _periodo_de(d)
        for i in d.items:
            filas.append([d.contribuyente.nombre, f"{mes:02d}/{anio}", d.fecha_emision.isoformat(), d.numero,
                          _otra_parte(d, recibidas)[1],
                          {"renta": "Renta", "iva": "IVA", "isd": "ISD"}.get(i.impuesto, "—"),
                          i.codigo_retencion or "—", i.porcentaje_retenido, i.base_imponible,
                          i.valor_retenido or CERO, i.doc_sustento_numero or "—", ORIGENES.get(d.origen, d.origen)])
            enlaces.append(f"/documentos/{d.id}")
    detalle = _seccion(f"Detalle{sufijo}", columnas, filas, enlaces=enlaces, vacio=vacio)
    if detalle.total:
        detalle.total[8] = None   # la base no se suma: renta e IVA de un comprobante tienen bases distintas
    return [*secciones, detalle]


def retenciones_recibidas(db: Session, usuario: Usuario, f: Filtros) -> Reporte:
    r = Reporte("retenciones_recibidas", TIPOS_REPORTE["retenciones_recibidas"], _subtitulo(db, usuario, f))
    r.secciones = _secciones_retenciones(_retenciones(db, usuario, f, "venta"), recibidas=True)
    r.notas.append("Cada retención cuenta en el periodo fiscal indicado en su comprobante.")
    return r


# ------------------------------------------------------------------ ventas (RF-REP-04)
def ventas(db: Session, usuario: Usuario, f: Filtros) -> Reporte:
    docs = _documentos(db, usuario, f, Documento.operacion == "venta", Documento.tipo.in_(("factura", "nota_credito")))
    facturas = {d.id: d for d in docs if d.tipo == "factura"}
    notas: dict[int, list[Documento]] = {}
    sueltas = []
    for d in docs:
        if d.tipo != "nota_credito":
            continue
        factura = facturas.get(d.factura_relacionada_id)
        if factura is None or factura.contribuyente_id != d.contribuyente_id:
            sueltas.append(d)
        else:
            notas.setdefault(factura.id, []).append(d)
    elegidas = sorted((d for d in facturas.values() if f.fecha_en_periodo(d.fecha_emision)
                       and (not f.origen or d.origen == f.origen)),
                      key=lambda d: (d.contribuyente.nombre, d.fecha_emision, d.id))
    sueltas = [d for d in sueltas if f.fecha_en_periodo(d.fecha_emision) and (not f.origen or d.origen == f.origen)]

    detalle, enlaces = [], []
    meses: dict[tuple, list] = {}
    for d in elegidas:
        suyas = notas.get(d.id, [])
        nc_base, nc_iva = _suma(n.base_imponible for n in suyas), _suma(n.iva for n in suyas)
        nc = _suma(n.total for n in suyas)
        detalle.append([d.contribuyente.nombre, d.fecha_emision.isoformat(), d.numero, d.contraparte,
                        ORIGENES.get(d.origen, d.origen), d.base_imponible, d.iva, d.total, nc, d.total - nc])
        enlaces.append(f"/documentos/{d.id}")
        fila = meses.setdefault((d.contribuyente.nombre, d.contribuyente_id, d.fecha_emision.year,
                                 d.fecha_emision.month), [0, CERO, CERO, CERO, CERO, CERO])
        for i, valor in enumerate((1, d.base_imponible - nc_base, d.iva - nc_iva, d.total, nc, d.total - nc)):
            fila[i] += valor

    r = Reporte("ventas", TIPOS_REPORTE["ventas"], _subtitulo(db, usuario, f))
    r.secciones.append(_seccion(
        "Ventas por mes",
        [("Contribuyente", "texto"), ("Mes", "texto"), ("Facturas", "entero"), ("Base neta", "dinero"),
         ("IVA neto", "dinero"), ("Facturado", "dinero"), ("Notas de crédito", "dinero"), ("Venta neta", "dinero")],
        [[nombre, f"{MESES[mes - 1]} {anio}", *valores] for (nombre, _, anio, mes), valores in sorted(meses.items())],
        vacio="No hay ventas con estos filtros."))
    r.secciones.append(_seccion(
        "Detalle de ventas",
        [("Contribuyente", "texto"), ("Fecha", "texto"), ("Número", "texto"), ("Cliente", "texto"),
         ("Origen", "texto"), ("Base imponible", "dinero"), ("IVA", "dinero"), ("Total", "dinero"),
         ("Notas de crédito", "dinero"), ("Neto", "dinero")],
        detalle, enlaces=enlaces, vacio="No hay ventas con estos filtros."))
    r.secciones += _secciones_retenciones(_retenciones(db, usuario, f, "compra"), recibidas=False)
    r.notas.append("Venta neta = facturas de venta menos sus notas de crédito (que restan en el mes de la factura). "
                   "Las retenciones de compra cuentan en su periodo fiscal.")
    if sueltas:
        r.notas.append(f"Notas de crédito de venta sin su factura registrada (no restadas): {len(sueltas)}.")
    return r


# ------------------------------------------------------------------ inconsistencias (RF-REP-07)
def _emisor_normalizado(ruc: str) -> str:
    """Una cédula y su RUC (…001) son el mismo emisor."""
    return ruc[:10] if len(ruc) == 13 and ruc.endswith("001") else ruc


def _descuadres(d: Documento, en_notas: Decimal) -> list[tuple[str, Decimal]]:
    """[(qué no cuadra, diferencia)] de un documento. Tolerancia de 1 centavo (más el redondeo por línea)."""
    problemas = []
    if d.tipo == "retencion":
        suma = _suma(i.valor_retenido or CERO for i in d.items)
        if abs(d.total - suma) > CENTAVO:
            problemas.append(("El total retenido no es la suma de sus líneas", d.total - suma))
        return problemas
    diferencia = d.total - d.base_imponible - d.iva - d.ice - d.propina
    if abs(diferencia) > CENTAVO:
        problemas.append(("Base + IVA (más ICE y propina) no es igual al total",
                          diferencia))
    if d.items:
        tolerancia = CENTAVO + Decimal("0.005") * len(d.items)
        for que, de_lineas, del_documento in (("la base", _suma(i.base_imponible for i in d.items), d.base_imponible),
                                              ("el IVA", _suma(i.iva_valor for i in d.items), d.iva)):
            if abs(del_documento - de_lineas) > tolerancia:
                problemas.append((f"Las líneas no suman {que} del documento", del_documento - de_lineas))
    if d.tipo == "factura" and en_notas - d.total > CENTAVO:
        problemas.append(("Las notas de crédito superan el total de la factura", en_notas - d.total))
    return problemas


def inconsistencias(db: Session, usuario: Usuario, f: Filtros) -> Reporte:
    todos = _documentos(db, usuario, f)
    elegidos = [d for d in todos if f.fecha_en_periodo(d.fecha_emision) and (not f.origen or d.origen == f.origen)]
    por_id = {d.id: d for d in todos}
    en_notas: dict[int, Decimal] = {}
    for d in todos:
        if d.tipo == "nota_credito" and d.factura_relacionada_id in por_id:
            en_notas[d.factura_relacionada_id] = en_notas.get(d.factura_relacionada_id, CERO) + d.total

    def clave(d: Documento) -> tuple:
        return d.contribuyente_id, d.tipo, d.operacion, _emisor_normalizado(d.emisor_ruc), d.numero

    def cabeza(d: Documento) -> list:
        return [d.contribuyente.nombre, d.fecha_emision.isoformat(), TIPOS_DOCUMENTO[d.tipo], d.numero]

    repetidos = {k for k, n in Counter(map(clave, todos)).items() if n > 1}
    repetidos &= {clave(d) for d in elegidos}

    pendientes, enlaces_p, descuadres, enlaces_d = [], [], [], []
    for d in elegidos:
        es_gasto = d.operacion == "compra" and d.tipo != "retencion"
        if d.estado == "requiere_revision" or (es_gasto and d.estado == "pendiente_clasificacion"):
            pendientes.append([*cabeza(d), d.contraparte, ORIGENES.get(d.origen, d.origen), d.total,
                               ESTADOS[d.estado]])
            enlaces_p.append(f"/documentos/{d.id}")
        problemas = _descuadres(d, en_notas.get(d.id, CERO))
        if d.tipo == "nota_credito":
            factura = por_id.get(d.factura_relacionada_id)
            if factura is None or factura.contribuyente_id != d.contribuyente_id:
                problemas.append(("Nota de crédito sin su factura registrada (no se resta)", None))
        for problema, diferencia in problemas:
            descuadres.append([*cabeza(d), ORIGENES.get(d.origen, d.origen), d.total, diferencia, problema])
            enlaces_d.append(f"/documentos/{d.id}")

    duplicados = sorted((d for d in todos if clave(d) in repetidos),
                        key=lambda d: (d.contribuyente.nombre, d.numero, d.fecha_emision, d.id))
    base = [("Contribuyente", "texto"), ("Fecha", "texto"), ("Tipo", "texto"), ("Número", "texto")]
    r = Reporte("inconsistencias", TIPOS_REPORTE["inconsistencias"], _subtitulo(db, usuario, f))
    r.secciones = [
        Seccion("Documentos pendientes de revisión",
                [*base, ("Proveedor / cliente", "texto"), ("Origen", "texto"), ("Total", "dinero"),
                 ("Motivo", "texto")], pendientes, enlaces=enlaces_p, vacio="No hay documentos pendientes."),
        Seccion("Posibles duplicados",
                [*base, ("RUC emisor", "texto"), ("Origen", "texto"), ("Total", "dinero")],
                [[*cabeza(d), d.emisor_ruc, ORIGENES.get(d.origen, d.origen), d.total] for d in duplicados],
                enlaces=[f"/documentos/{d.id}" for d in duplicados],
                vacio="No hay documentos repetidos (mismo tipo, emisor y número)."),
        Seccion("Totales que no cuadran",
                [*base, ("Origen", "texto"), ("Total", "dinero"), ("Diferencia", "dinero"), ("Problema", "texto")],
                descuadres, enlaces=enlaces_d, vacio="Todos los totales cuadran."),
    ]
    # Las facturas escaneadas son de quien las gestiona: el rol «contribuyente» no las ve.
    if roles.puede_modificar(usuario.rol) and f.origen in ("", "escaneado"):
        r.secciones.append(_escaneos_pendientes(db, usuario, f))
    r.notas.append("Los duplicados exactos se rechazan al registrar; aquí salen los que repiten tipo, emisor y "
                   "número con otra fecha o clave de acceso.")
    return r


def _escaneos_pendientes(db: Session, usuario: Usuario, f: Filtros) -> Seccion:
    ids = svc_contrib.visibles(db, usuario).with_only_columns(Contribuyente.id)
    q = select(Escaneo).where(Escaneo.contribuyente_id.in_(ids), Escaneo.eliminado_en.is_(None),
                              Escaneo.estado.in_(("por_revisar", "error", "duplicado")))
    if f.contribuyente_id:
        q = q.where(Escaneo.contribuyente_id == f.contribuyente_id)
    escaneos = list(db.scalars(q.options(selectinload(Escaneo.contribuyente)).order_by(Escaneo.id)))
    return Seccion("Facturas escaneadas sin registrar (de cualquier fecha)",
                   [("Contribuyente", "texto"), ("Subido", "texto"), ("Archivo", "texto"), ("Estado", "texto"),
                    ("Motivo", "texto")],
                   [[e.contribuyente.nombre, e.creado_en.date().isoformat(), e.nombre_original,
                     ESTADOS_ESCANEO.get(e.estado, e.estado), e.motivo or "—"] for e in escaneos],
                   enlaces=[f"/facturas-escaneadas/{e.id}" for e in escaneos],
                   vacio="No hay escaneos pendientes.")


GENERADORES = {"gastos": gastos, "referencia": referencia, "retenciones_recibidas": retenciones_recibidas,
               "ventas": ventas, "inconsistencias": inconsistencias}


def generar(db: Session, usuario: Usuario, tipo: str, f: Filtros) -> Reporte:
    return GENERADORES[tipo](db, usuario, f)
