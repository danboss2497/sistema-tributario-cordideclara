"""Modo asistido (navegador visible): la «persona» se simula respondiendo a los avisos del adaptador.

Se usa el portal SIMULADO y Chromium sin ventana; nunca el SRI real."""
import time
from datetime import date

import pytest

from app.config import settings
from app.modules.sri import portal as portales
from app.modules.sri.portal import selectores
from app.modules.sri.portal.errores import CaptchaRequerido, CredencialesInvalidas, NavegadorNoDisponible, VentanaCerrada
from app.modules.sri.portal.playwright_portal import PortalPlaywright
from app.modules.sri.simulador import SimuladorSRI, documentos_demo
from tests.ayudas import crear_contribuyente, enviar, entrar, ruc_nuevo
from tests.ayudas_sri import Estado, PortalFalso, factura, ids_documentos
from tests.test_sri_playwright import NAVEGADOR

sin_navegador = pytest.mark.skipif(not NAVEGADOR, reason="Chromium de Playwright no está instalado")
RUC = "1712345678001"
NOV = (date(2026, 11, 1), date(2026, 11, 30))


class Persona:
    """Responde a cada aviso con la acción indicada."""
    def __init__(self, accion):
        self.accion, self.avisos, self.portal = accion, [], None

    def __call__(self, texto):
        self.avisos.append(texto)
        self.accion(self.portal.page)


def _portal(sel, accion, **kw):
    persona = Persona(accion)
    p = PortalPlaywright(sel, headless=True, timeout_s=kw.pop("timeout_s", 3), asistido=True, avisar=persona,
                         espera_manual_s=kw.pop("espera", 15), **kw)
    persona.portal = p
    return p, persona


def _entrar_a_mano(page):
    page.fill("#usuario", "demo")
    page.fill("#password", "demo")
    page.click("#btn-login")


@sin_navegador
def test_sin_credenciales_la_persona_inicia_sesion_y_se_descarga():
    with SimuladorSRI(documentos_demo(RUC, cantidad=3)) as sim:
        p, persona = _portal(selectores._simulado(sim.url), _entrar_a_mano)
        with p:
            p.iniciar_sesion("", "")
            xml = [c.descargar_xml() for c in p.buscar("compras", *NOV)]
    assert len(xml) == 3 and len(persona.avisos) == 1 and "Inicie sesión" in persona.avisos[0]


@sin_navegador
def test_si_nadie_inicia_sesion_se_detiene_y_guarda_solo_la_estructura(tmp_path):
    with SimuladorSRI([]) as sim:
        p, _ = _portal(selectores._simulado(sim.url), lambda page: page.fill("#usuario", "secreto-escrito"),
                       espera=1, estructura_dir=tmp_path)
        with p, pytest.raises(CredencialesInvalidas, match="a tiempo"):
            p.iniciar_sesion("", "")
    texto = next(tmp_path.glob("*_login.txt")).read_text(encoding="utf-8")
    assert "input#usuario" in texto and "secreto-escrito" not in texto


@sin_navegador
def test_consulta_rechazada_la_persona_pulsa_consultar_y_continua():
    with SimuladorSRI(documentos_demo(RUC, cantidad=2), captcha_rechazado=True) as sim:
        def pulsar(page):
            sim.captcha_rechazado = False
            page.click("#btn-buscar")

        p, persona = _portal(selectores._simulado(sim.url), pulsar)
        with p:
            p.iniciar_sesion("demo", "demo")
            claves = [c.clave_acceso for c in p.buscar("compras", *NOV)]
    assert len(claves) == 2 and "Consultar" in persona.avisos[0]


