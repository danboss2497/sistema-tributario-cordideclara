"""RF-SEG-02: archivos subidos (XML, PDF, imágenes) guardados CIFRADOS en disco.

Se guardan con un nombre aleatorio (no el original) dentro de FILES_DIR. El nombre original
lo conservará el registro del documento en la base de datos (fases siguientes).
"""
import secrets
from pathlib import Path

from app.config import settings
from app.security.cifrado import cifrar_bytes, descifrar_bytes

MAX_BYTES = 10 * 1024 * 1024  # 10 MB por archivo


def _ruta(nombre: str) -> Path:
    base = settings.FILES_DIR.resolve()
    ruta = (base / nombre).resolve()
    if base not in ruta.parents:  # evita rutas tipo ../../
        raise ValueError("Nombre de archivo no válido.")
    return ruta


def guardar_cifrado(contenido: bytes) -> str:
    """Cifra y guarda; devuelve el identificador (nombre en disco) para localizarlo luego."""
    if len(contenido) > MAX_BYTES:
        raise ValueError("El archivo supera el tamaño máximo permitido (10 MB).")
    settings.FILES_DIR.mkdir(parents=True, exist_ok=True)
    nombre = secrets.token_hex(16) + ".enc"
    _ruta(nombre).write_bytes(cifrar_bytes(contenido))
    return nombre


def leer_descifrado(nombre: str) -> bytes:
    return descifrar_bytes(_ruta(nombre).read_bytes())


def eliminar(nombre: str) -> None:
    _ruta(nombre).unlink(missing_ok=True)
