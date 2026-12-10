"""RF-REG-06: archivo de respaldo (PDF o imagen) de un registro manual, cifrado en reposo (RF-SEG-02).

Se comprueban la extensión Y la firma real del contenido. En disco queda con nombre aleatorio, fuera de `static`;
el nombre que puso el usuario no se guarda.
"""
from app.config import settings
from app.security import archivos

# extensión → (tipo guardado, firma al inicio del archivo, tipo MIME)
_TIPOS = {
    "pdf": ("pdf", b"%PDF-", "application/pdf"),
    "png": ("png", b"\x89PNG\r\n\x1a\n", "image/png"),
    "jpg": ("jpg", b"\xff\xd8\xff", "image/jpeg"),
    "jpeg": ("jpg", b"\xff\xd8\xff", "image/jpeg"),
}
MIME = {tipo: mime for tipo, _, mime in _TIPOS.values()}


class AdjuntoInvalido(ValueError):
    pass


def maximo_bytes() -> int:
    return int(settings.REG_ADJUNTO_MAX_MB * 1024 * 1024)


def validar(nombre_original: str, contenido: bytes, *, maximo_mb: float | None = None) -> str:
    """Devuelve el tipo (pdf | png | jpg) o lanza AdjuntoInvalido."""
    maximo_mb = maximo_mb or settings.REG_ADJUNTO_MAX_MB
    extension = (nombre_original or "").rsplit(".", 1)[-1].lower()
    if extension not in _TIPOS:
        raise AdjuntoInvalido("El respaldo debe ser un PDF o una imagen (.pdf, .png, .jpg).")
    if not contenido:
        raise AdjuntoInvalido("El archivo de respaldo está vacío.")
    if len(contenido) > int(maximo_mb * 1024 * 1024):
        raise AdjuntoInvalido(f"El respaldo supera el tamaño máximo ({maximo_mb:g} MB).")
    tipo, firma, _ = _TIPOS[extension]
    if not contenido.startswith(firma):
        raise AdjuntoInvalido(f"El contenido no corresponde a un archivo .{extension}.")
    return tipo


def guardar(nombre_original: str, contenido: bytes) -> tuple[str, str]:
    """(nombre aleatorio en disco, tipo). El contenido queda cifrado."""
    tipo = validar(nombre_original, contenido)
    return archivos.guardar_cifrado(contenido), tipo


def borrar(nombre: str | None) -> None:
    if nombre:
        try:
            archivos.eliminar(nombre)
        except (OSError, ValueError):
            pass