@sin_navegador
def test_captcha_incorrecta_con_tabla_vacia_no_se_toma_como_mes_sin_comprobantes():
    """Caso real (10/12/2026): el SRI respondió «Captcha incorrecta» y además la tabla vacía; el sistema contó 0
    comprobantes y cerró el navegador. Ahora pide a la persona pulsar «Consultar» y sigue."""
    with SimuladorSRI(documentos_demo(RUC, cantidad=2), captcha_rechazado=True, rechazo_con_vacio=True) as sim:
        def pulsar(page):
            sim.captcha_rechazado = False
            page.click("#btn-buscar")

        p, persona = _portal(selectores._simulado(sim.url), pulsar)
        with p:
            p.iniciar_sesion("demo", "demo")
            claves = [c.clave_acceso for c in p.buscar("compras", *NOV)]
    assert len(claves) == 2 and "Captcha incorrecta" in persona.avisos[0] and "no la cierre" in persona.avisos[0]


@sin_navegador
def test_si_el_portal_vuelve_a_rechazar_pide_consultar_otra_vez_sin_cerrar():
    with SimuladorSRI(documentos_demo(RUC, cantidad=2), captcha_rechazado=True) as sim:
        def pulsar(page):
            if len(persona.avisos) >= 2:          # la segunda vez el portal ya acepta la consulta
                sim.captcha_rechazado = False
            page.click("#btn-buscar")

        p, persona = _portal(selectores._simulado(sim.url), pulsar, espera=8)
        with p:
            p.iniciar_sesion("demo", "demo")
            claves = [c.clave_acceso for c in p.buscar("compras", *NOV)]
    assert len(claves) == 2 and len(persona.avisos) == 2 and "otra vez" in persona.avisos[1]


@sin_navegador
def test_si_el_portal_rechaza_siempre_se_detiene_pronto_y_sugiere_claves_de_acceso():
    """Caso real (10/12/2026): el SRI rechazó cada «Consultar» de la persona durante 22 minutos."""
    with SimuladorSRI(documentos_demo(RUC, cantidad=2), captcha_rechazado=True) as sim:
        p, persona = _portal(selectores._simulado(sim.url), lambda page: page.click("#btn-buscar"), espera=60)
        inicio = time.monotonic()
        with p, pytest.raises(CaptchaRequerido, match="claves de acceso"):
            p.iniciar_sesion("demo", "demo")
            list(p.buscar("compras", *NOV))
    assert len(persona.avisos) == 3 and time.monotonic() - inicio < 30


@sin_navegador
def test_si_la_persona_cierra_la_ventana_se_explica_sin_error_tecnico():
    with SimuladorSRI(documentos_demo(RUC, cantidad=2), captcha_rechazado=True) as sim:
        p, _ = _portal(selectores._simulado(sim.url), lambda page: page.close())
        with pytest.raises(VentanaCerrada, match="ventana del navegador"):
            with p:
                p.iniciar_sesion("demo", "demo")
                list(p.buscar("compras", *NOV))


@sin_navegador
def test_mes_vacio_en_modo_asistido_deja_confirmar_y_avisa_antes_de_cerrar():
    with SimuladorSRI(documentos_demo(RUC, cantidad=2)) as sim:
        p, persona = _portal(selectores._simulado(sim.url), lambda page: None, espera=1)
        mostrados = []
        p._mostrar = mostrados.append
        p.aviso_final_s = 0.1
        with p:
            p.iniciar_sesion("demo", "demo")
            claves = list(p.buscar("compras", date(2026, 2, 1), date(2026, 2, 28)))
    assert claves == [] and "no muestra comprobantes" in persona.avisos[0]
    assert mostrados and mostrados[-1].startswith("Listo: 0 comprobante")


@sin_navegador
def test_clave_guardada_rechazada_la_persona_la_corrige_en_la_ventana_sin_cerrar():
    """Caso real (10/12/2026): con la clave guardada, el SRI respondió «usuario o clave incorrectos» y la ventana se
    cerró en 4 s. En modo asistido la persona corrige en la ventana; el sistema no vuelve a enviar la clave guardada."""
    with SimuladorSRI(documentos_demo(RUC, cantidad=2)) as sim:
        p, persona = _portal(selectores._simulado(sim.url), _entrar_a_mano)
        with p:
            p.iniciar_sesion("demo", "clave-vieja")
            claves = [c.clave_acceso for c in p.buscar("compras", *NOV)]
    assert len(claves) == 2 and len(persona.avisos) == 1
    assert "no aceptó el usuario o la clave guardados" in persona.avisos[0] and "Contribuyentes" in persona.avisos[0]


