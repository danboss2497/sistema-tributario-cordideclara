"""RF-OCR-02: forma de los datos de una factura leída. Todo es texto, tal como se muestra y corrige en el formulario;
la conversión y las reglas se aplican al validar (revision.py)."""
import re
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

from app.modules.registro import validaciones as v
from app.modules.sri import clave_acceso as ca

# campo → (etiqueta, largo máximo)
CAMPOS = {
    "emisor_ruc": ("RUC del emisor", 20),
    "emisor_razon_social": ("Razón social del emisor", 300),
    "emisor_actividad": ("Actividad del emisor (opcional, ayuda a clasificar)", 200),
    "numero": ("Número de factura", 20),
    "fecha_emision": ("Fecha de emisión", 20),
    "numero_autorizacion": ("Número de autorización", 60),
    "clave_acceso": ("Clave de acceso (49 dígitos)", 60),
    "receptor_identificacion": ("Identificación del cliente", 20),
    "receptor_nombre": ("Nombre del cliente", 300),
    "subtotal": ("Subtotal (sin impuestos)", 24),
    "iva": ("IVA", 24),
    "ice": ("ICE u otros impuestos (si hay)", 24),
    "propina": ("Propina o servicio (si hay)", 24),
    "total": ("Total", 24),
    "forma_pago": ("Forma de pago", 60),
}
CAMPOS_ITEM = {"descripcion": 500, "cantidad": 24, "precio_unitario": 24, "subtotal": 24}
_TEXTO_LIBRE = ("emisor_razon_social", "emisor_actividad", "receptor_nombre", "forma_pago", "descripcion")
MAX_ITEMS = 100


def _limpiar(campo: str, valor: object, largo: int) -> str:
    """El texto libre pierde caracteres de control e inicios de fórmula; los demás campos se conservan tal cual
    (un «-5» no debe convertirse en «5»: se rechaza al validar)."""
    t = "" if valor is None else str(valor)
    if campo in _TEXTO_LIBRE:
        return v.texto_seguro(t)[:largo]
    return re.sub(r"[\x00-\x1f\x7f]+", " ", t).strip()[:largo]


def normalizar(origen: Mapping) -> dict:
    """Diccionario completo y saneado; las líneas vacías se descartan."""
    datos = {c: _limpiar(c, origen.get(c), largo) for c, (_, largo) in CAMPOS.items()}
    items = []
    for fila in list(origen.get("items") or [])[:MAX_ITEMS + 1]:
        item = {c: _limpiar(c, fila.get(c), largo) for c, largo in CAMPOS_ITEM.items()}
        if any(item.values()):
            items.append(item)
    datos["items"] = items
    return datos


def vacio() -> dict:
    return normalizar({})


def esta_vacio(datos: dict) -> bool:
    return not datos.get("items") and not any(datos.get(c) for c in CAMPOS)


AVISO_CLAVE = ("La clave de acceso leída no es válida (49 dígitos con dígito verificador) y se dejó vacía: "
               "escríbala a mano mirando la imagen, o déjela vacía.")


def _es_clave(texto: str) -> bool:
    try:
        ca.validar(texto)
    except ca.ClaveInvalida:
        return False
    return True


def depurar_clave(datos: dict, confianzas: dict) -> bool:
    """Quita una clave mal leída (nunca se completa ni se corrige sola). En la autorización solo se quita lo que
    intenta ser una clave (más de 37 dígitos): las de 10 y 37 dígitos son otra cosa. Devuelve si quitó algo."""
    quitada = False
    for campo in ("clave_acceso", "numero_autorizacion"):
        compacta = re.sub(r"\s+", "", datos[campo])
        if campo == "numero_autorizacion" and not (compacta.isdigit() and len(compacta) > 37):
            continue
        if compacta and not _es_clave(compacta):
            datos[campo] = ""
            confianzas.pop(campo, None)
            quitada = True
        else:
            datos[campo] = compacta
    return quitada


def importe(texto: str) -> Decimal | None:
    try:
        d = Decimal(texto)
    except (InvalidOperation, TypeError):
        return None
    return d if d.is_finite() else None


def tolerancia_de_items(cuantos: int) -> Decimal:
    """Cada línea puede traer su propio redondeo: un centavo por línea (mínimo dos)."""
    return v.CENTAVO * max(2, cuantos)


def completo(datos: dict) -> bool:
    """¿La lectura basta por sí sola? (si no, conviene un motor mejor). Datos clave, ítems y montos que cuadran."""
    if not all(datos[c] for c in ("emisor_ruc", "numero", "fecha_emision", "subtotal", "total")) or not datos["items"]:
        return False
    subtotal, iva, total = importe(datos["subtotal"]), importe(datos["iva"] or "0"), importe(datos["total"])
    aparte = [importe(datos["ice"] or "0"), importe(datos["propina"] or "0")]
    if None in (subtotal, iva, total, *aparte) or abs(subtotal + iva + sum(aparte) - total) > v.CENTAVO:
        return False
    sumas = [importe(i["subtotal"]) for i in datos["items"]]
    return None not in sumas and abs(sum(sumas) - subtotal) <= tolerancia_de_items(len(sumas))
