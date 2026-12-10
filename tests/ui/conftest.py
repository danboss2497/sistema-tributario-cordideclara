"""Pruebas de interfaz con Playwright (navegador real) contra un servidor con la base de DEMOSTRACIÓN.

No corren por defecto (marca `ui`). Para ejecutarlas:

    .\\.venv\\Scripts\\python.exe -m pytest -m ui

Cada sesión crea su propia base de demostración en una carpeta temporal y abre el servidor en un puerto libre:
no toca data/app.db ni data/demo.db, no llama a OpenAI ni al SRI.
"""
import os
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

from app.config import BASE_DIR

CLAVE = "Demo2026"


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def url_demo(tmp_path_factory):
    carpeta = tmp_path_factory.mktemp("demo_ui")
    entorno = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "FILES_DIR", "BACKUP_DIR")}
    subprocess.run([sys.executable, "-m", "scripts.datos_demo", str(carpeta)], cwd=BASE_DIR, env=entorno,
                   check=True, capture_output=True, timeout=300)
    puerto = _puerto_libre()
    servidor = subprocess.Popen([sys.executable, "-m", "scripts.servidor_demo", str(puerto), str(carpeta)],
                                cwd=BASE_DIR, env=entorno, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{puerto}"
    try:
        for _ in range(100):
            try:
                if urllib.request.urlopen(url + "/login", timeout=2).status == 200:
                    break
            except OSError:
                time.sleep(0.2)
        else:
            pytest.fail("El servidor de demostración no respondió")
        yield url
    finally:
        servidor.terminate()
        servidor.wait(timeout=20)


@pytest.fixture(scope="session")
def navegador():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def entrar(navegador, url_demo):
    """Abre una pestaña con sesión iniciada; registra los errores de consola en `pagina.errores`."""
    contextos = []

    def _entrar(rol: str = "contador", ancho: int = 1280, oscuro: bool = False):
        ctx = navegador.new_context(viewport={"width": ancho, "height": 900}, locale="es-EC",
                                    color_scheme="dark" if oscuro else "light")
        contextos.append(ctx)
        pagina = ctx.new_page()
        pagina.errores = []
        pagina.on("console", lambda m: pagina.errores.append(m.text) if m.type == "error" else None)
        pagina.on("pageerror", lambda e: pagina.errores.append(str(e)))
        pagina.goto(url_demo + "/login")
        pagina.fill("#correo", f"{rol}@cordideclara.demo")
        pagina.fill("#contrasena", CLAVE)
        pagina.click("button[type=submit]")
        pagina.wait_for_url("**/panel**")
        return pagina

    yield _entrar
    for ctx in contextos:
        ctx.close()
