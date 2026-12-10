"""RF-SRI-05: lectura del XML del SRI SIN inteligencia artificial.

Acepta factura, comprobante de retención (v1.0.0 y v2.0.0) y nota de crédito, ya sea el comprobante «crudo» o dentro
del sobre `<autorizacion>` que entrega el portal. Usa defusedxml: rechaza DTD/entidades (XXE, «billion laughs»).
"""
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from xml.etree.ElementTree import Element

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError, fromstring

from app.modules.sri import clave_acceso as ca

MAX_XML_BYTES = 5 * 1024 * 1024
RAICES = {"factura": "factura", "notaCredito": "nota_credito", "comprobanteRetencion": "retencion"}
NO_SOPORTADOS = {"notaDebito": "nota de débito", "guiaRemision": "guía de remisión",
                 "liquidacionCompra": "liquidación de compra"}
IMPUESTOS_RETENCION = {"1": "renta", "2": "iva", "6": "isd"}
CERO = Decimal("0")


class XMLInvalido(ValueError):
    """El archivo no es un comprobante del SRI que el sistema pueda leer. El mensaje es apto para el usuario."""


@dataclass
class ItemDatos:
    descripcion: str = ""
    codigo: str | None = None
    cantidad: Decimal = CERO
    precio_unitario: Decimal = CERO
    descuento: Decimal = CERO
    base_imponible: Decimal = CERO
    iva_porcentaje: Decimal | None = None
    iva_valor: Decimal = CERO
    # solo retenciones
    impuesto: str | None = None
    codigo_retencion: str | None = None
    porcentaje_retenido: Decimal | None = None
    valor_retenido: Decimal | None = None
    doc_sustento_numero: str | None = None
    doc_sustento_fecha: date | None = None


@dataclass
class DatosComprobante:
    tipo: str                       # factura | nota_credito | retencion
    clave_acceso: str
    numero: str
    fecha_emision: date
    emisor_ruc: str
    emisor_razon_social: str
    receptor_identificacion: str | None = None
    receptor_nombre: str | None = None
    base_imponible: Decimal = CERO
    iva: Decimal = CERO
    total: Decimal = CERO
    ice: Decimal = CERO                    # ICE, IRBPNR: impuestos que no son IVA
    propina: Decimal = CERO
    emisor_actividad: str | None = None    # solo si el emisor la puso en infoAdicional
    ambiente: str = ""
    periodo_fiscal: str | None = None
    numero_autorizacion: str | None = None
    fecha_autorizacion: datetime | None = None
    motivo: str | None = None
    cod_doc_modificado: str | None = None
    numero_modificado: str | None = None
    fecha_modificado: date | None = None
    items: list[ItemDatos] = field(default_factory=list)


# ------------------------------------------------------------------ utilidades
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _hijo(e: Element | None, nombre: str) -> Element | None:
    if e is None:
        return None
    for h in e:
        if _local(h.tag) == nombre:
            return h
    return None


def _hijos(e: Element | None, nombre: str) -> list[Element]:
    return [h for h in e if _local(h.tag) == nombre] if e is not None else []


def _ruta(e: Element | None, *camino: str) -> Element | None:
    for nombre in camino:
        e = _hijo(e, nombre)
        if e is None:
            return None
    return e


def _txt(e: Element | None, *camino: str) -> str | None:
    n = _ruta(e, *camino) if camino else e
    if n is None or n.text is None:
        return None
    t = re.sub(r"\s+", " ", n.text).strip()
    return t or None


def _dec(valor: str | None, campo: str, obligatorio: bool = False) -> Decimal | None:
    if valor is None:
        if obligatorio:
            raise XMLInvalido(f"Falta el dato «{campo}» en el comprobante.")
        return None
    try:
        d = Decimal(valor.replace(",", ".").strip())
    except InvalidOperation:
        raise XMLInvalido(f"El valor «{campo}» no es numérico.") from None
    if not d.is_finite() or d.adjusted() > 12:          # 1E+999999 rompería el redondeo
        raise XMLInvalido(f"El valor «{campo}» no es válido.")
    return d


def _dinero(valor: str | None, campo: str, obligatorio: bool = False) -> Decimal:
    d = _dec(valor, campo, obligatorio)
    return CERO if d is None else d.quantize(Decimal("0.01"))