@sin_navegador
def test_clave_guardada_rechazada_y_nadie_corrige_lo_explica():
    with SimuladorSRI([]) as sim:
        p, _ = _portal(selectores._simulado(sim.url), lambda page: None, espera=1)
        with p, pytest.raises(CredencialesInvalidas, match="Contribuyentes"):
            p.iniciar_sesion("demo", "clave-vieja")


@sin_navegador
def test_si_el_boton_cambio_la_persona_consulta_a_mano():
    with SimuladorSRI(documentos_demo(RUC, cantidad=2), portal_cambiado=True) as sim:
        p, persona = _portal(selectores._simulado(sim.url), lambda page: page.click("#btn-consultar"))
        with p:
            p.iniciar_sesion("demo", "demo")
            assert len(list(p.buscar("compras", *NOV))) == 2
    assert "Noviembre 2026" in persona.avisos[0]


@sin_navegador
def test_si_la_direccion_no_sirve_la_persona_abre_el_menu():
    with SimuladorSRI(documentos_demo(RUC, cantidad=2)) as sim:
        sel = selectores._simulado(sim.url)
        sel.url_recibidos = f"{sim.url}/inicio"
        p, persona = _portal(sel, lambda page: page.click("text=Comprobantes recibidos"))
        with p:
            p.iniciar_sesion("demo", "demo")
            assert len(list(p.buscar("compras", *NOV))) == 2
    assert "Comprobantes electrónicos recibidos" in persona.avisos[0]


def test_crear_portal_asistido_usa_ventana_y_navegador_instalado(monkeypatch):
    monkeypatch.setattr(settings, "SRI_NAVEGADOR", "msedge")
    p = portales.crear_portal(asistido=True)
    assert (p.headless, p.canal, p.asistido) == (False, "msedge", True) and p.espera_manual_s >= 30
    q = portales.crear_portal()
    assert (q.headless, q.canal, q.asistido) == (True, None, False)


# ------------------------------------------------------------------ pantalla y servicio
def _bitacora():
    from sqlalchemy import select
    from app.database import SessionLocal
    from app.models.documento import Sincronizacion
    with SessionLocal() as db:
        return db.scalar(select(Sincronizacion).order_by(Sincronizacion.id.desc()))


def test_asistida_no_exige_credenciales_guardadas(monkeypatch):
    c = entrar("contador")
    ruc = ruc_nuevo()
    cid = crear_contribuyente(c, identificacion=ruc)
    clave, xml = factura(ruc)
    estado = Estado([(clave, "compras", date(2026, 11, 3), xml, None)])
    pedido = {}

    def falso(**kw):
        pedido.update(kw)
        kw["avisar"]("Inicie sesión")
        return PortalFalso(estado)

    monkeypatch.setattr(portales, "crear_portal", falso)
    datos = dict(contribuyente_id=str(cid), tipo="compras", anio="2026", mes="11", asistido="1")
    assert enviar(c, "/sincronizacion-sri/ejecutar", **datos).status_code == 303
    s = _bitacora()
    assert (s.disparador, s.estado, s.descargados) == ("asistido", "completada", 1)
    assert pedido["asistido"] is True and estado.credenciales_recibidas == [("", "")]
    assert len(ids_documentos(cid)) == 1
    assert "(asistida)" in c.get("/sincronizacion-sri").text

    antes = s.id
    enviar(c, "/sincronizacion-sri/ejecutar", **{**datos, "mes": ""})       # todo el año: no
    assert _bitacora().id == antes


