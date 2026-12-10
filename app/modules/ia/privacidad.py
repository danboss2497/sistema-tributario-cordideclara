"""RF-IA-01 / RF-IA-10: lo ÚNICO que sale hacia la IA.

Se envía: razón social del proveedor y, por cada línea, descripción, valor sin impuestos e IVA.
NO se envía: clave de acceso, número, fecha ni autorización del comprobante, RUC del emisor, nombre ni
identificación del receptor/contribuyente, códigos de producto, correos, direcciones ni teléfonos.
La actividad del proveedor se incluye solo cuando se conoce (XML con ese campo adicional, lectura del escaneo o
escrita por el usuario): no se inventa. La persona beneficiaria (Vivienda) nunca se envía.

El saneado de las descripciones es de mejor esfuerzo: enmascara patrones reconocibles, no entiende el texto.
"""
import re
import unicodedata

from app.models.documento import Documento

MAX_DESCRIPCION = 300

_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
_CORREO = re.compile(r"[\w.+-]+\s*@\s*[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"\b(?:https?://|www\.)\S+", re.IGNORECASE)
# Etiquetas tras las que suele venir un dato de una persona o un domicilio: se corta desde ahí.
_ETIQUETAS = re.compile(
    r"\b(paciente|alumn[oa]|estudiante|representante|cliente|beneficiari[oa]|titular|propietari[oa]|"
    r"direcci[oó]n|domicilio|tel[eé]fono|telf?|celular|c[eé]dula|ruc|placa|nombres?|sra?|srta)\b\.?\s*[:=#].*$",
    re.IGNORECASE)
# 7 o más dígitos (con espacios, puntos o guiones): cédulas, RUC, teléfonos, claves, números de cuenta.
_NUMERO_LARGO = re.compile(r"\+?\d(?:[\s().\-]?\d){6,}")
_TIPO_SOCIEDAD = re.compile(r"[\s,]+(?:s\.?\s?a\.?(?:\s?s\.?)?|c[ií]a\.?(?:\s*ltda\.?)?|ltda\.?)\s*$", re.IGNORECASE)


def _sin_tildes(texto: str) -> str:
    """Quita tildes conservando el número de caracteres (para poder cortar en las mismas posiciones)."""
    return "".join(unicodedata.normalize("NFD", ch)[0] for ch in texto)


def _ocultar(texto: str, terminos: list[str]) -> str:
    """Reemplaza cada término (sin distinguir mayúsculas ni tildes, como palabra completa) por [DATO]."""
    for t in terminos:
        patron = re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, _sin_tildes(t).split())) + r"(?!\w)",
                            re.IGNORECASE)
        base = _sin_tildes(texto)
        for m in reversed(list(patron.finditer(base))):
            texto = texto[:m.start()] + "[DATO]" + texto[m.end():]
    return texto


def sanear(texto: str, terminos_privados: list[str] | None = None, maximo: int = MAX_DESCRIPCION) -> str:
    t = unicodedata.normalize("NFC", texto or "")
    t = _CONTROL.sub(" ", t)
    t = _CORREO.sub("[CORREO]", t)
    t = _URL.sub("[URL]", t)
    if terminos_privados:
        t = _ocultar(t, terminos_privados)
    t = _ETIQUETAS.sub(r"\1 [DATO]", t)
    t = _NUMERO_LARGO.sub("[NUM]", t)
    return re.sub(r"\s+", " ", t).strip()[:maximo]


def terminos_privados(doc: Documento) -> list[str]:
    """Nombres e identificaciones del receptor y del contribuyente, para borrarlos si aparecen en un texto."""
    c = doc.contribuyente
    terminos: set[str] = set()
    persona_natural = c is not None and c.tipo == "natural"
    for nombre in (doc.receptor_nombre, c.nombre if c else None, doc.beneficiario):
        if not nombre or len(nombre.strip()) < 3:
            continue
        terminos.add(nombre.strip())
        sin_sufijo = _TIPO_SOCIEDAD.sub("", nombre.strip())   # «Comercial Andina» sin el «S.A.»
        if len(sin_sufijo) >= 5:
            terminos.add(sin_sufijo)
        if persona_natural:  # también cada nombre o apellido por separado
            terminos |= {p for p in re.findall(r"[^\W\d_]+", nombre) if len(p) >= 3}
    for ident in (doc.receptor_identificacion, c.identificacion if c else None):
        if ident and len(ident) >= 6:
            terminos.add(ident)
    return sorted(terminos, key=len, reverse=True)  # primero los más largos


def construir_carga(doc: Documento, lineas: list, actividad: str | None = None) -> dict:
    """Arma el contenido a enviar. `lineas` son DocumentoItem; `n` es solo la posición dentro de la petición."""
    privados = terminos_privados(doc)
    carga: dict = {"proveedor": sanear(doc.emisor_razon_social, privados, 200)}
    if actividad:
        carga["actividad"] = sanear(actividad, privados, 200)
    carga["items"] = [{"n": n, "descripcion": sanear(it.descripcion, privados) or "(sin descripción)",
                       "valor": f"{it.base_imponible:.2f}", "iva": f"{it.iva_valor:.2f}"}
                      for n, it in enumerate(lineas, 1)]
    return carga
