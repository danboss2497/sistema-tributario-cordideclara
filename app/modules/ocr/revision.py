"""RF-OCR-04 y 05: coherencia de los datos leídos (o corregidos) y duplicados contra todo lo ya registrado.

Usa los mismos validadores del registro manual. Las «alertas» impiden validar; los «avisos» solo advierten.
"""
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from app.models.contribuyente import Contribuyente
from app.models.documento import ORIGENES, Documento
from app.modules.documentos import servicio as docs
from app.modules.ia.servicio import repartir
from app.modules.ocr import datos as d
from app.modules.registro import validaciones as v
from app.modules.registro.formularios import OPERACIONES, TOLERANCIA, ErrorCampo, Lector
from app.modules.registro.servicio import VENTA_A_SI_MISMO, es_el_propio, tarifas_activas

LARGOS_AUTORIZACION = (10, 37, 49)


@dataclass
class Factura:
    """Datos ya convertidos, listos para crear el Documento."""
    operacion: str = "compra"
    numero: str = ""
    fecha: date | None = None
    clave: str | None = None
    autorizacion: str | None = None
    emisor_ruc: str = ""
    emisor_nombre: str = ""
    receptor_identificacion: str | None = None
    receptor_nombre: str | None = None
    tipo_id: str | None = None            # de la contraparte (proveedor o cliente)
    base: Decimal = Decimal("0.00")
    iva: Decimal = Decimal("0.00")
    total: Decimal = Decimal("0.00")
    forma_pago: str | None = None
    ice: Decimal = Decimal("0.00")
    propina: Decimal = Decimal("0.00")
    actividad: str | None = None
    items: list[dict] = field(default_factory=list)      # argumentos de DocumentoItem


@dataclass
class Revision:
    factura: Factura
    errores: list[ErrorCampo] = field(default_factory=list)
    avisos: list[ErrorCampo] = field(default_factory=list)


def _tipo_de(identificacion: str) -> str:
    if identificacion == v.CONSUMIDOR_FINAL:
        return "consumidor_final"
    if identificacion.isdigit():
        return {13: "ruc", 10: "cedula"}.get(len(identificacion), "pasaporte")
    return "pasaporte"


# ------------------------------------------------------------------ cabecera
def _comprobante(x: Lector, f: Factura, datos: dict, hoy: date) -> None:
    ruc = datos["emisor_ruc"]
    if v.ruc_valido(ruc):
        f.emisor_ruc = ruc
    else:
        x.error("emisor_ruc", "El RUC debe tener 13 dígitos, provincia válida y terminar en 001.")
    f.emisor_nombre = x.leer("emisor_razon_social", v.texto, datos["emisor_razon_social"], minimo=3, maximo=300) or ""
    f.numero = x.leer("numero", v.numero_comprobante, datos["numero"]) or ""
    f.fecha = x.leer("fecha_emision", v.fecha, datos["fecha_emision"], hoy)
    autorizacion = datos["numero_autorizacion"]
    if autorizacion and not (autorizacion.isdigit() and len(autorizacion) in LARGOS_AUTORIZACION):
        x.error("numero_autorizacion", "La autorización tiene 10, 37 o 49 dígitos (déjela vacía si no se lee).")
    f.autorizacion = autorizacion or None
    f.forma_pago = v.texto_seguro(datos["forma_pago"])[:60] or None
    f.actividad = v.texto_seguro(datos["emisor_actividad"])[:200] or None


def _clave(x: Lector, f: Factura, datos: dict) -> None:
    """Opcional. Una autorización de 49 dígitos ES la clave de acceso."""
    escrita = datos["clave_acceso"] or (datos["numero_autorizacion"]
                                        if len(datos["numero_autorizacion"]) == 49 else "")
    clave = x.leer("clave_acceso", v.clave_acceso, escrita)
    if clave is None or not (f.emisor_ruc and f.numero and f.fecha):
        f.clave = clave
        return
    if not v.clave_describe(clave, "factura", f.emisor_ruc, f.numero, f.fecha):
        x.error("clave_acceso", "La clave de acceso no coincide con el RUC emisor, el número o la fecha.")
    f.clave = clave


def _partes(x: Lector, f: Factura, datos: dict, c: Contribuyente, avisos: list[ErrorCampo]) -> None:
    """Compra: emite el proveedor y recibe el contribuyente. Venta: al revés."""
    ident, nombre = datos["receptor_identificacion"].upper(), datos["receptor_nombre"]
    if f.operacion == "compra":
        if f.emisor_ruc and es_el_propio(c, f.emisor_ruc):
            x.error("emisor_ruc", "En una compra el emisor no puede ser el propio contribuyente (¿es una venta?).")
        if ident and not es_el_propio(c, ident):
            avisos.append(ErrorCampo("receptor_identificacion",
                                     "La factura parece estar a nombre de otra persona, no del contribuyente."))
        f.receptor_identificacion, f.receptor_nombre, f.tipo_id = c.identificacion, c.nombre, "ruc"
        return
    if f.emisor_ruc and not es_el_propio(c, f.emisor_ruc):
        x.error("emisor_ruc", "En una venta el emisor debe ser el propio contribuyente (¿es una compra?).")
    leido = x.leer("receptor_identificacion", v.identificacion, _tipo_de(ident), ident,
                   tuple(v.TIPOS_IDENTIFICACION))
    if leido:
        f.tipo_id, f.receptor_identificacion = leido
        if es_el_propio(c, f.receptor_identificacion):
            x.error("receptor_identificacion", VENTA_A_SI_MISMO)
    if f.tipo_id == "consumidor_final" and not nombre:
        nombre = "CONSUMIDOR FINAL"
    f.receptor_nombre = x.leer("receptor_nombre", v.texto, nombre, minimo=3, maximo=300)


