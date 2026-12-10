import secrets

from fastapi import HTTPException, Request


def token_csrf(request: Request) -> str:
    """Devuelve (y crea si falta) el token CSRF de la sesión actual."""
    if "csrf" not in request.session:
        request.session["csrf"] = secrets.token_urlsafe(32)
    return request.session["csrf"]


def validar_csrf(request: Request, recibido: str | None) -> None:
    esperado = request.session.get("csrf")
    if not esperado or not recibido or not secrets.compare_digest(esperado, recibido):
        raise HTTPException(status_code=403, detail="Solicitud no válida (token CSRF). Recargue la página.")