def test_contribuyente_equivocado_lo_explica_y_no_culpa_al_portal(monkeypatch):
    c = entrar("contador")
    cid = crear_contribuyente(c, identificacion=ruc_nuevo())
    ajenas = [factura("1799999999001") for _ in range(12)]
    estado = Estado([(clave, "compras", date(2026, 11, 3), xml, None) for clave, xml in ajenas])
    monkeypatch.setattr(portales, "crear_portal", lambda **kw: PortalFalso(estado))
    enviar(c, "/sincronizacion-sri/ejecutar", contribuyente_id=str(cid), tipo="compras", anio="2026", mes="11",
           asistido="1")
    s = _bitacora()
    assert (s.estado, s.errores, s.codigo_error) == ("completada_con_errores", 12, None)
    assert "Ninguno es de este contribuyente" in s.mensaje and ids_documentos(cid) == []


class _PlaywrightFalso:
    """Solo lo necesario para ver qué navegador se intenta abrir. `instalados` son los canales que abren."""
    def __init__(self, instalados):
        self.instalados, self.intentos, self.chromium = instalados, [], self

    def start(self):
        return self

    def stop(self):
        pass

    def launch(self, headless, channel=None):
        from unittest.mock import MagicMock
        from playwright.sync_api import Error
        self.intentos.append(channel)
        if channel not in self.instalados:
            raise Error("no está instalado")
        return MagicMock()


@pytest.mark.parametrize("preferido, instalados, intentos", [
    ("chrome", {"chrome", "msedge"}, ["chrome"]),
    ("chrome", {"msedge"}, ["chrome", "msedge"]),
    ("msedge", {"chrome"}, ["msedge", "chrome"]),
])
def test_navegador_preferido_con_respaldo(monkeypatch, preferido, instalados, intentos):
    falso = _PlaywrightFalso(instalados)
    monkeypatch.setattr("playwright.sync_api.sync_playwright", lambda: falso)
    with PortalPlaywright(selectores.Selectores(), headless=False, canal=preferido):
        pass
    assert falso.intentos == intentos


def test_sin_chrome_ni_edge_avisa(monkeypatch):
    monkeypatch.setattr("playwright.sync_api.sync_playwright", lambda: _PlaywrightFalso(set()))
    with pytest.raises(NavegadorNoDisponible, match="Chrome ni Microsoft Edge"):
        PortalPlaywright(selectores.Selectores(), headless=False, canal="chrome").__enter__()


@sin_navegador
def test_con_credenciales_las_escribe_y_deja_la_verificacion_a_la_persona():
    visto = {}
    with SimuladorSRI(documentos_demo(RUC, cantidad=2), captcha_login=True) as sim:
        def resolver(page):
            visto["campos"] = (page.input_value("#usuario"), page.input_value("#password"))
            visto["envios"] = sim.logins + sim.logins_fallidos
            sim.resolver_captcha()
            page.wait_for_selector("#captcha", state="detached")
            page.click("#btn-login")

        p, persona = _portal(selectores._simulado(sim.url), resolver)
        with p:
            p.iniciar_sesion("demo", "demo")
            assert len(list(p.buscar("compras", *NOV))) == 2
    assert visto == {"campos": ("demo", "demo"), "envios": 0}          # escritas, pero no enviadas por el sistema
    assert len(persona.avisos) == 1 and "ya escribió" in persona.avisos[0] and "demo" not in persona.avisos[0]


@sin_navegador
def test_con_credenciales_y_sin_verificacion_entra_solo():
    with SimuladorSRI([]) as sim:
        p, persona = _portal(selectores._simulado(sim.url), lambda page: None)
        with p:
            p.iniciar_sesion("demo", "demo")
        assert sim.logins == 1 and persona.avisos == []


def test_las_capturas_de_diagnostico_tapan_los_campos(tmp_path):
    from unittest.mock import MagicMock
    p = PortalPlaywright(selectores.Selectores(), diagnostico_dir=tmp_path)
    p.page = MagicMock()
    p._diagnostico("login_incierto")
    p.page.locator.assert_called_with("input")
    assert p.page.screenshot.call_args.kwargs["mask"] == [p.page.locator.return_value]
