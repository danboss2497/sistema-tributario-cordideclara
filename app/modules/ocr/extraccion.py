"""RF-OCR-02/06: decide cómo leer un archivo, siempre empezando por lo más barato.

1. Capa de texto del PDF (gratis). 2. Calidad de la imagen (gratis): lo inservible se rechaza sin gastar.
3. Tesseract local, si está instalado (gratis). 4. Visión de OpenAI, solo si lo anterior no bastó, el motor lo
permite, el usuario autorizó el envío y no se superó ningún tope.
"""
from collections.abc import Callable
from dataclasses import dataclass, field

from app.config import settings
from app.modules.ia import cliente
from app.modules.ia.esquemas import RespuestaInvalida
from app.modules.ia.servicio import LimiteAlcanzado
from app.modules.ocr import calidad, lectura, tesseract, texto, vision
from app.modules.ocr import datos as d

MIN_TEXTO = 40                       # menos caracteres en un PDF = es un escaneo (solo imagen)
LADO_LECTURA = 2200                  # píxeles para Tesseract y para medir la calidad


@dataclass(frozen=True)
class Opciones:
    forzar_vision: bool = False      # el usuario pidió leer con la IA
    detalle: str = ""                # low | high; vacío = OCR_DETALLE
    omitir_calidad: bool = False


@dataclass
class Extraccion:
    estado: str                      # por_revisar | rechazado | error
    datos: dict = field(default_factory=d.vacio)
    confianzas: dict = field(default_factory=dict)
    confianza: float | None = None
    motor: str = "manual"
    avisos: list[str] = field(default_factory=list)
    motivo: str = ""
    paginas: int = 0


def _confianza_general(confianzas: dict) -> float:
    """La menor de los datos clave; un dato que falta vale 0."""
    return min(confianzas.get(c, 0.0) for c in ("emisor_ruc", "numero", "fecha_emision", "subtotal", "total", "items"))


def _de_texto(contenido_texto: str, motor: str) -> Extraccion | None:
    datos, confianzas = texto.interpretar(contenido_texto)
    avisos = [d.AVISO_CLAVE] if d.depurar_clave(datos, confianzas) else []
    if d.esta_vacio(datos):
        return None
    return Extraccion("por_revisar", datos, confianzas, _confianza_general(confianzas), motor, avisos)


def _calidad(tipo: str, contenido: bytes) -> calidad.Calidad:
    """Un PDF se rechaza solo si TODAS sus páginas son inservibles."""
    evaluaciones = [calidad.evaluar(x) for x in lectura.imagenes(tipo, contenido, LADO_LECTURA)]
    buenas = [e for e in evaluaciones if not e.rechazo]
    return buenas[0] if buenas else evaluaciones[0]


def _con_vision(tipo: str, contenido: bytes, clave: Callable[[], str], gasto, detalle: str) -> Extraccion:
    secreto = clave()
    cuerpo, estimados = vision.preparar(lectura.imagenes(tipo, contenido, settings.OCR_LADO_MAXIMO), detalle)
    intentos = [0]

    def antes_de_intentar():
        if intentos[0]:
            gasto.anotar(0, 0, "ocr_fallida")        # el intento anterior no tuvo respuesta
        gasto.exigir(estimados)
        intentos[0] += 1

    try:
        r = cliente.llamar(secreto, cuerpo, antes_de_intentar)
    except cliente.ErrorIA:
        gasto.anotar(0, 0, "ocr_fallida")
        raise
    try:
        datos, confianzas, general, ilegible = vision.interpretar(r.texto)
    except RespuestaInvalida:
        gasto.anotar(r.tokens_entrada, r.tokens_salida, "ocr_invalida")
        raise
    gasto.anotar(r.tokens_entrada, r.tokens_salida, "ocr")
    if ilegible and not (datos["total"] or datos["numero"]):
        return Extraccion("rechazado", motivo=f"La IA no pudo leer el documento: {ilegible}.", motor="vision")
    avisos = [f"La IA advierte problemas de lectura: {ilegible}."] if ilegible else []
    if d.depurar_clave(datos, confianzas):
        avisos.append(d.AVISO_CLAVE)
    if detalle == "low":
        avisos.append("Lectura con visión en detalle BAJO (barata): la letra pequeña puede leerse mal. Revise cada "
                      "dato; si hay errores, use «Reprocesar» con detalle alto.")
    return Extraccion("por_revisar", datos, confianzas, general, "vision", avisos)


def _mejor_que_nada(parcial: Extraccion | None, avisos: list[str], motivo: str = "") -> Extraccion:
    r = parcial or Extraccion("por_revisar")
    if motivo:
        r.estado, r.motivo = "error", motivo
    r.avisos = avisos + r.avisos + [("La lectura quedó incompleta: complete y revise los datos." if parcial else
                          "No se reconoció texto automáticamente: complete los datos mirando la imagen, o reprocese.")]
    return r


def extraer(tipo: str, contenido: bytes, *, autorizo_ia: bool, clave: Callable[[], str], gasto,
            opciones: Opciones = Opciones()) -> Extraccion:
    """`clave` entrega la clave de OpenAI; `gasto` comprueba los topes y anota cada llamada (limites.Gasto)."""
    try:
        paginas, capa = lectura.abrir(tipo, contenido, settings.OCR_MAX_PAGINAS)
        resultado = _extraer(tipo, contenido, capa, autorizo_ia, clave, gasto, opciones)
    except lectura.ArchivoIlegible as e:
        return Extraccion("rechazado", motivo=str(e))
    resultado.paginas = paginas
    return resultado


def _extraer(tipo: str, contenido: bytes, capa: str, autorizo_ia: bool, clave, gasto,
             opciones: Opciones) -> Extraccion:
    hay_texto = len(capa.strip()) >= MIN_TEXTO
    forzar = opciones.forzar_vision and settings.OCR_MOTOR != "local"
    parcial, avisos = None, []

    if hay_texto:
        parcial = _de_texto(capa, "texto_pdf")
        if parcial and d.completo(parcial.datos) and not forzar:
            return parcial
    elif not opciones.omitir_calidad:
        evaluacion = _calidad(tipo, contenido)
        if evaluacion.rechazo:
            return Extraccion("rechazado", motivo=evaluacion.rechazo)
        avisos += evaluacion.avisos

    if not hay_texto and not forzar and settings.OCR_MOTOR != "vision" and tesseract.ejecutable():
        local = _de_texto(tesseract.leer(lectura.imagenes(tipo, contenido, LADO_LECTURA)), "ocr_local")
        if local and d.completo(local.datos):
            local.avisos = avisos + local.avisos
            return local
        parcial = local

    if settings.OCR_MOTOR == "local":
        return _mejor_que_nada(parcial, avisos)
    if not autorizo_ia:
        return _mejor_que_nada(parcial, avisos + ["No se envió a OpenAI: no se autorizó el envío de la imagen."])
    try:
        resultado = _con_vision(tipo, contenido, clave, gasto, opciones.detalle or settings.OCR_DETALLE)
    except LimiteAlcanzado as e:
        return _mejor_que_nada(parcial, avisos, str(e))
    except cliente.ErrorIA as e:
        return _mejor_que_nada(parcial, avisos, e.mensaje)
    except RespuestaInvalida as e:
        return _mejor_que_nada(parcial, avisos, f"{e} Se descartó la respuesta.")
    resultado.avisos = avisos + resultado.avisos
    return resultado
