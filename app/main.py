from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.config import BASE_DIR, settings
from app import models  # noqa: F401
from app.migraciones import aplicar_migraciones
from app.modules import respaldo_auto
from app.modules.ia import cola as cola_ia
from app.modules.ocr import cola as cola_ocr
from app.modules.sri import trabajos
from app.routers import (auth, configuracion, contribuyentes, documentos, escaneadas, ia, pantallas, registro,
                         reportes, sincronizacion)
from app.security.http import CabecerasDeSeguridad, LimiteDeCuerpo
from app.security.sesion import AccesoDenegado, RedirigirALogin


@asynccontextmanager
async def lifespan(app: FastAPI):
    aplicar_migraciones()  # Alembic: crea/actualiza las tablas al iniciar
    trabajos.iniciar()     # planificador de sincronizaciones y recuperación tras un reinicio
    cola_ia.recuperar_interrumpidos()  # cola de IA: lo interrumpido vuelve a «pendiente»
    cola_ocr.recuperar_interrumpidos()  # escaneos a medio procesar: quedan para «Reprocesar»
    respaldo_auto.iniciar()            # RF-SEG-05: respaldo periódico
    yield
    respaldo_auto.detener()
    trabajos.detener()
    cola_ia.detener()
    cola_ocr.detener()


app = FastAPI(title=settings.APP_NAME, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

# El orden importa: la última capa agregada es la primera en actuar (cabeceras → sesión → tope de tamaño).
app.add_middleware(LimiteDeCuerpo)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.SECRET_KEY,
    session_cookie="sesion_tributario",
    max_age=settings.SESSION_MAX_AGE,
    same_site="lax",
    https_only=settings.COOKIE_SECURE,
)
app.add_middleware(CabecerasDeSeguridad)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")
app.include_router(auth.router)
app.include_router(contribuyentes.router)
app.include_router(configuracion.router)
app.include_router(sincronizacion.router)
app.include_router(documentos.router)
app.include_router(registro.router)
app.include_router(escaneadas.router)
app.include_router(ia.router)
app.include_router(reportes.router)
app.include_router(pantallas.router)


@app.exception_handler(RedirigirALogin)
async def _redirigir(request: Request, exc: RedirigirALogin):
    return RedirectResponse(exc.destino, status_code=303)


@app.exception_handler(AccesoDenegado)
async def _denegado(request: Request, exc: AccesoDenegado):
    return pantallas.respuesta_denegada(request)


def _pagina_error(request: Request, codigo: int, titulo: str, mensaje: str):
    from app.templating import templates
    return templates.TemplateResponse(request, "error.html", {"codigo": codigo, "titulo": titulo, "mensaje": mensaje},
                                      status_code=codigo)


@app.exception_handler(StarletteHTTPException)
async def _http(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404 and not request.url.path.startswith("/static"):
        return _pagina_error(request, 404, "No encontramos esa página",
                             "La dirección no existe o el registro ya no está disponible.")
    return await http_exception_handler(request, exc)


@app.exception_handler(Exception)
async def _inesperado(request: Request, exc: Exception):
    return _pagina_error(request, 500, "Algo salió mal de nuestro lado",
                         "No se perdió su información. Intente de nuevo; si sigue pasando, avise al administrador.")
