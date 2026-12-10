"""RF-REG-04: convierte los datos crudos de un comprobante (formulario o Excel) en un `Comprobante` coherente.

Los nombres de campo son los mismos en el formulario, en las columnas de Excel y en los mensajes de error.
"""
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from app.modules.ia.servicio import repartir
from app.modules.registro import validaciones as v

TIPOS_REGISTRO = {"factura": "Factura", "nota_credito": "Nota de crédito de venta", "retencion": "Retención de compra"}
OPERACIONES = {"venta": "Venta", "compra": "Compra"}
CAMPOS_CABECERA = {
    "factura": ("operacion", "tipo_identificacion", "identificacion", "nombre", "fecha", "numero", "clave_acceso",
                "iva", "total", "ice", "propina", "emisor_actividad"),
    "nota_credito": ("fecha", "numero", "clave_acceso", "motivo", "iva", "total"),
    "retencion": ("tipo_identificacion", "identificacion", "nombre", "fecha", "numero", "periodo_fiscal",
                  "clave_acceso"),
}
_LINEA_DE_VENTA = ("descripcion", "cantidad", "base_imponible", "tarifa_iva")
CAMPOS_LINEA = {
    "factura": _LINEA_DE_VENTA,
    "nota_credito": _LINEA_DE_VENTA,
    "retencion": ("impuesto", "codigo", "porcentaje", "base_imponible", "valor_retenido", "sustento_numero",
                  "sustento_fecha"),
}
IMPUESTOS = {"renta": "Renta", "iva": "IVA"}
MAX_LINEAS = 100
TOLERANCIA = v.CENTAVO


@dataclass(frozen=True)
class ErrorCampo:
    campo: str
    mensaje: str
    linea: int | None = None     # posición de la línea (0, 1, 2…); None = dato de la cabecera


class DatosInvalidos(ValueError):
    def __init__(self, errores: list[ErrorCampo]):
        super().__init__("; ".join(f"{e.campo}: {e.mensaje}" for e in errores))
        self.errores = errores


def invalido(campo: str, mensaje: str) -> DatosInvalidos:
    return DatosInvalidos([ErrorCampo(campo, mensaje)])


@dataclass
class Comprobante:
    tipo: str
    numero: str = ""
    fecha: date | None = None
    clave: str | None = None
    operacion: str = "venta"
    tipo_id: str | None = None
    identificacion: str | None = None
    nombre: str | None = None
    base: Decimal = Decimal("0.00")
    iva: Decimal = Decimal("0.00")
    total: Decimal = Decimal("0.00")
    ice: Decimal = Decimal("0.00")
    propina: Decimal = Decimal("0.00")
    actividad: str | None = None
    periodo_fiscal: str | None = None
    motivo: str | None = None
    items: list[dict] = field(default_factory=list)   # argumentos de DocumentoItem


class Lector:
    """Aplica validadores y junta TODOS los errores, para mostrarlos de una vez."""
    def __init__(self):
        self.errores: list[ErrorCampo] = []

    def leer(self, campo: str, funcion: Callable, *args, linea: int | None = None, **kwargs):
        try:
            return funcion(*args, **kwargs)
        except v.ValorInvalido as e:
            self.errores.append(ErrorCampo(campo, str(e), linea))
            return None

    def error(self, campo: str, mensaje: str, linea: int | None = None) -> None:
        self.errores.append(ErrorCampo(campo, mensaje, linea))


def lineas_con_datos(lineas: list[Mapping]) -> list[Mapping]:
    """Las filas del formulario que se dejaron en blanco no cuentan (las listas desplegables no cuentan)."""
    return [x for x in lineas if any(str("" if valor is None else valor).strip()
                                     for clave, valor in x.items() if clave not in ("tarifa_iva", "impuesto"))]


# ------------------------------------------------------------------ partes comunes
def _cabecera(lector: Lector, c: Comprobante, datos: Mapping, hoy: date) -> None:
    c.numero = lector.leer("numero", v.numero_comprobante, datos.get("numero")) or ""
    c.fecha = lector.leer("fecha", v.fecha, datos.get("fecha"), hoy)
    c.clave = lector.leer("clave_acceso", v.clave_acceso, datos.get("clave_acceso"))


def _contraparte(lector: Lector, c: Comprobante, datos: Mapping, permitidos: tuple[str, ...]) -> None:
    leido = lector.leer("identificacion", v.identificacion, datos.get("tipo_identificacion"),
                        datos.get("identificacion"), permitidos)
    if leido is None:
        return
    c.tipo_id, c.identificacion = leido
    nombre = datos.get("nombre")
    if c.tipo_id == "consumidor_final" and not v.texto_seguro(nombre):
        nombre = "CONSUMIDOR FINAL"
    c.nombre = lector.leer("nombre", v.texto, nombre, minimo=3, maximo=300)


