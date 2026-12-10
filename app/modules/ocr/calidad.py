"""RF-OCR-06: calidad de la imagen, comprobada en su equipo ANTES de gastar en la IA.

Se rechaza solo lo claramente inservible (los umbrales son conservadores: ante la duda se advierte).
El usuario puede «Reprocesar» pidiendo ignorar la comprobación.
"""
from dataclasses import dataclass, field

from PIL import Image, ImageFilter

LADO_MINIMO_RECHAZO, LADO_MINIMO_AVISO = 350, 700     # píxeles del lado corto
BRILLO_MINIMO = 55                                    # 0 (negro) a 255 (blanco)
TINTA_MINIMA = 0.002                                  # fracción de píxeles distintos del fondo
NITIDEZ_RECHAZO, NITIDEZ_AVISO = 20, 60               # fuerza de los bordes más marcados
PERCENTIL_BORDES = 0.999                              # alto: una hoja con poco texto no debe parecer borrosa
_LAPLACIANO = (0, 1, 0, 1, -4, 1, 0, 1, 0)


@dataclass
class Calidad:
    rechazo: str | None = None
    avisos: list[str] = field(default_factory=list)


def _percentil(histograma: list[int], fraccion: float) -> int:
    objetivo, acumulado = sum(histograma) * fraccion, 0
    for valor, cuantos in enumerate(histograma):
        acumulado += cuantos
        if acumulado >= objetivo:
            return valor
    return len(histograma) - 1


def medir(imagen: Image.Image) -> tuple[float, float, int]:
    """(brillo medio, fracción de «tinta», nitidez)."""
    gris = imagen.convert("L")
    gris.thumbnail((1200, 1200))
    h = gris.histogram()
    total = sum(h)
    brillo = sum(v * n for v, n in enumerate(h)) / total
    fondo = _percentil(h, 0.5)
    tinta = sum(n for v, n in enumerate(h) if abs(v - fondo) > 50) / total
    bordes = []
    for signo in (1, -1):                              # el filtro recorta negativos: se mide en los dos sentidos
        nucleo = ImageFilter.Kernel((3, 3), [signo * x for x in _LAPLACIANO], scale=1)
        recorte = (1, 1, gris.width - 1, gris.height - 1)   # el marco del filtro no cuenta
        bordes.append(_percentil(gris.filter(nucleo).crop(recorte).histogram(), PERCENTIL_BORDES))
    return brillo, tinta, max(bordes)


def evaluar(imagen: Image.Image) -> Calidad:
    ancho, alto = imagen.size
    corto = min(ancho, alto)
    if corto < LADO_MINIMO_RECHAZO:
        return Calidad(f"Resolución demasiado baja ({ancho}×{alto} píxeles). Acerque la cámara o escanee a 200 ppp "
                       "o más.")
    brillo, tinta, nitidez = medir(imagen)
    if brillo < BRILLO_MINIMO:
        return Calidad("La imagen está muy oscura. Tome la foto con más luz.")
    if tinta < TINTA_MINIMA:
        return Calidad("La página parece en blanco o no tiene contraste suficiente para leerla.")
    if nitidez < NITIDEZ_RECHAZO:
        return Calidad("La imagen está borrosa (ilegible). Sujete firme la cámara y enfoque antes de tomar la foto.")
    avisos = []
    if corto < LADO_MINIMO_AVISO:
        avisos.append(f"Resolución baja ({ancho}×{alto} píxeles): revise con cuidado cada dato.")
    if nitidez < NITIDEZ_AVISO:
        avisos.append("La imagen está poco nítida: revise con cuidado cada dato.")
    return Calidad(avisos=avisos)
