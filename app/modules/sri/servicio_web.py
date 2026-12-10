"""Descarga del XML por clave de acceso con el servicio web OFICIAL de autorización del SRI.

Es público: no usa usuario ni clave del contribuyente y no tiene captcha. No sirve para saber QUÉ comprobantes
recibió alguien: las claves salen del reporte que el titular descarga del portal («Descargar reporte») con su propio
navegador. El SRI solo responde por comprobantes de emisión reciente (en diciembre de 2026, desde abril de 2026
aproximadamente); lo más antiguo se carga como XML a mano.
"""
import re
from xml.etree.ElementTree import tostring

import httpx
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError, fromstring

from app.config import settings
from app.modules.sri import clave_acceso as ca

MAX_RESPUESTA = 5 * 1024 * 1024
_CLAVE = re.compile(rb"(?<!\d)\d{49}(?!\d)")
_SOBRE = ('<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
          'xmlns:ec="http://ec.gob.sri.ws.autorizacion"><soapenv:Header/><soapenv:Body><ec:autorizacionComprobante>'
          '<claveAccesoComprobante>{clave}</claveAccesoComprobante></ec:autorizacionComprobante>'
          '</soapenv:Body></soapenv:Envelope>')


class ErrorServicio(Exception):
    """El servicio no entregó el comprobante. El mensaje es apto para el usuario."""


class ServicioNoDisponible(ErrorServicio):
    """Red, tiempo agotado o respuesta ilegible: se puede reintentar."""


def extraer_claves(contenido: bytes) -> list[str]:
    """Claves de acceso válidas (49 dígitos con dígito verificador) de un reporte TXT o un texto pegado, sin repetir.

    No depende de las columnas ni del separador del reporte."""
    if contenido[:2] in (b"\xff\xfe", b"\xfe\xff"):
        contenido = contenido.decode("utf-16", errors="ignore").encode("utf-8")
    claves: dict[str, None] = {}
    for m in _CLAVE.finditer(contenido):
        clave = m.group(0).decode("ascii")
        try:
            ca.validar(clave)
        except ca.ClaveInvalida:
            continue
        claves[clave] = None
    return list(claves)


def crear_cliente() -> httpx.Client:
    return httpx.Client(timeout=settings.SRI_TIMEOUT_SEGUNDOS)


def _texto(nodo, nombre: str) -> str:
    return next((x.text or "" for x in nodo.iter() if x.tag.rsplit("}", 1)[-1] == nombre), "").strip()


def descargar_xml(cliente: httpx.Client, clave: str) -> bytes:
    """Devuelve el sobre <autorizacion> del comprobante, el mismo formato que el XML que se baja del portal."""
    ca.validar(clave)                          # además impide meter otra cosa dentro del mensaje SOAP
    try:
        r = cliente.post(settings.SRI_WS_URL, content=_SOBRE.format(clave=clave).encode("ascii"),
                         headers={"Content-Type": "text/xml; charset=utf-8"})
    except httpx.HTTPError:
        raise ServicioNoDisponible("No se pudo conectar con el servicio del SRI.") from None
    if r.status_code != 200 or len(r.content) > MAX_RESPUESTA:
        raise ServicioNoDisponible(f"El servicio del SRI respondió con error {r.status_code}.")
    try:
        raiz = fromstring(r.content, forbid_dtd=True)
    except (DefusedXmlException, ParseError, ValueError):
        raise ServicioNoDisponible("El servicio del SRI devolvió una respuesta que no se puede leer.") from None
    if not any(x.tag.rsplit("}", 1)[-1] == "RespuestaAutorizacionComprobante" for x in raiz.iter()):
        raise ServicioNoDisponible("El servicio del SRI devolvió una respuesta inesperada (¿cambió?).")
    autorizaciones = [x for x in raiz.iter() if x.tag.rsplit("}", 1)[-1] == "autorizacion"]
    if not autorizaciones:
        raise ErrorServicio("El SRI no tiene un comprobante autorizado con esa clave.")
    for nodo in autorizaciones:
        if _texto(nodo, "estado").upper() == "AUTORIZADO":
            return tostring(nodo, encoding="utf-8")
    if "fuera del rango" in _texto(autorizaciones[0], "informacionAdicional").lower():
        raise ErrorServicio("El SRI ya no entrega por este medio un comprobante de esa fecha: descargue su XML del "
                            "portal y cárguelo a mano.")
    estado = _texto(autorizaciones[0], "estado") or "desconocido"
    raise ErrorServicio(f"El comprobante no está autorizado (estado: {estado.title()}).")