def _fecha(valor: str | None, campo: str, obligatoria: bool = True) -> date | None:
    if valor is None:
        if obligatoria:
            raise XMLInvalido(f"Falta la fecha «{campo}» en el comprobante.")
        return None
    try:
        return datetime.strptime(valor.strip(), "%d/%m/%Y").date()
    except ValueError:
        raise XMLInvalido(f"La fecha «{campo}» no tiene el formato dd/mm/aaaa.") from None


def _corto(valor: str | None, largo: int) -> str | None:
    return valor[:largo] if valor else valor


# ------------------------------------------------------------------ sobre de autorización
def _leer_xml(contenido: bytes) -> Element:
    if len(contenido) > MAX_XML_BYTES:
        raise XMLInvalido("El archivo XML es demasiado grande (máximo 5 MB).")
    try:
        return fromstring(contenido, forbid_dtd=True)
    except (DefusedXmlException,):
        raise XMLInvalido("El XML contiene definiciones (DTD/entidades) no permitidas por seguridad.") from None
    except (ParseError, ValueError, UnicodeDecodeError):
        raise XMLInvalido("El archivo no es un XML válido.") from None


def _desenvolver(raiz: Element) -> tuple[Element, dict]:
    """Devuelve (comprobante, datos de autorización). El portal entrega <autorizacion><comprobante>CDATA</...>."""
    auth: dict = {}
    nodo = raiz
    if _local(raiz.tag) in ("autorizaciones", "RespuestaAutorizacionComprobante"):
        nodo = next((x for x in raiz.iter() if _local(x.tag) == "autorizacion"), raiz)
    if _local(nodo.tag) == "autorizacion":
        estado = (_txt(nodo, "estado") or "").upper()
        if estado and estado != "AUTORIZADO":
            raise XMLInvalido(f"El comprobante no está autorizado por el SRI (estado: {estado.title()}).")
        auth = {"numero": _txt(nodo, "numeroAutorizacion"), "fecha": _txt(nodo, "fechaAutorizacion")}
        interno = _hijo(nodo, "comprobante")
        if interno is None or not (interno.text or "").strip():
            hijos = list(interno) if interno is not None else []
            if hijos:  # comprobante embebido como elementos (sin CDATA)
                return hijos[0], auth
            raise XMLInvalido("El sobre de autorización no trae el comprobante.")
        return _leer_xml(interno.text.strip().encode("utf-8")), auth
    return raiz, auth


def _fecha_autorizacion(valor: str | None) -> datetime | None:
    if not valor:
        return None
    try:
        return datetime.fromisoformat(valor.strip()).replace(tzinfo=None)
    except ValueError:
        return None


# ------------------------------------------------------------------ lectura por tipo
def _iva_total(con_impuestos: Element | None) -> Decimal:
    total = CERO
    for ti in _hijos(con_impuestos, "totalImpuesto"):
        if _txt(ti, "codigo") == "2":  # 2 = IVA (3 = ICE, 5 = IRBPNR: no son IVA)
            total += _dinero(_txt(ti, "valor"), "valor del IVA")
    return total


def _otros_impuestos(con_impuestos: Element | None) -> Decimal:
    return sum((_dinero(_txt(ti, "valor"), "valor del impuesto")
                for ti in _hijos(con_impuestos, "totalImpuesto") if _txt(ti, "codigo") != "2"), CERO)


def _actividad(raiz: Element) -> str | None:
    for campo in _hijos(_hijo(raiz, "infoAdicional"), "campoAdicional"):
        if "actividad" in (campo.get("nombre") or "").lower():
            return _corto(_txt(campo), 200)
    return None


def _items_detalle(raiz: Element) -> list[ItemDatos]:
    items = []
    for d in _hijos(_hijo(raiz, "detalles"), "detalle"):
        it = ItemDatos(
            descripcion=_corto(_txt(d, "descripcion"), 500) or "",
            codigo=_corto(_txt(d, "codigoPrincipal") or _txt(d, "codigoInterno") or _txt(d, "codigoAuxiliar"), 60),
            cantidad=_dec(_txt(d, "cantidad"), "cantidad") or CERO,
            precio_unitario=_dec(_txt(d, "precioUnitario"), "precio unitario") or CERO,
            descuento=_dinero(_txt(d, "descuento"), "descuento"),
            base_imponible=_dinero(_txt(d, "precioTotalSinImpuesto"), "precio total sin impuesto"),
        )
        for imp in _hijos(_hijo(d, "impuestos"), "impuesto"):
            if _txt(imp, "codigo") == "2":
                it.iva_porcentaje = _dec(_txt(imp, "tarifa"), "tarifa de IVA")
                it.iva_valor += _dinero(_txt(imp, "valor"), "valor del IVA")
        items.append(it)
    return items


