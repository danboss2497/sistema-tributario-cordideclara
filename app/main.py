import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.config import BASE_DIR, Settings, settings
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


log = logging.getLogger("app")


class ConfiguracionInsegura(RuntimeError):
    """APP_ENV=produccion con valores de desarrollo: se detiene el arranque en lugar de publicar algo inseguro."""


@asynccontextmanager
async def lifespan(app: FastAPI):
    config = app.state.config
    problemas = config.problemas_de_produccion()
    if problemas and config.es_produccion:
        raise ConfiguracionInsegura("No se puede iniciar en producción: " + " ".join(problemas))
    log.info("Iniciando %s (entorno: %s)", config.APP_NAME, config.APP_ENV)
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


def _pagina_error(request: Request, codigo: int, titulo: str, mensaje: str):
    from app.templating import templates
    return templates.TemplateResponse(request, "error.html", {"codigo": codigo, "titulo": titulo, "mensaje": mensaje},
                                      status_code=codigo)


async def _redirigir(request: Request, exc: RedirigirALogin):
    return RedirectResponse(exc.destino, status_code=303)


async def _denegado(request: Request, exc: AccesoDenegado):
    return pantallas.respuesta_denegada(request)


async def _http(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404 and not request.url.path.startswith("/static"):
        return _pagina_error(request, 404, "No encontramos esa página",
                             "La dirección no existe o el registro ya no está disponible.")
    return await http_exception_handler(request, exc)


async def _inesperado(request: Request, exc: Exception):
    return _pagina_error(request, 500, "Algo salió mal de nuestro lado",
                         "No se perdió su información. Intente de nuevo; si sigue pasando, avise al administrador.")


ROUTERS = (auth, contribuyentes, configuracion, sincronizacion, documentos, registro, escaneadas, ia, reportes,
           pantallas)


def crear_app(config: Settings = settings) -> FastAPI:
    """Fábrica de la aplicación: arma middleware, rutas y manejadores con la configuración recibida.

    Las pruebas pueden crear instancias aisladas y reemplazar dependencias con `app.dependency_overrides`
    (ver `app/dependencias.py`)."""
    app = FastAPI(title=config.APP_NAME, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.config = config
    # El orden importa: la última capa agregada es la primera en actuar (cabeceras → sesión → tope de tamaño).
    app.add_middleware(LimiteDeCuerpo)
    app.add_middleware(SessionMiddleware, secret_key=config.SECRET_KEY, session_cookie="sesion_tributario",
                       max_age=config.SESSION_MAX_AGE, same_site="lax", https_only=config.COOKIE_SECURE)
    app.add_middleware(CabecerasDeSeguridad)
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")
    for modulo in ROUTERS:
        app.include_router(modulo.router)
    app.add_exception_handler(RedirigirALogin, _redirigir)
    app.add_exception_handler(AccesoDenegado, _denegado)
    app.add_exception_handler(StarletteHTTPException, _http)
    app.add_exception_handler(Exception, _inesperado)
    return app


app = crear_app()
