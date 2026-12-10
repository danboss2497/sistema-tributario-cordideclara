"""Lectura GRATUITA (sin IA) del texto de una factura: capa de texto de un PDF o salida de Tesseract.

Son reglas para los rótulos usuales de las facturas de Ecuador (RIDE y similares). Lo que no se reconoce queda
vacío: nunca se inventa. Cada campo lleva una confianza (alta si hubo rótulo o clave de acceso, baja si se dedujo).
"""
import re
from datetime import date
from decimal import Decimal

from app.modules.ocr import datos as d
from app.modules.sri import clave_acceso as ca

SEGURA, MEDIA, DUDOSA = 0.95, 0.85, 0.5
_MONTO = r"(\d{1,3}(?:[.,]\d{3})+[.,]\d{2}|\d+[.,]\d{2})"
_FECHA = r"(\d{2}[/-]\d{2}[/-]\d{4}|\d{4}-\d{2}-\d{2})"
_NO_ES_NOMBRE = re.compile(r"factura|r\.?\s?u\.?\s?c|autoriza|clave|fecha|ambiente|emisi|direcci|matriz|sucursal|"
                           r"contribuyente|obligado|raz[oó]n social|identificaci|cliente|subtotal|total|\d{6,}", re.I)
_ROTULO_LINEA = re.compile(r"^\W*(sub\s*total|total|iva|descuento|propina|valor|ice|irbpnr|forma)", re.I)


def _monto(texto: str) -> str:
    """«1.234,56» y «1,234.56» → «1234.56» (el último separador es el decimal)."""
    entero, decimales = texto[:-3], texto[-2:]
    return re.sub(r"[.,]", "", entero) + "." + decimales


def fecha_iso(texto: str) -> str:
    """«03/11/2026» (día/mes/año, como en Ecuador) o «2026-11-03» → «2026-11-03»; cualquier otra cosa → vacío."""
    iso = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", texto)
    local = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", texto)
    if not iso and not local:
        return ""
    anio, mes, dia = iso.groups() if iso else reversed(local.groups())
    try:
        return date(int(anio), int(mes), int(dia)).isoformat()
    except ValueError:
        return ""


class _Lectura:
    def __init__(self, texto: str):
        self.lineas = [re.sub(r"[ \t]+", " ", x).strip() for x in texto.splitlines() if x.strip()]
        self.texto = "\n".join(self.lineas)
        self.datos = d.vacio()
        self.confianzas: dict[str, float] = {}

    def poner(self, campo: str, valor: str, confianza: float) -> None:
        if valor and not self.datos[campo]:
            self.datos[campo] = valor
            self.confianzas[campo] = confianza

    def buscar(self, patron: str) -> str:
        m = re.search(patron, self.texto, re.I | re.M)
        return m.group(1).strip() if m else ""

    def montos(self, rotulo: str) -> list[str]:
        patron = re.compile(rf"^{rotulo}\s*:?\s*\$?\s*{_MONTO}$", re.I)
        return [_monto(m.group(1)) for m in map(patron.match, self.lineas) if m]


def _clave(x: _Lectura) -> None:
    """La clave de acceso describe el comprobante: de ella salen RUC, número y fecha con gran seguridad."""
    candidatas = re.findall(r"(?<!\d)\d{49}(?!\d)", x.texto)
    for clave in candidatas:
        try:
            partes = ca.validar(clave)
        except ca.ClaveInvalida:
            continue
        x.poner("clave_acceso", clave, SEGURA)
        x.poner("numero_autorizacion", clave, SEGURA)
        x.poner("emisor_ruc", partes.ruc, SEGURA)
        x.poner("numero", partes.numero, SEGURA)
        x.poner("fecha_emision", partes.fecha.isoformat(), SEGURA)
        return
    if candidatas:
        x.poner("numero_autorizacion", candidatas[0], DUDOSA)
    x.poner("numero_autorizacion",
            x.buscar(r"autorizaci[oó]n[^\d\n]{0,30}\n?[^\d\n]{0,10}(\d{37}|\d{10})(?!\d)"), MEDIA)


