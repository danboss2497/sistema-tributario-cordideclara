"""Interfaz en un navegador real: diseño adaptable, sin errores de consola, accesibilidad básica y las mejoras de
JavaScript (Ctrl+K, modo oscuro, gráficos, confirmaciones SweetAlert2, selección múltiple)."""
import pytest

pytestmark = pytest.mark.ui

PANTALLAS = ["/panel", "/documentos", "/contribuyentes", "/reportes", "/sincronizacion-sri", "/facturas-escaneadas",
             "/registro-manual", "/configuracion"]

MEDIR = """() => ({
  desborda: document.documentElement.scrollWidth > window.innerWidth + 1,
  pequenos: [...document.querySelectorAll('a.btn, button, input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]), select')]
    .filter(e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
      return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && r.height < 32; })
    .map(e => (e.textContent || e.getAttribute('aria-label') || e.name || e.tagName).trim().slice(0, 40)),
  sinNombre: [...document.querySelectorAll('button, a[href]')]
    .filter(e => e.getBoundingClientRect().width > 0 && !(e.textContent.trim() || e.getAttribute('aria-label') || e.title))
    .map(e => e.outerHTML.slice(0, 80)),
  camposSinEtiqueta: [...document.querySelectorAll('input:not([type=hidden]):not([type=file]), select, textarea')]
    .filter(e => e.getBoundingClientRect().width > 0 && !(e.labels && e.labels.length) && !e.getAttribute('aria-label'))
    .map(e => e.name || e.id),
  h1: document.querySelectorAll('h1').length,
})"""


@pytest.mark.parametrize("ancho", [360, 768, 1280])
@pytest.mark.parametrize("ruta", PANTALLAS)
def test_cada_pantalla_se_adapta_y_no_tiene_errores(entrar, url_demo, ruta, ancho):
    pagina = entrar("contador", ancho)
    pagina.goto(url_demo + ruta)
    pagina.wait_for_load_state("networkidle")
    m = pagina.evaluate(MEDIR)
    assert not m["desborda"], f"{ruta} se desborda a lo ancho en {ancho} px"
    assert m["pequenos"] == [], f"controles de menos de 32 px: {m['pequenos']}"
    assert m["sinNombre"] == [], f"botones o enlaces sin nombre accesible: {m['sinNombre']}"
    assert m["camposSinEtiqueta"] == [], f"campos sin etiqueta: {m['camposSinEtiqueta']}"
    assert m["h1"] == 1
    assert pagina.errores == []


def test_el_acceso_se_ve_bien_en_movil_y_escritorio(navegador, url_demo):
    for ancho in (360, 1280):
        ctx = navegador.new_context(viewport={"width": ancho, "height": 800})
        pagina = ctx.new_page()
        pagina.goto(url_demo + "/login")
        assert pagina.locator(".auth-caja").is_visible()
        assert not pagina.evaluate("document.documentElement.scrollWidth > innerWidth + 1")
        ctx.close()


def test_el_diagrama_del_acceso_se_anima_y_se_oculta_en_el_celular(navegador, url_demo):
    ctx = navegador.new_context(viewport={"width": 1280, "height": 900})
    pagina = ctx.new_page()
    pagina.goto(url_demo + "/login")
    assert pagina.locator(".chip-logo img").evaluate("i => i.complete && i.naturalWidth > 0")
    assert pagina.locator(".eco-lienzo").is_visible() and pagina.locator(".eco-nodo").count() == 8
    assert pagina.locator(".eco-linea").first.evaluate("l => getComputedStyle(l).animationName") == "eco-fluir"
    ctx.close()
    ctx = navegador.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    pagina = ctx.new_page()
    pagina.goto(url_demo + "/login")
    assert pagina.locator(".eco-linea").first.evaluate("l => getComputedStyle(l).animationName") == "none"
    assert not pagina.locator(".eco-punto").first.is_visible()
    ctx.close()
    ctx = navegador.new_context(viewport={"width": 360, "height": 800})
    pagina = ctx.new_page()
    pagina.goto(url_demo + "/login")
    assert not pagina.locator(".ecosistema").is_visible() and pagina.locator(".chip-logo").is_visible()
    ctx.close()


def test_ctrl_k_abre_el_buscador_y_lleva_a_la_pantalla(entrar, url_demo):
    pagina = entrar()
    pagina.keyboard.press("Control+k")
    pagina.locator("#paleta-buscar").wait_for(state="visible")
    pagina.fill("#paleta-buscar", "report")
    pagina.keyboard.press("Enter")
    pagina.wait_for_url("**/reportes**")


def test_el_modo_oscuro_se_recuerda(entrar, url_demo):
    pagina = entrar()
    assert pagina.evaluate("document.documentElement.dataset.bsTheme") == "light"
    pagina.click("[data-cambiar-tema]")
    assert pagina.evaluate("document.documentElement.dataset.bsTheme") == "dark"
    pagina.goto(url_demo + "/documentos")
    assert pagina.evaluate("document.documentElement.dataset.bsTheme") == "dark"


def test_el_panel_dibuja_los_graficos_con_chartjs(entrar):
    pagina = entrar()
    pagina.wait_for_function("window.Chart && document.querySelectorAll('canvas[data-grafico]').length >= 2")
    dibujados = pagina.evaluate("[...document.querySelectorAll('canvas[data-grafico]')].map(c => !!Chart.getChart(c))")
    assert dibujados and all(dibujados)


def test_una_accion_peligrosa_pide_confirmacion_con_sweetalert(entrar, url_demo):
    pagina = entrar()
    pagina.goto(url_demo + "/contribuyentes")
    pagina.click("a:has-text('Editar') >> nth=0")
    pagina.click("button:has-text('Eliminar contribuyente')")
    dialogo = pagina.locator(".swal2-popup")
    dialogo.wait_for(state="visible")
    assert "Eliminar este contribuyente" in dialogo.inner_text()
    pagina.click(".swal2-cancel")
    assert "/editar" in pagina.url                     # al cancelar no se envió nada


def test_seleccionar_todos_marca_las_filas_y_cuenta(entrar, url_demo):
    pagina = entrar()
    pagina.goto(url_demo + "/documentos")
    pagina.check("[data-seleccionar-todo]")
    marcadas = pagina.locator("input[name=documento_ids]:checked").count()
    assert marcadas > 0
    assert f"{marcadas} seleccionados" in pagina.inner_text("[data-contador-sel]")


def test_el_rol_contribuyente_no_ve_acciones_de_edicion(entrar, url_demo):
    pagina = entrar("titular")
    pagina.goto(url_demo + "/contribuyentes")
    texto = pagina.inner_text("main")
    assert "Nuevo contribuyente" not in texto and "Editar" not in texto
