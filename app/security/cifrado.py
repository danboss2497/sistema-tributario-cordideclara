"""RF-SEG-02: cifrado en reposo con Fernet (AES-128-CBC + HMAC). La clave viene de ENCRYPTION_KEY."""
from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.config import settings


class CifradoNoConfigurado(RuntimeError):
    """Falta ENCRYPTION_KEY o no es válida. El mensaje NUNCA incluye la clave."""


def _fernet() -> MultiFernet:
    claves = [k.strip() for k in settings.ENCRYPTION_KEY.split(",") if k.strip()]
    if not claves:
        raise CifradoNoConfigurado(
            "Falta la clave de cifrado (ENCRYPTION_KEY). Genere una con "
            "'python -m scripts.generar_clave' y colóquela en el archivo .env.")
    try:
        return MultiFernet([Fernet(k.encode()) for k in claves])
    except (ValueError, TypeError):
        raise CifradoNoConfigurado("ENCRYPTION_KEY no es una clave Fernet válida. "
                                   "Genere una con 'python -m scripts.generar_clave'.") from None


def cifrar_texto(texto: str) -> str:
    return _fernet().encrypt(texto.encode("utf-8")).decode("ascii")


def descifrar_texto(cifrado: str) -> str:
    try:
        return _fernet().decrypt(cifrado.encode("ascii")).decode("utf-8")
    except InvalidToken:
        raise CifradoNoConfigurado("No se pudo descifrar: la clave de cifrado no coincide con la usada al guardar.") from None


def cifrar_bytes(datos: bytes) -> bytes:
    return _fernet().encrypt(datos)


def descifrar_bytes(datos: bytes) -> bytes:
    try:
        return _fernet().decrypt(datos)
    except InvalidToken:
        raise CifradoNoConfigurado("No se pudo descifrar el archivo: clave incorrecta o archivo alterado.") from None


def cifrado_disponible() -> bool:
    try:
        _fernet()
        return True
    except CifradoNoConfigurado:
        return False