def _cabecera(x: _Lectura) -> None:
    x.poner("emisor_ruc", x.buscar(r"R\.?\s?U\.?\s?C\.?(?!\s*/)[^\d\n]{0,15}(\d{13})(?!\d)"), MEDIA)
    x.poner("emisor_ruc", x.buscar(r"(?<!\d)(\d{10}001)(?!\d)"), DUDOSA)
    numero = re.search(r"(?<!\d)(\d{3})\s?-\s?(\d{3})\s?-\s?(\d{9})(?!\d)", x.texto)
    if numero:
        x.poner("numero", "-".join(numero.groups()), MEDIA)
    x.poner("fecha_emision", fecha_iso(x.buscar(rf"fecha(?:\s+de)?\s+emisi[oó]n\s*:?\s*{_FECHA}")), MEDIA)
    x.poner("fecha_emision", fecha_iso(x.buscar(rf"(?<!\d){_FECHA}(?!\d)")), DUDOSA)
    x.poner("emisor_razon_social", x.buscar(r"^(?:emisor|raz[oó]n social del emisor)\s*:\s*(.+)$"), MEDIA)
    nombre = next((n for n in x.lineas[:6]
                   if re.search(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]{3}", n) and not _NO_ES_NOMBRE.search(n)), "")
    x.poner("emisor_razon_social", nombre, DUDOSA)
    x.poner("receptor_nombre",
            x.buscar(r"^(?:raz[oó]n social\s*/\s*nombres y apellidos|cliente|adquirente|se[ñn]or(?:\(es\))?)"
                     r"\s*:\s*(.+?)(?:\s+(?:identificaci|ruc|c\.?i\.?)\b.*)?$"), MEDIA)
    x.poner("receptor_identificacion",
            x.buscar(r"(?:identificaci[oó]n|ruc\s*/\s*c\.?i\.?|c\.?i\.?\s*/\s*ruc|c[eé]dula)"
                     r"\s*:?\s*(\d{13}|\d{10})(?!\d)"), MEDIA)


def _totales(x: _Lectura) -> None:
    subtotales = x.montos(r"sub\s*total\s+sin\s+impuestos") or x.montos(r"sub\s*total")
    if not subtotales:
        por_tarifa = x.montos(r"sub\s*total\s+(?:\d{1,2}(?:[.,]\d+)?\s*%|no objeto de iva|exento de iva)")
        subtotales = [str(sum(map(Decimal, por_tarifa)))] if por_tarifa else []
    x.poner("subtotal", subtotales[0] if subtotales else "", MEDIA)
    ivas = x.montos(r"i\.?v\.?a\.?(?:\s*\(?\s*\d{1,2}(?:[.,]\d+)?\s*%\s*\)?)?")
    x.poner("iva", str(sum(map(Decimal, ivas))) if ivas else "", MEDIA)
    for campo, rotulo in (("ice", r"(?:valor\s+)?i\.?c\.?e\.?"),
                          ("propina", r"(?:propina|servicio)(?:\s*\(?\s*\d{1,2}\s*%\s*\)?)?")):
        valores = x.montos(rotulo)
        x.poner(campo, valores[-1] if valores else "", MEDIA)
    totales = x.montos(r"(?:valor\s+total|total\s+a\s+pagar|importe\s+total|total)")
    x.poner("total", totales[-1] if totales else "", MEDIA)
    forma = re.search(r"forma(?:s)? de pago[^\n:]*:?[ \t]*([^\n]*)(?:\n([^\n]+))?", x.texto, re.I)
    if forma:
        valor = forma.group(1) or ""
        if not re.search(r"[A-Za-z]{3}", valor) or re.fullmatch(r"(valor|total|plazo|tiempo|\s)+", valor, re.I):
            valor = forma.group(2) or ""
        valor = re.sub(rf"\s*\$?\s*{_MONTO}.*$", "", valor).strip()
        x.poner("forma_pago", valor[:60], MEDIA)


def _items(x: _Lectura) -> None:
    """Líneas «cantidad descripción precio subtotal» o «descripción cantidad precio subtotal»."""
    cola = r"(?P<precio>\d+[.,]\d{2,6})\s+(?P<subtotal>\d+[.,]\d{2})"
    patrones = (re.compile(rf"^(?P<cantidad>\d+(?:[.,]\d+)?)\s+(?P<descripcion>.*?[A-Za-zÁÉÍÓÚÑáéíóúñ].*?)\s+{cola}$"),
                re.compile(rf"^(?P<descripcion>.*?[A-Za-zÁÉÍÓÚÑáéíóúñ].*?)\s+(?P<cantidad>\d+(?:[.,]\d+)?)\s+{cola}$"))
    for linea in x.lineas:
        if _ROTULO_LINEA.match(linea):
            continue
        m = next(filter(None, (p.match(linea) for p in patrones)), None)
        if m:
            x.datos["items"].append({"descripcion": m["descripcion"], "cantidad": m["cantidad"].replace(",", "."),
                                     "precio_unitario": m["precio"].replace(",", "."),
                                     "subtotal": m["subtotal"].replace(",", ".")})


def interpretar(texto: str) -> tuple[dict, dict[str, float]]:
    """(datos, confianza por campo). Un campo ausente no aparece en las confianzas."""
    x = _Lectura(texto)
    for paso in (_clave, _cabecera, _totales, _items):
        paso(x)
    if x.datos["items"]:
        x.confianzas["items"] = MEDIA
    return d.normalizar(x.datos), x.confianzas