def _tarifa(lector: Lector, i: int, valor: object, tarifas: set[Decimal]) -> Decimal | None:
    if isinstance(valor, str):
        valor = valor.replace("%", "")
    tarifa = lector.leer("tarifa_iva", v.dinero, valor, linea=i)
    if tarifa is None or tarifa in tarifas:
        return tarifa
    validas = ", ".join(f"{t.normalize():f} %" for t in sorted(tarifas)) or "ninguna"
    lector.error("tarifa_iva", f"Tarifa no configurada en Parámetros (activas: {validas}).", i)
    return None


def _linea_de_venta(lector: Lector, i: int, x: Mapping, tarifas: set[Decimal]) -> dict | None:
    descripcion = lector.leer("descripcion", v.texto, x.get("descripcion"), maximo=500, linea=i)
    cant = lector.leer("cantidad", v.cantidad, x.get("cantidad"), linea=i)
    base = lector.leer("base_imponible", v.dinero, x.get("base_imponible"), linea=i)
    tarifa = _tarifa(lector, i, x.get("tarifa_iva"), tarifas)
    if None in (descripcion, cant, base, tarifa):
        return None
    return {"descripcion": descripcion, "cantidad": cant, "base_imponible": base, "iva_porcentaje": tarifa,
            "precio_unitario": (base / cant).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)}


def iva_esperado(items: list[dict]) -> Decimal:
    """IVA calculado por tarifa (se suman las bases de cada tarifa y se redondea al centavo)."""
    bases: dict[Decimal, Decimal] = {}
    for it in items:
        bases[it["iva_porcentaje"]] = bases.get(it["iva_porcentaje"], Decimal(0)) + it["base_imponible"]
    return sum(((base * tarifa / 100).quantize(v.CENTAVO, rounding=ROUND_HALF_UP) for tarifa, base in bases.items()),
               Decimal("0.00"))


def _totales_de_venta(lector: Lector, c: Comprobante, datos: Mapping, lineas: list[Mapping],
                      tarifas: set[Decimal]) -> None:
    """Bases por tarifa + IVA = total, e IVA coherente con las tarifas (tolerancia: 1 centavo)."""
    items = [_linea_de_venta(lector, i, x, tarifas) for i, x in enumerate(lineas)]
    iva = lector.leer("iva", v.dinero, datos.get("iva"))
    total = lector.leer("total", v.dinero, datos.get("total"))
    ice, propina = Decimal("0.00"), Decimal("0.00")
    if c.tipo == "factura":                     # opcionales; la nota de crédito no los pide
        ice = lector.leer("ice", v.dinero, str(datos.get("ice") or "").strip() or "0")
        propina = lector.leer("propina", v.dinero, str(datos.get("propina") or "").strip() or "0")
    if None in (iva, total, ice, propina) or not items or None in items:
        return
    base = sum((it["base_imponible"] for it in items), Decimal("0.00"))
    esperado = iva_esperado(items)
    if abs(iva - esperado) > TOLERANCIA:
        lector.error("iva", f"El IVA no corresponde a las tarifas: se esperaba {esperado}.")
    suma = base + iva + ice + propina
    if abs(suma - total) > TOLERANCIA:
        aparte = f" + ICE {ice} + propina {propina}" if ice or propina else ""
        lector.error("total", f"El total no cuadra: base {base} + IVA {iva}{aparte} = {suma}.")
    elif total <= 0:
        lector.error("total", "El total debe ser mayor que 0.")
    c.base, c.iva, c.total, c.ice, c.propina = base, iva, total, ice, propina
    pesos = [it["base_imponible"] * it["iva_porcentaje"] for it in items]
    for orden, (it, valor_iva) in enumerate(zip(items, repartir(iva, pesos)), 1):
        c.items.append({**it, "orden": orden, "iva_valor": valor_iva})


# ------------------------------------------------------------------ factura y nota de crédito
def _factura(lector: Lector, c: Comprobante, datos: Mapping, permitir_compras: bool) -> None:
    operacion = str(datos.get("operacion") or "venta").strip().lower()
    if operacion not in OPERACIONES or (operacion == "compra" and not permitir_compras):
        lector.error("operacion", "Tipo de operación no admitido: use venta"
                     + (" o compra." if permitir_compras else "."))
        operacion = "venta"
    c.operacion = operacion
    # En una compra, el proveedor se identifica por su RUC (así funcionan las reglas por proveedor).
    permitidos = ("ruc",) if operacion == "compra" else ("cedula", "ruc", "pasaporte", "consumidor_final")
    _contraparte(lector, c, datos, permitidos)
    if operacion == "compra":                  # actividad del proveedor, opcional
        c.actividad = v.texto_seguro(datos.get("emisor_actividad"))[:200] or None


