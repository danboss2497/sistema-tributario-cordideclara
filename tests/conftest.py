import os
import tempfile

from cryptography.fernet import Fernet

# Base de datos, archivos y respaldos temporales, definidos ANTES de importar la aplicación.
_tmp = tempfile.mkdtemp()
os.environ["APP_ENV"] = "pruebas"
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/prueba.db"
os.environ["SECRET_KEY"] = "clave-de-pruebas"
os.environ["MAX_FAILED_ATTEMPTS"] = "3"
os.environ["LOGIN_MAX_FALLOS_IP"] = "100000"   # todas las pruebas vienen de la misma «IP»
os.environ["REGISTRO_MAX_POR_IP"] = "100000"
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["FILES_DIR"] = f"{_tmp}/archivos"
os.environ["BACKUP_DIR"] = f"{_tmp}/respaldos"
os.environ["RESPALDO_CADA_HORAS"] = "0"       # sin respaldo automático durante las pruebas
os.environ["IA_CATEGORIAS_REVISION"] = "Otros / No deducible"
os.environ["SRI_TRABAJOS"] = "inmediato"      # sincronizaciones y cargas se ejecutan en el mismo hilo
os.environ["SRI_PLANIFICADOR"] = "false"      # sin planificador ni recuperación al iniciar
os.environ["SRI_REINTENTO_SEGUNDOS"] = "0"    # sin esperas en los reintentos
os.environ["SRI_SELECTORES_ARCHIVO"] = f"{_tmp}/sin_selectores.json"
# IA (Fase 3): sin clave real (vacía impide que se cargue la del .env) y valores fijos, no los del .env.
os.environ.update({
    "OPENAI_API_KEY": "", "OPENAI_MODEL": "gpt-4o-mini", "OPENAI_REASONING_EFFORT": "", "IA_TRABAJOS": "inmediato",
    "IA_UMBRAL_CONFIANZA": "0.7", "IA_PRECIOS": "gpt-4o-mini:0.15:0.60", "IA_PRECIO_DESCONOCIDO": "5:15",
    "IA_LIMITE_MENSUAL_USD": "1.00", "IA_LIMITE_GLOBAL_MENSUAL_USD": "1000", "IA_TIMEOUT_SEGUNDOS": "30",
    "IA_MAX_INTENTOS": "3", "IA_REINTENTO_SEGUNDOS": "0", "IA_MAX_INTENTOS_RESPUESTA": "2",
    "IA_MAX_SALIDA_TOKENS": "4000", "IA_ITEMS_POR_PETICION": "30", "IA_MAX_DOCUMENTOS_LOTE": "20",
    "IA_MAX_ITEMS_LOTE": "200",
})
# Registro manual: valores fijos, no los del .env.
os.environ.update({"REG_PERMITIR_COMPRAS": "true", "REG_ADJUNTO_MAX_MB": "5", "REG_EXCEL_MAX_MB": "2",
                   "REG_EXCEL_MAX_FILAS": "1000"})
# Facturas escaneadas: valores fijos y sin Tesseract (cada prueba que lo necesita lo simula).
os.environ.update({
    "OCR_MOTOR": "auto", "OCR_TESSERACT_CMD": "no", "OCR_TESSERACT_IDIOMA": "spa", "OCR_TRABAJOS": "inmediato",
    "OCR_MAX_MB": "5", "OCR_MAX_PAGINAS": "3", "OCR_MAX_ARCHIVOS_LOTE": "10", "OCR_MAX_LLAMADAS_LOTE": "10",
    "OCR_LIMITE_LOTE_USD": "0.05", "OCR_MAX_LLAMADAS_DIA": "1000", "OCR_LIMITE_DIARIO_USD": "100",
    "OCR_DETALLE": "high", "OCR_LADO_MAXIMO": "1600", "OCR_MAX_SALIDA_TOKENS": "2000",
})

import re
import socket

import httpx
import pytest
from starlette.testclient import TestClient

from app.main import app
from app.migraciones import aplicar_migraciones


# ------------------------------------------------------------------ ninguna prueba sale a la red (ni a OpenAI)
# Cualquier intento de conexión fuera de este equipo falla y, aunque el código capture el error, la prueba falla
# también. La IA siempre se simula (fixture `ia` y similares).
INTENTOS_DE_RED: list[str] = []
_permitir_red = [False]
_LOCALES = ("localhost", "::1", "0.0.0.0", "::", "testserver")


def _es_local(host: str) -> bool:
    host = host.lower().strip("[]")
    return host in _LOCALES or host.startswith("127.") or host.endswith(".localhost")


def _vigilar(host) -> None:
    if isinstance(host, bytes):
        host = host.decode("ascii", "ignore")
    if host and not _es_local(str(host)) and not _permitir_red[0]:
        INTENTOS_DE_RED.append(str(host))
        raise RuntimeError("BLOQUEADO: una prueba intentó una conexión real (OpenAI u otro sitio de la red).")


_getaddrinfo = socket.getaddrinfo
_connect, _connect_ex = socket.socket.connect, socket.socket.connect_ex
_transporte = httpx.HTTPTransport.handle_request
_transporte_async = httpx.AsyncHTTPTransport.handle_async_request


def _getaddrinfo_vigilado(host, *args, **kwargs):
    _vigilar(host)
    return _getaddrinfo(host, *args, **kwargs)


def _connect_vigilado(self, direccion):
    if isinstance(direccion, tuple):
        _vigilar(direccion[0])
    return _connect(self, direccion)


def _connect_ex_vigilado(self, direccion):
    if isinstance(direccion, tuple):
        _vigilar(direccion[0])
    return _connect_ex(self, direccion)


def _transporte_vigilado(self, request):
    _vigilar(request.url.host)
    return _transporte(self, request)


async def _transporte_async_vigilado(self, request):
    _vigilar(request.url.host)
    return await _transporte_async(self, request)


socket.getaddrinfo = _getaddrinfo_vigilado
socket.socket.connect = _connect_vigilado
socket.socket.connect_ex = _connect_ex_vigilado
httpx.HTTPTransport.handle_request = _transporte_vigilado
httpx.AsyncHTTPTransport.handle_async_request = _transporte_async_vigilado


@pytest.fixture(autouse=True)
def _sin_red(request):
    # Única excepción: la prueba opcional con la API real, y solo si se pidió expresamente (IA_PRUEBA_REAL=1).
    _permitir_red[0] = (request.node.get_closest_marker("api_real") is not None
                        and os.environ.get("IA_PRUEBA_REAL") == "1")
    INTENTOS_DE_RED.clear()
    yield
    _permitir_red[0] = False
    assert not INTENTOS_DE_RED, f"La prueba intentó salir a la red: {INTENTOS_DE_RED}"


@pytest.fixture(scope="session", autouse=True)
def _base_migrada():
    aplicar_migraciones()


@pytest.fixture()
def cliente():
    with TestClient(app, follow_redirects=False) as c:
        yield c


def obtener_csrf(cliente, ruta="/login") -> str:
    html = cliente.get(ruta).text
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


@pytest.fixture()
def csrf():
    return obtener_csrf
