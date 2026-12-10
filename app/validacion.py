"""Validación de los campos del registro y del inicio de sesión."""
import re

from email_validator import EmailNotValidError, validate_email


def normalizar_correo(correo: str) -> tuple[str | None, str | None]:
    try:
        r = validate_email(correo.strip(), check_deliverability=False)
        return r.normalized.lower(), None
    except EmailNotValidError:
        return None, "Ingrese un correo electrónico válido (ejemplo: nombre@dominio.com)."


def validar_contrasena(contrasena: str) -> str | None:
    if len(contrasena) < 8:
        return "La contraseña debe tener al menos 8 caracteres."
    if len(contrasena) > 128:
        return "La contraseña no puede superar los 128 caracteres."
    if not re.search(r"[A-Za-z]", contrasena) or not re.search(r"\d", contrasena):
        return "La contraseña debe combinar letras y números."
    return None


def validar_registro(nombre: str, correo: str, contrasena: str, confirmar: str):
    """Devuelve (correo_normalizado, errores: dict campo -> mensaje)."""
    errores: dict[str, str] = {}
    nombre = nombre.strip()
    if len(nombre) < 3:
        errores["nombre"] = "Ingrese su nombre completo (mínimo 3 caracteres)."
    elif len(nombre) > 120:
        errores["nombre"] = "El nombre es demasiado largo."
    correo_n, err = normalizar_correo(correo)
    if err:
        errores["correo"] = err
    err = validar_contrasena(contrasena)
    if err:
        errores["contrasena"] = err
    elif contrasena != confirmar:
        errores["confirmar"] = "Las contraseñas no coinciden."
    return correo_n, errores
