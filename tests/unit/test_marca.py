"""La identidad visual tiene una sola fuente (app/marca.py): la hoja de estilos no debe desviarse y todos los pares
de color que usa la interfaz deben cumplir WCAG 2.1 AA."""
import re

import pytest

from app import marca
from app.config import BASE_DIR

CSS = (BASE_DIR / "app" / "static" / "css" / "estilos.css").read_text(encoding="utf-8")


def _bloque(selector: str) -> dict[str, str]:
    inicio = CSS.index(selector)
    cuerpo = CSS[CSS.index("{", inicio) + 1:CSS.index("}", inicio)]
    return {k: v.strip().lower() for k, v in re.findall(r"--([a-z0-9-]+)\s*:\s*([^;]+);", cuerpo)}


CLARO = _bloque(":root,[data-bs-theme=light]")
OSCURO = _bloque("[data-bs-theme=dark]{")

EQUIVALENCIAS = {"paramo": marca.PARAMO, "laguna": marca.LAGUNA, "laguna-fuerte": marca.LAGUNA_FUERTE,
                 "laguna-suave": marca.LAGUNA_SUAVE, "maiz": marca.MAIZ, "fondo": marca.NEBLINA,
                 "superficie": marca.BLANCO, "texto": marca.TINTA, "texto-2": marca.TINTA_2, "linea": marca.LINEA,
                 "linea-control": marca.LINEA_CONTROL, "exito": marca.EXITO, "exito-suave": marca.EXITO_SUAVE,
                 "aviso": marca.AVISO, "aviso-suave": marca.AVISO_SUAVE, "error": marca.ERROR,
                 "error-suave": marca.ERROR_SUAVE, "info": marca.INFO, "info-suave": marca.INFO_SUAVE}


@pytest.mark.parametrize("variable", sorted(EQUIVALENCIAS))
def test_las_variables_del_css_son_los_colores_de_la_marca(variable):
    assert CLARO[variable] == EQUIVALENCIAS[variable].hex.lower(), f"--{variable} difiere de app/marca.py"


@pytest.mark.parametrize("variable", ["fondo", "superficie", "texto", "texto-2", "linea", "linea-control",
                                      "exito", "aviso", "error", "info"])
def test_el_modo_oscuro_usa_la_paleta_oscura_de_la_marca(variable):
    assert OSCURO[variable] == marca.OSCURO[variable].lower()
    assert OSCURO["laguna"] == marca.OSCURO["marca"].lower()


@pytest.mark.parametrize("texto,fondo,minimo,uso", marca.PARES, ids=[p[3] for p in marca.PARES])
def test_cada_par_de_color_cumple_wcag_aa(texto, fondo, minimo, uso):
    assert marca.contraste(texto, fondo) >= minimo, f"{uso}: {marca.contraste(texto, fondo):.2f} < {minimo}"


def test_el_calculo_de_contraste_es_el_de_wcag():
    assert marca.contraste("#000000", "#ffffff") == pytest.approx(21.0)
    assert marca.contraste("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)
    assert marca.contraste("#ffffff", "#ffffff") == pytest.approx(1.0)


def test_las_series_de_los_graficos_son_distintas_y_las_usa_la_plantilla():
    assert len(set(marca.SERIES)) == len(marca.SERIES)
    plantilla = (BASE_DIR / "app" / "templates" / "pantallas" / "_graficos.html").read_text(encoding="utf-8")
    for color in marca.SERIES:
        assert color in plantilla


def test_los_recursos_de_marca_y_librerias_son_locales():
    estaticos = BASE_DIR / "app" / "static"
    for ruta in ("marca/isotipo.svg", "marca/logotipo.svg", "marca/favicon.svg", "vendor/bootstrap/bootstrap.min.css",
                 "vendor/bootstrap/bootstrap.bundle.min.js", "vendor/sweetalert2/sweetalert2.min.js",
                 "vendor/chartjs/chart.umd.min.js", "vendor/bootstrap-icons/bootstrap-icons.min.css"):
        assert (estaticos / ruta).is_file(), ruta
    plantillas = "".join(p.read_text(encoding="utf-8") for p in (BASE_DIR / "app" / "templates").rglob("*.html"))
    # Los enlaces normales (p. ej. al portal del SRI) sí pueden ser externos; los recursos que se cargan, no.
    assert not re.search(r"""src=["']https?://|<link[^>]+href=["']https?://""", plantillas), "nada de CDN"


def test_los_logos_con_imagen_existen_en_svg_y_png():
    from PIL import Image
    carpeta = BASE_DIR / "app" / "static" / "marca"
    for nombre in ("simbolo.svg", "isotipo.svg", "logotipo.svg", "logotipo-claro.svg"):
        svg = (carpeta / nombre).read_text(encoding="utf-8")
        assert "<text" not in svg, f"{nombre}: el nombre debe ir en trazos para verse igual sin la fuente"
        assert marca.MAIZ.hex in svg and "<script" not in svg
    for nombre, ancho in (("isotipo-512.png", 512), ("logotipo.png", 1200), ("logotipo-320.png", 320)):
        with Image.open(carpeta / "png" / nombre) as imagen:
            assert imagen.width == ancho and imagen.mode == "RGBA"


def test_el_acceso_muestra_el_logo_y_el_diagrama_de_modulos():
    plantilla = (BASE_DIR / "app" / "templates" / "auth" / "base_auth.html").read_text(encoding="utf-8")
    assert 'src="/static/marca/logotipo.svg"' in plantilla and "Uso exclusivo del personal autorizado" in plantilla
    assert plantilla.count('class="eco-nodo') == 8 and plantilla.count('class="eco-linea"') == 8
    assert "Confiable" not in plantilla and "GaranCore" not in plantilla
    assert "prefers-reduced-motion:reduce){.eco-punto{display:none}}" in CSS.replace(" ", "")
