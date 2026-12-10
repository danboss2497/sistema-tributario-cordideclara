"""Genera los logos de CordiDeclara (SVG y PNG) desde una sola definición.

    .\\.venv\\Scripts\\python.exe -m scripts.generar_logos

Crea en `app/static/marca/`:
  simbolo.svg            el dibujo solo (cumbres, sol de Maíz y el visto de «declaración lista»), fondo transparente
  isotipo.svg            el símbolo dentro de una placa blanca redondeada (menú, pestaña del navegador, PDF)
  favicon.svg            igual que isotipo.svg
  logotipo.svg           símbolo + nombre para fondos claros o el chip blanco del acceso
  logotipo-claro.svg     símbolo + nombre en blanco y Maíz, para fondos Páramo
  png/*.png              las mismas piezas en PNG (Excel, PDF, presentaciones, redes)

El nombre va convertido a trazos (Sora Bold, licencia OFL): se ve igual aunque el equipo no tenga la fuente.
"""
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

from app import marca

BASE = Path(__file__).resolve().parent.parent
DESTINO = BASE / "app" / "static" / "marca"
FUENTE = BASE / "app" / "recursos" / "fuentes_pdf" / "Sora-Bold.ttf"

DEFS = f"""<defs>
    <linearGradient id="cd-monte" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{marca.LAGUNA.hex}"/><stop offset="1" stop-color="{marca.PARAMO.hex}"/></linearGradient>
    <linearGradient id="cd-lejano" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#5cc4b8"/><stop offset="1" stop-color="{marca.LAGUNA.hex}"/></linearGradient>
    <radialGradient id="cd-sol" cx=".38" cy=".34" r=".75"><stop offset="0" stop-color="#f6dc93"/><stop offset="1" stop-color="{marca.MAIZ.hex}"/></radialGradient>
  </defs>"""

# Lienzo de 64×64. Cumbre principal (Páramo→Laguna), cumbre lejana más clara, nieve (separada de la punta para que se
# vea también sobre blanco), sol con un anillo y el visto de «declaración lista».
SIMBOLO = f"""<circle cx="45" cy="17" r="11" fill="none" stroke="{marca.MAIZ.hex}" stroke-width="1.6" opacity=".5"/>
    <circle cx="45" cy="17" r="7.5" fill="url(#cd-sol)"/>
    <path d="M25 52 39 27 53 52Z" fill="url(#cd-lejano)"/>
    <path d="M39 30.2 36.9 34.6 38.5 33.9 39.8 35.1 41.4 34.3Z" fill="#ffffff" opacity=".92"/>
    <path d="M6 52 24 18 42 52Z" fill="url(#cd-monte)"/>
    <path d="M24 21.8 19.6 29.6 22.2 28.2 24.6 30.4 27.2 28.1 28.4 29.6Z" fill="#ffffff"/>
    <path d="M16.5 43.5 21.5 48.5 31.5 38.5" fill="none" stroke="{marca.MAIZ.hex}" stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round"/>"""


def _texto_a_trazo(texto: str, x: float, linea_base: float, tamano: float) -> tuple[str, float]:
    """Devuelve el `d` de un <path> con el texto en Sora Bold y el ancho que ocupa."""
    fuente = TTFont(FUENTE)
    glifos, mapa, metricas = fuente.getGlyphSet(), fuente.getBestCmap(), fuente["hmtx"]
    escala = tamano / fuente["head"].unitsPerEm
    pluma, avance = SVGPathPen(glifos), 0.0
    for caracter in texto:
        nombre = mapa[ord(caracter)]
        glifos[nombre].draw(TransformPen(pluma, (escala, 0, 0, -escala, x + avance, linea_base)))
        avance += metricas[nombre][0] * escala
    return pluma.getCommands(), avance


def _logotipo(color_cordi: str, color_declara: str) -> str:
    cordi, ancho_cordi = _texto_a_trazo("Cordi", 70, 45, 34)
    declara, ancho_declara = _texto_a_trazo("Declara", 70 + ancho_cordi, 45, 34)
    ancho = round(70 + ancho_cordi + ancho_declara + 4)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {ancho} 64" role="img" aria-labelledby="t">
  <title id="t">{marca.NOMBRE}</title>
  {DEFS}
  <g transform="translate(-5 -4) scale(1.15)">
    {SIMBOLO}
  </g>
  <path d="{cordi}" fill="{color_cordi}"/>
  <path d="{declara}" fill="{color_declara}"/>
</svg>
"""


def piezas() -> dict[str, str]:
    simbolo = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-labelledby="t">
  <title id="t">{marca.NOMBRE}</title>
  {DEFS}
  <g transform="translate(0 4)">
    {SIMBOLO}
  </g>
</svg>
"""
    isotipo = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-labelledby="t">
  <title id="t">{marca.NOMBRE}</title>
  {DEFS}
  <rect x=".75" y=".75" width="62.5" height="62.5" rx="14.5" fill="#ffffff" stroke="{marca.LINEA.hex}" stroke-width="1.5"/>
  <g transform="translate(5.5 6.5) scale(.82)">
    {SIMBOLO}
  </g>
</svg>
"""
    return {"simbolo.svg": simbolo, "isotipo.svg": isotipo, "favicon.svg": isotipo,
            "logotipo.svg": _logotipo(marca.PARAMO.hex, marca.LAGUNA.hex),
            "logotipo-claro.svg": _logotipo("#ffffff", marca.MAIZ.hex)}


PNG = {"isotipo.svg": [("isotipo-512.png", 512), ("isotipo-128.png", 128)], "simbolo.svg": [("simbolo-512.png", 512)],
       "logotipo.svg": [("logotipo.png", 1200), ("logotipo-320.png", 320)], "logotipo-claro.svg": [("logotipo-claro.png", 1200)]}


def main() -> None:
    from playwright.sync_api import sync_playwright

    (DESTINO / "png").mkdir(parents=True, exist_ok=True)
    contenido = piezas()
    for nombre, svg in contenido.items():
        (DESTINO / nombre).write_text(svg, encoding="utf-8", newline="\n")
    with sync_playwright() as p:
        navegador = p.chromium.launch()
        pagina = navegador.new_page()
        for origen, salidas in PNG.items():
            for archivo, ancho in salidas:
                pagina.set_viewport_size({"width": ancho, "height": ancho})
                pagina.set_content(f"<style>html,body{{margin:0;background:transparent}}svg{{display:block;width:{ancho}px;height:auto}}</style>{contenido[origen]}")
                pagina.locator("svg").screenshot(path=str(DESTINO / "png" / archivo), omit_background=True)
        navegador.close()
    print("Logos generados en", DESTINO)


if __name__ == "__main__":
    main()