def _retencion(raiz: Element, datos: DatosComprobante) -> None:
    info = _hijo(raiz, "infoCompRetencion")
    if info is None:
        raise XMLInvalido("El comprobante de retención no trae «infoCompRetencion».")
    datos.fecha_emision = _fecha(_txt(info, "fechaEmision"), "fecha de emisión")
    datos.receptor_identificacion = _corto(_txt(info, "identificacionSujetoRetenido"), 20)
    datos.receptor_nombre = _corto(_txt(info, "razonSocialSujetoRetenido"), 300)
    periodo = _txt(info, "periodoFiscal")  # MM/aaaa  (RN-05: la retención va al periodo indicado en el comprobante)
    m = re.fullmatch(r"(\d{2})/(\d{4})", periodo or "")
    if m and 1 <= int(m.group(1)) <= 12:
        datos.periodo_fiscal = f"{m.group(2)}-{m.group(1)}"

    lineas: list[tuple[Element, Element | None]] = []   # (<impuesto|retencion>, <docSustento> o None)
    for imp in _hijos(_hijo(raiz, "impuestos"), "impuesto"):                       # versión 1.0.0
        lineas.append((imp, None))
    for ds in _hijos(_hijo(raiz, "docsSustento"), "docSustento"):                  # versión 2.0.0
        for ret in _hijos(_hijo(ds, "retenciones"), "retencion"):
            lineas.append((ret, ds))
    if not lineas:
        raise XMLInvalido("El comprobante de retención no trae impuestos retenidos.")

    total = CERO
    for nodo, sustento in lineas:
        codigo = _txt(nodo, "codigo")
        impuesto = IMPUESTOS_RETENCION.get(codigo or "", "otro")
        origen_sustento = sustento if sustento is not None else nodo
        num = _txt(origen_sustento, "numDocSustento")
        if num and re.fullmatch(r"\d{15}", num):
            num = f"{num[:3]}-{num[3:6]}-{num[6:]}"
        valor = _dinero(_txt(nodo, "valorRetenido"), "valor retenido", obligatorio=True)
        porcentaje = _dec(_txt(nodo, "porcentajeRetener"), "porcentaje a retener")
        total += valor
        datos.items.append(ItemDatos(
            descripcion=f"Retención de {impuesto.upper() if impuesto != 'otro' else 'impuesto'} "
                        f"(código {_txt(nodo, 'codigoRetencion') or '—'}"
                        f"{', ' + str(porcentaje.normalize()) + ' %' if porcentaje is not None else ''})",
            codigo=_corto(_txt(nodo, "codigoRetencion"), 60),
            base_imponible=_dinero(_txt(nodo, "baseImponible"), "base imponible"),
            impuesto=impuesto, codigo_retencion=_corto(_txt(nodo, "codigoRetencion"), 10),
            porcentaje_retenido=porcentaje, valor_retenido=valor,
            doc_sustento_numero=_corto(num, 17),
            doc_sustento_fecha=_fecha(_txt(origen_sustento, "fechaEmisionDocSustento"), "fecha del documento sustento",
                                      obligatoria=False)))
    datos.total = total


def _factura(raiz: Element, datos: DatosComprobante) -> None:
    info = _hijo(raiz, "infoFactura")
    if info is None:
        raise XMLInvalido("La factura no trae «infoFactura».")
    datos.fecha_emision = _fecha(_txt(info, "fechaEmision"), "fecha de emisión")
    datos.receptor_identificacion = _corto(_txt(info, "identificacionComprador"), 20)
    datos.receptor_nombre = _corto(_txt(info, "razonSocialComprador"), 300)
    datos.base_imponible = _dinero(_txt(info, "totalSinImpuestos"), "total sin impuestos", obligatorio=True)
    datos.iva = _iva_total(_hijo(info, "totalConImpuestos"))
    datos.total = _dinero(_txt(info, "importeTotal"), "importe total", obligatorio=True)
    datos.ice = _otros_impuestos(_hijo(info, "totalConImpuestos"))
    datos.propina = _dinero(_txt(info, "propina"), "propina")
    datos.emisor_actividad = _actividad(raiz)
    datos.items = _items_detalle(raiz)


