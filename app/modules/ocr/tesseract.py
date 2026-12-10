"""OCR local opcional con Tesseract (gratis, sin enviar nada fuera). Se usa solo si está instalado.

Instalación en Windows: ver README («OCR local»). OCR_TESSERACT_CMD=no lo desactiva.
"""
import io
import shutil
import subprocess
from pathlib import Path

from PIL import Image

from app.config import settings

RUTAS_USUALES = (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                 r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe")
ESPERA_SEGUNDOS = 60


def ejecutable() -> str | None:
    configurado = settings.OCR_TESSERACT_CMD
    if configurado.lower() == "no":
        return None
    if configurado:
        return configurado if Path(configurado).is_file() else None
    return shutil.which("tesseract") or next((r for r in RUTAS_USUALES if Path(r).is_file()), None)


def _ejecutar(programa: str, imagen_png: bytes, idioma: str) -> str | None:
    orden = [programa, "stdin", "stdout", "--psm", "6"] + (["-l", idioma] if idioma else [])
    try:
        r = subprocess.run(orden, input=imagen_png, capture_output=True, timeout=ESPERA_SEGUNDOS, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None


def leer(paginas: list[Image.Image]) -> str:
    """Texto reconocido; vacío si no está instalado o falla. Sin intérprete de órdenes: no hay inyección."""
    programa = ejecutable()
    if programa is None:
        return ""
    textos = []
    for imagen in paginas:
        salida = io.BytesIO()
        imagen.convert("L").save(salida, "PNG")
        texto = _ejecutar(programa, salida.getvalue(), settings.OCR_TESSERACT_IDIOMA)
        if texto is None:        # p. ej. no está instalado el idioma «spa»: se intenta con el predeterminado
            texto = _ejecutar(programa, salida.getvalue(), "")
        textos.append(texto or "")
    return "\n".join(textos)
