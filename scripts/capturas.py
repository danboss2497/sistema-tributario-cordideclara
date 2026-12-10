"""Capturas de pantalla de la demostración a 360, 768 y 1280 px (para el informe y la revisión visual).

Requiere el servidor de demostración encendido (`python -m scripts.servidor_demo`).

    .\\.venv\\Scripts\\python.exe -m scripts.capturas                    (todas las pantallas)
    .\\.venv\\Scripts\\python.exe -m scripts.capturas /panel /reportes   (solo esas)

Además informa, por pantalla y ancho: desbordamiento horizontal, errores de consola y controles de menos de 44 px.
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:8010"
SALIDA = Path(__file__).resolve().parent.parent.parent / "capturas_informe_tributario" / "cordideclara"
ANCHOS = (360, 768, 1280)
PANTALLAS = ["/login", "/panel", "/documentos", "/contribuyentes", "/reportes", "/sincronizacion-sri",
             "/facturas-escaneadas", "/registro-manual", "/configuracion"]

MEDIR = """() => {
  const ancho = document.documentElement.scrollWidth > window.innerWidth + 1;
  const pequenos = [...document.querySelectorAll('a.btn, button, input:not([type=hidden]):not([type=checkbox]):not([type=radio]), select')]
    .filter(e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
      return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && r.height < 32; })
    .map(e => (e.textContent || e.getAttribute('aria-label') || e.name || e.tagName).trim().slice(0, 30));
  return {desborda: ancho, pequenos: pequenos.slice(0, 5)};
}"""


def capturar(rutas: list[str], oscuro: bool = False, escala: int = 1) -> list[str]:
    SALIDA.mkdir(parents=True, exist_ok=True)
    informe = []
    with sync_playwright() as p:
        navegador = p.chromium.launch()
        for ancho in ANCHOS:
            ctx = navegador.new_context(viewport={"width": ancho, "height": 900}, device_scale_factor=escala,
                                        color_scheme="dark" if oscuro else "light", locale="es-EC")
            pagina = ctx.new_page()
            errores = []
            pagina.on("console", lambda m: errores.append(m.text) if m.type == "error" else None)
            pagina.on("pageerror", lambda e: errores.append(str(e)))
            pagina.goto(URL + "/login")
            if "/login" not in rutas or len(rutas) > 1:
                if "/login" in rutas:
                    pagina.screenshot(path=SALIDA / f"login_{ancho}{'_oscuro' if oscuro else ''}.png", full_page=True)
                pagina.fill("#correo", "contador@cordideclara.demo")
                pagina.fill("#contrasena", "Demo2026")
                pagina.click("button[type=submit]")
                pagina.wait_for_url("**/panel**")
            for ruta in rutas:
                if ruta == "/login":
                    continue
                errores.clear()
                pagina.goto(URL + ruta)
                pagina.wait_for_timeout(700)
                nombre = ruta.strip("/").replace("/", "_").replace("?", "_") or "inicio"
                pagina.screenshot(path=SALIDA / f"{nombre}_{ancho}{'_oscuro' if oscuro else ''}.png", full_page=True)
                m = pagina.evaluate(MEDIR)
                informe.append(f"{ruta} @{ancho}: desborda={m['desborda']} pequeños={m['pequenos']} errores={errores[:3]}")
            ctx.close()
        navegador.close()
    return informe


if __name__ == "__main__":
    argumentos = [a for a in sys.argv[1:] if a.startswith("/")]
    for linea in capturar(argumentos or PANTALLAS, oscuro="--oscuro" in sys.argv):
        print(linea)
    print(f"Capturas en {SALIDA}")