# ------------------------------------------------------------------ montos e ítems
def _linea(x: Lector, i: int, fila: dict, avisos: list[ErrorCampo]) -> dict | None:
    descripcion = x.leer("descripcion", v.texto, fila["descripcion"], maximo=500, linea=i)
    cantidad = x.leer("cantidad", v.cantidad, fila["cantidad"], linea=i)
    subtotal = x.leer("subtotal", v.dinero, fila["subtotal"], linea=i)
    precio = x.leer("precio_unitario", v.precio_unitario, fila["precio_unitario"], linea=i) \
        if fila["precio_unitario"] else None
    if None in (descripcion, cantidad, subtotal):
        return None
    if precio is None:
        precio = (subtotal / cantidad).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    elif abs(precio * cantidad - subtotal) > Decimal("0.02"):
        avisos.append(ErrorCampo("precio_unitario", "Cantidad × precio no da el subtotal (¿hay descuento?).", i))
    return {"descripcion": descripcion, "cantidad": cantidad, "precio_unitario": precio, "base_imponible": subtotal}


def _montos(x: Lector, f: Factura, datos: dict, tarifas: set[Decimal], avisos: list[ErrorCampo]) -> None:
    subtotal = x.leer("subtotal", v.dinero, datos["subtotal"])
    iva = x.leer("iva", v.dinero, datos["iva"] or "0")
    ice = x.leer("ice", v.dinero, datos["ice"] or "0")
    propina = x.leer("propina", v.dinero, datos["propina"] or "0")
    total = x.leer("total", v.dinero, datos["total"])
    if not datos["items"]:
        x.error("items", "Agregue al menos un ítem (sin ítems no se puede clasificar).")
    if len(datos["items"]) > d.MAX_ITEMS:
        x.error("items", f"Máximo {d.MAX_ITEMS} ítems.")
    items = [_linea(x, i, fila, avisos) for i, fila in enumerate(datos["items"][:d.MAX_ITEMS])]
    if None in (subtotal, iva, total, ice, propina):
        return
    f.base, f.iva, f.total, f.ice, f.propina = subtotal, iva, total, ice, propina
    suma_total = subtotal + iva + ice + propina
    if abs(suma_total - total) > TOLERANCIA:
        aparte = f" + ICE {ice} + propina {propina}" if ice or propina else ""
        x.error("total", f"No cuadra: subtotal {subtotal} + IVA {iva}{aparte} = {suma_total}, no {total}.")
    elif total <= 0:
        x.error("total", "El total debe ser mayor que 0.")
    maxima = max(tarifas, default=Decimal(0))
    if iva > (subtotal + ice) * maxima / 100 + Decimal("0.05"):        # el ICE integra la base del IVA
        avisos.append(ErrorCampo("iva", f"El IVA es mayor que el {maxima.normalize():f} % del subtotal."))
    if not items or None in items:
        return
    suma = sum((it["base_imponible"] for it in items), Decimal("0.00"))
    if abs(suma - subtotal) > d.tolerancia_de_items(len(items)):
        x.error("items", f"Los ítems suman {suma} y el subtotal es {subtotal}.")
        return
    for orden, (it, valor_iva) in enumerate(zip(items, repartir(iva, [i["base_imponible"] for i in items])), 1):
        f.items.append({**it, "orden": orden, "iva_valor": valor_iva})


def revisar(db: Session, c: Contribuyente, datos: dict, operacion: str, hoy: date | None = None) -> Revision:
    """Valida todo y junta TODAS las alertas."""
    x = Lector()
    f = Factura(operacion=operacion if operacion in OPERACIONES else "compra")
    avisos: list[ErrorCampo] = []
    _comprobante(x, f, datos, hoy or date.today())
    _clave(x, f, datos)
    _partes(x, f, datos, c, avisos)
    _montos(x, f, datos, tarifas_activas(db), avisos)
    return Revision(f, x.errores, avisos)


# ------------------------------------------------------------------ duplicados (RF-OCR-05)
def _o_nada(funcion, valor):
    try:
        return funcion(valor)
    except v.ValorInvalido:
        return None


def duplicado(db: Session, contribuyente_id: int, datos: dict) -> tuple[Documento | None, str]:
    """(documento ya registrado, explicación) por clave de acceso o por RUC + número + fecha. Funciona aunque otros
    datos estén mal."""
    clave = datos["clave_acceso"] or datos["numero_autorizacion"]
    previo, _ = docs.repetido(
        db, contribuyente_id, tipo="factura",
        emisor=datos["emisor_ruc"] if v.ruc_valido(datos["emisor_ruc"]) else None,
        numero=_o_nada(v.numero_comprobante, datos["numero"]),
        fecha=_o_nada(v.fecha, datos["fecha_emision"]),
        clave=clave if len(clave) == 49 and clave.isdigit() else None)
    if previo is None:
        return None, ""
    if previo.origen == "sri":
        return previo, ("Este comprobante ya está registrado desde el SRI. El XML del SRI prevalece (RN-02): no se "
                        "sobrescribe. Descarte el escaneo o márquelo como duplicado.")
    return previo, (f"Ya está registrado el comprobante {previo.numero} (origen {ORIGENES.get(previo.origen)}). "
                    "No se admiten duplicados (RN-01): descarte el escaneo o márquelo como duplicado.")
