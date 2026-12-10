from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_ph = PasswordHasher()


def hashear(contrasena: str) -> str:
    return _ph.hash(contrasena)


def verificar(hash_guardado: str, contrasena: str) -> bool:
    try:
        return _ph.verify(hash_guardado, contrasena)
    except (VerificationError, InvalidHashError):
        return False


# Hash falso para igualar el tiempo de respuesta cuando el correo no existe.
HASH_FALSO = _ph.hash("contrasena-falsa-para-igualar-tiempos")