# ------------------------------------------------------------------ retención
def _sustento(lector: Lector, i: int, x: Mapping, c: Comprobante, hoy: date) -> tuple[str | None, date | None]:
    numero = lector.leer("sustento_numero", v.numero_comprobante, x.get("sustento_numero"), linea=i)
    if not str(x.get("sustento_fecha") or "").strip():
        return numero, None
    emision = lector.leer("sustento_fecha", v.fecha, x.get("sustento_fecha"), hoy, linea=i)
    if emision and c.fecha and emision > c.fecha:
        lector.error("sustento_fecha", "El sustento no puede ser posterior a la retención.", i)
    return numero, emision


def _revisar_valor_retenido(lector: Lector, i: int, base: Decimal, pct: Decimal, valor: Decimal) -> None:
    esperado = (base * pct / 100).quantize(v.CENTAVO, rounding=ROUND_HALF_UP)
    if abs(valor - esperado) > TOLERANCIA:
        lector.error("valor_retenido", f"No corresponde a base × porcentaje: se esperaba {esperado}.", i)
    elif valor <= 0:
        lector.error("valor_retenido", "El valor retenido debe ser mayor que 0.", i)


def _linea_de_retencion(lector: Lector, i: int, x: Mapping, c: Comprobante, hoy: date) -> dict | None:
    impuesto = str(x.get("impuesto") or "").strip().lower()
    if impuesto not in IMPUESTOS:
        lector.error("impuesto", "Indique el tipo de impuesto: renta o iva.", i)
    codigo = lector.leer("codigo", v.texto, x.get("codigo"), maximo=10, linea=i)
    if codigo and not re.fullmatch(r"[A-Za-z0-9]+", codigo):
        lector.error("codigo", "El código solo admite letras y números.", i)
    pct = lector.leer("porcentaje", v.porcentaje, x.get("porcentaje"), linea=i)
    base = lector.leer("base_imponible", v.dinero, x.get("base_imponible"), linea=i)
    valor = lector.leer("valor_retenido", v.dinero, x.get("valor_retenido"), linea=i)
    sustento, fecha_sustento = _sustento(lector, i, x, c, hoy)
    if None not in (pct, base, valor):
        _revisar_valor_retenido(lector, i, base, pct, valor)
    if impuesto not in IMPUESTOS or None in (codigo, pct, base, valor, sustento):
        return None
    return {"descripcion": f"Retención de {impuesto.upper()} (código {codigo}, {pct.normalize():f} %)",
            "codigo": codigo, "impuesto": impuesto, "codigo_retencion": codigo, "porcentaje_retenido": pct,
            "base_imponible": base, "valor_retenido": valor, "doc_sustento_numero": sustento,
            "doc_sustento_fecha": fecha_sustento}


def _retencion(lector: Lector, c: Comprobante, datos: Mapping, lineas: list[Mapping], hoy: date) -> None:
    c.operacion = "compra"                       # retención practicada por el contribuyente a su proveedor
    _contraparte(lector, c, datos, ("ruc", "cedula", "pasaporte"))
    c.periodo_fiscal = lector.leer("periodo_fiscal", v.periodo_fiscal, datos.get("periodo_fiscal"), hoy)  # RN-05
    vistas: set[tuple] = set()
    for i, x in enumerate(lineas):
        item = _linea_de_retencion(lector, i, x, c, hoy)
        if item is None:
            continue
        clave = (item["impuesto"], item["codigo"], item["doc_sustento_numero"])
        if clave in vistas:
            lector.error("codigo", "Línea duplicada (mismo impuesto, código y sustento).", i)
            continue
        vistas.add(clave)
        c.items.append({**item, "orden": len(c.items) + 1})
    c.total = sum((it["valor_retenido"] for it in c.items), Decimal("0.00"))


def leer(tipo: str, datos: Mapping, lineas: list[Mapping], *, tarifas: set[Decimal], permitir_compras: bool = True,
         hoy: date | None = None) -> Comprobante:
    """Valida todo y devuelve el comprobante, o lanza DatosInvalidos con la lista de errores por campo."""
    hoy = hoy or date.today()
    lector = Lector()
    c = Comprobante(tipo=tipo)
    _cabecera(lector, c, datos, hoy)
    campo_detalle = "impuesto" if tipo == "retencion" else "descripcion"
    if not lineas:
        lector.error(campo_detalle, "Agregue al menos una línea de detalle.")
    elif len(lineas) > MAX_LINEAS:
        lector.error(campo_detalle, f"Máximo {MAX_LINEAS} líneas por comprobante.")
        lineas = lineas[:MAX_LINEAS]
    if tipo == "retencion":
        _retencion(lector, c, datos, lineas, hoy)
    else:
        if tipo == "factura":
            _factura(lector, c, datos, permitir_compras)
        else:
            c.motivo = lector.leer("motivo", v.texto, datos.get("motivo"), minimo=3, maximo=300)
        _totales_de_venta(lector, c, datos, lineas, tarifas)
    if lector.errores:
        raise DatosInvalidos(lector.errores)
    return c
