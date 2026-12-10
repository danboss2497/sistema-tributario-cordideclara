"""Abrir un PDF o una imagen con límites (RF-OCR-01/06): páginas, píxeles, capa de texto y vista previa.

PDFium no admite varios hilos a la vez (la web y la cola comparten proceso): todo su uso va bajo un candado.
"""
import io
import re
import threading

import pypdfium2 as pdfium
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_PIXELES = 40_000_000          # una foto de 40 MP; más es un archivo preparado para agotar la memoria
MAX_TEXTO = 30_000
ESCALA_MAXIMA = 4.0
_candado = threading.Lock()


class ArchivoIlegible(ValueError):
    """El archivo no se puede abrir o excede un límite. El mensaje se muestra al usuario."""


def nombre_seguro(nombre: str) -> str:
    """Solo para que el usuario reconozca su archivo (nunca se usa como ruta)."""
    base = re.split(r"[\\/]", nombre or "")[-1]
    return re.sub(r"[\x00-\x1f\x7f<>:\"|?*]+", " ", base).strip(" .")[:120] or "archivo"


# ------------------------------------------------------------------ imágenes
def _abrir_imagen(contenido: bytes) -> Image.Image:
    try:
        original = Image.open(io.BytesIO(contenido), formats=("PNG", "JPEG"))
        ancho, alto = original.size                      # se sabe sin descomprimir la imagen
        if ancho * alto <= MAX_PIXELES:
            original.load()
            imagen = ImageOps.exif_transpose(original)   # las fotos del teléfono vienen giradas
            if imagen.mode in ("RGBA", "LA", "PA") or "transparency" in imagen.info:
                fondo = Image.new("RGBA", imagen.size, "white")
                fondo.alpha_composite(imagen.convert("RGBA"))
                imagen = fondo
            return imagen.convert("RGB")
    except Image.DecompressionBombError:
        pass
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        raise ArchivoIlegible("La imagen está dañada o no se puede abrir.") from None
    raise ArchivoIlegible("La imagen tiene demasiados píxeles (máximo 40 megapíxeles).")


# ------------------------------------------------------------------ PDF
def _abrir_pdf(contenido: bytes) -> pdfium.PdfDocument:
    try:
        return pdfium.PdfDocument(contenido)
    except pdfium.PdfiumError:
        raise ArchivoIlegible("El PDF está dañado o protegido con contraseña.") from None


def abrir(tipo: str, contenido: bytes, max_paginas: int) -> tuple[int, str]:
    """(número de páginas, capa de texto). Valida que el archivo se pueda abrir y respete los límites."""
    if tipo != "pdf":
        _abrir_imagen(contenido)
        return 1, ""
    with _candado:
        pdf = _abrir_pdf(contenido)
        try:
            paginas = len(pdf)
            if not 1 <= paginas <= max_paginas:
                raise ArchivoIlegible(f"El PDF tiene {paginas} páginas; el máximo es {max_paginas}.")
            texto = "\n".join(pdf[i].get_textpage().get_text_bounded() for i in range(paginas))
        except pdfium.PdfiumError:
            raise ArchivoIlegible("El PDF está dañado y no se puede leer.") from None
        finally:
            pdf.close()
    return paginas, texto[:MAX_TEXTO]


def _renderizar(pagina, lado_maximo: int) -> Image.Image:
    ancho, alto = pagina.get_size()
    if ancho <= 0 or alto <= 0:
        raise ArchivoIlegible("El PDF tiene una página sin tamaño.")
    escala = min(lado_maximo / max(ancho, alto), ESCALA_MAXIMA)
    return pagina.render(scale=escala).to_pil().convert("RGB")


def imagenes(tipo: str, contenido: bytes, lado_maximo: int, solo: int | None = None) -> list[Image.Image]:
    """Cada página como imagen de, como mucho, `lado_maximo` píxeles de lado. `solo`: índice de una página."""
    if tipo != "pdf":
        if solo not in (None, 0):
            raise ArchivoIlegible("Esa página no existe.")
        imagen = _abrir_imagen(contenido)
        imagen.thumbnail((lado_maximo, lado_maximo))
        return [imagen]
    with _candado:
        pdf = _abrir_pdf(contenido)
        try:
            if solo is not None and not 0 <= solo < len(pdf):
                raise ArchivoIlegible("Esa página no existe.")
            indices = range(len(pdf)) if solo is None else [solo]
            return [_renderizar(pdf[i], lado_maximo) for i in indices]
        except pdfium.PdfiumError:
            raise ArchivoIlegible("El PDF está dañado y no se puede mostrar.") from None
        finally:
            pdf.close()


def a_jpeg(imagen: Image.Image, calidad: int = 85) -> bytes:
    salida = io.BytesIO()
    imagen.save(salida, "JPEG", quality=calidad)
    return salida.getvalue()