def _nota_credito(raiz: Element, datos: DatosComprobante) -> None:
    info = _hijo(raiz, "infoNotaCredito")
    if info is None:
        raise XMLInvalido("La nota de crédito no trae «infoNotaCredito».")
    datos.fecha_emision = _fecha(_txt(info, "fechaEmision"), "fecha de emisión")
    datos.receptor_identificacion = _corto(_txt(info, "identificacionComprador"), 20)
    datos.receptor_nombre = _corto(_txt(info, "razonSocialComprador"), 300)
    datos.base_imponible = _dinero(_txt(info, "totalSinImpuestos"), "total sin impuestos", obligatorio=True)
    datos.iva = _iva_total(_hijo(info, "totalConImpuestos"))
    datos.total = _dinero(_txt(info, "valorModificacion"), "valor de la modificación", obligatorio=True)
    datos.motivo = _corto(_txt(info, "motivo"), 300)
    datos.ice = _otros_impuestos(_hijo(info, "totalConImpuestos"))
    datos.emisor_actividad = _actividad(raiz)
    datos.cod_doc_modificado = _corto(_txt(info, "codDocModificado"), 2)
    num = _txt(info, "numDocModificado")  # RF-SRI-10: documento que la nota modifica
    if num and re.fullmatch(r"\d{15}", num):
        num = f"{num[:3]}-{num[3:6]}-{num[6:]}"
    datos.numero_modificado = _corto(num, 17)
    datos.fecha_modificado = _fecha(_txt(info, "fechaEmisionDocSustento"), "fecha del documento modificado",
                                    obligatoria=False)
    datos.items = _items_detalle(raiz)


# ------------------------------------------------------------------ API pública
def parsear(contenido: bytes) -> DatosComprobante:
    """Lee el XML y devuelve los datos del comprobante. Lanza XMLInvalido con un mensaje claro si no es válido."""
    if not isinstance(contenido, (bytes, bytearray)) or not contenido.strip():
        raise XMLInvalido("El archivo está vacío.")
    raiz, auth = _desenvolver(_leer_xml(bytes(contenido)))
    nombre = _local(raiz.tag)
    if nombre in NO_SOPORTADOS:
        raise XMLInvalido(f"Este tipo de comprobante ({NO_SOPORTADOS[nombre]}) todavía no se admite. "
                          "Se aceptan facturas, retenciones y notas de crédito.")
    if nombre not in RAICES:
        raise XMLInvalido("El archivo no es un comprobante electrónico del SRI (factura, retención o nota de crédito).")
    tipo = RAICES[nombre]

    trib = _hijo(raiz, "infoTributaria")
    if trib is None:
        raise XMLInvalido("El comprobante no trae «infoTributaria».")
    clave = _txt(trib, "claveAcceso")
    try:
        partes = ca.validar(clave or "")
    except ca.ClaveInvalida as e:
        raise XMLInvalido(str(e)) from None
    ruc = _txt(trib, "ruc")
    if not ruc or not re.fullmatch(r"\d{13}", ruc):
        raise XMLInvalido("El RUC del emisor no es válido (13 dígitos).")
    estab, pto, sec = _txt(trib, "estab") or "", _txt(trib, "ptoEmi") or "", _txt(trib, "secuencial") or ""
    if not (re.fullmatch(r"\d{3}", estab) and re.fullmatch(r"\d{3}", pto) and re.fullmatch(r"\d{9}", sec)):
        raise XMLInvalido("El número del documento (establecimiento, punto de emisión o secuencial) no es válido.")

    datos = DatosComprobante(
        tipo=tipo, clave_acceso=clave, numero=f"{estab}-{pto}-{sec}", fecha_emision=date.min, emisor_ruc=ruc,
        emisor_razon_social=_corto(_txt(trib, "razonSocial"), 300) or "",
        ambiente=_txt(trib, "ambiente") or partes.ambiente,
        numero_autorizacion=_corto(auth.get("numero"), 49), fecha_autorizacion=_fecha_autorizacion(auth.get("fecha")))
    if not datos.emisor_razon_social:
        raise XMLInvalido("Falta la razón social del emisor.")

    {"factura": _factura, "nota_credito": _nota_credito, "retencion": _retencion}[tipo](raiz, datos)

    # La clave de acceso debe describir el mismo comprobante que el XML (evita archivos alterados o mezclados).
    cod_doc = _txt(trib, "codDoc")
    if (ca.CODIGOS_TIPO.get(partes.codigo_tipo) != tipo or (cod_doc and cod_doc != partes.codigo_tipo)
            or partes.ruc != ruc or partes.serie != estab + pto or partes.secuencial != sec
            or partes.fecha != datos.fecha_emision):
        raise XMLInvalido("La clave de acceso no coincide con los datos del comprobante (tipo, RUC, número o fecha).")
    return datos
