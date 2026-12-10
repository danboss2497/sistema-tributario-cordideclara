"""Dos protecciones para todas las respuestas y peticiones, como capas ASGI:

- Cabeceras de seguridad (sin marcos ajenos, sin adivinar tipos, solo recursos propios, sin caché en las páginas).
- Tope del tamaño de la petición ANTES de recibirla entera (también en envíos por partes, sin Content-Length). Sin
  sesión iniciada solo se admiten peticiones pequeñas; las rutas con archivos tienen su propio tope.
"""
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import PlainTextResponse

from app.config import settings

MB = 1024 * 1024
LIMITE_NORMAL = 2 * MB
MUY_GRANDE = "La petición supera el tamaño máximo permitido."
# Sin JavaScript en línea (ni atributos onclick/onsubmit): las confirmaciones usan data-confirmar y app.js.
# style-src admite style="" porque las barras de progreso y los gráficos calculan su tamaño en la plantilla.
POLITICA = ("default-src 'self'; script-src 'self'; script-src-attr 'none'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


class CabecerasDeSeguridad:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def enviar(mensaje):
            if mensaje["type"] == "http.response.start":
                h = MutableHeaders(scope=mensaje)
                h.setdefault("X-Content-Type-Options", "nosniff")
                h.setdefault("X-Frame-Options", "DENY")
                h.setdefault("Referrer-Policy", "same-origin")
                h.setdefault("Content-Security-Policy", POLITICA)      # los archivos subidos ya traen la suya
                if not scope["path"].startswith("/static/"):
                    h.setdefault("Cache-Control", "no-store")
                if settings.COOKIE_SECURE:
                    h.setdefault("Strict-Transport-Security", "max-age=31536000")
            await send(mensaje)

        await self.app(scope, receive, enviar)


def limite_de(ruta: str, con_sesion: bool) -> int:
    if not con_sesion:
        return LIMITE_NORMAL
    if ruta == "/sincronizacion-sri/xml":
        from app.routers import sincronizacion
        return sincronizacion.MAX_TOTAL_SUBIDA + 10 * MB
    if ruta == "/sincronizacion-sri/claves":
        return 6 * MB
    if ruta.rstrip("/") == "/facturas-escaneadas":
        return int((settings.OCR_MAX_MB * settings.OCR_MAX_ARCHIVOS_LOTE + 5) * MB)
    if ruta.startswith("/registro-manual"):       # holgado: el aviso amable de cada pantalla sale antes
        return int((max(settings.REG_ADJUNTO_MAX_MB, settings.REG_EXCEL_MAX_MB) * 2 + 2) * MB)
    return LIMITE_NORMAL


class LimiteDeCuerpo:
    """Va DENTRO de la capa de sesión (necesita saber si hay un usuario)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limite = limite_de(scope["path"], bool(scope.get("session", {}).get("usuario_id")))
        declarado = dict(scope["headers"]).get(b"content-length", b"")
        if declarado.isdigit() and int(declarado) > limite:
            await PlainTextResponse(MUY_GRANDE, status_code=413)(scope, receive, send)
            return
        recibidos = 0

        async def contar():
            nonlocal recibidos
            mensaje = await receive()
            if mensaje["type"] == "http.request":
                recibidos += len(mensaje.get("body", b""))
                if recibidos > limite:
                    raise HTTPException(413, MUY_GRANDE)
            return mensaje

        await self.app(scope, contar, send)
