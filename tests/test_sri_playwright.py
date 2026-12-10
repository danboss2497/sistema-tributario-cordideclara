"""RF-SRI-01 a 04 y 07: el adaptador REAL de Playwright contra el portal SIMULADO (no es el SRI).

Abre Chromium de verdad: inicia sesión, elige tipo/año/mes, recorre páginas y descarga XML y PDF. Se omite si el
navegador no está instalado (python -m playwright install chromium).
"""
import threading
import time
from datetime import date

import pytest
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models.documento import Documento
from app.modules.sri import portal as portales
from app.modules.sri import sincronizacion
from app.modules.sri.portal import selectores
from app.modules.sri.portal.errores import (CambioPortal, CaptchaRequerido, CredencialesInvalidas, PortalNoDisponible,
                                            SesionExpirada)
from app.modules.sri.portal.playwright_portal import PortalPlaywright, meses_entre
from app.modules.sri.simulador import SimuladorSRI, documentos_demo
from tests.ayudas import entrar
from tests.ayudas_sri import contribuyente_con_credenciales, sync, ver_sync

try:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as _p:
        _p.chromium.launch().close()
    NAVEGADOR = True
except Exception:  # sin Playwright o sin Chromium
    NAVEGADOR = False

pytestmark = pytest.mark.skipif(not NAVEGADOR, reason="Chromium de Playwright no está instalado")


def _portal(sim, **kw):
    return PortalPlaywright(selectores._simulado(sim.url), headless=True, timeout_s=kw.pop("timeout_s", 8), **kw)


@pytest.fixture()
def contribuyente_sim(monkeypatch):
    """Contribuyente con credenciales «demo/demo» y settings apuntando al simulador (la URL se fija en cada prueba)."""
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    from app.models.contribuyente import Contribuyente
    from app.modules.usuarios import contribuyentes as svc
    with SessionLocal() as db:
        cont = db.get(Contribuyente, cid)
        svc.guardar_credenciales(db, cont, "demo", "demo")
        db.commit()
    monkeypatch.setattr(settings, "SRI_PORTAL", "simulado")
    return c, cid, ruc


def _correr(cid, sim, monkeypatch, tipo="compras", **kw):
    monkeypatch.setattr(settings, "SRI_SIMULADOR_URL", sim.url)
    monkeypatch.setattr(settings, "SRI_TIMEOUT_SEGUNDOS", 8)
    sid = sync(cid, tipo)
    sincronizacion.ejecutar(sid, dormir=lambda s: None, **kw)
    return ver_sync(sid)


def _docs(cid):
    with SessionLocal() as db:
        return list(db.scalars(select(Documento).where(Documento.contribuyente_id == cid)))


# ------------------------------------------------------------------ el adaptador por sí solo
def test_meses_entre():
    assert list(meses_entre(date(2026, 11, 15), date(2027, 2, 1))) == [(2026, 11), (2026, 12), (2027, 1), (2027, 2)]
    assert list(meses_entre(date(2026, 3, 1), date(2026, 3, 31))) == [(2026, 3)]


def test_inicia_sesion_lista_y_descarga_xml_y_pdf():
    docs = documentos_demo("1712345678001", cantidad=25)
    por_clave = {d.clave: d for d in docs}
    vistos = []
    with SimuladorSRI(docs, por_pagina=10) as sim, _portal(sim) as p:
        p.iniciar_sesion("demo", "demo")
        for comp in p.buscar("compras", date(2026, 11, 1), date(2026, 11, 30)):    # 3 páginas: 10, 10 y 5
            esperado = por_clave[comp.clave_acceso]
            assert comp.descargar_xml() == esperado.xml                           # el XML correcto, no el de otra fila
            assert comp.descargar_ride() == esperado.pdf                          # None si no tiene PDF (opcional)
            vistos.append(comp.clave_acceso)
        assert len(vistos) == 25 == len(set(vistos)) and sim.logins == 1
        assert any(por_clave[k].pdf is None for k in vistos) and any(por_clave[k].pdf for k in vistos)


def test_un_comprobante_consumido_fuera_de_orden_no_descarga_el_archivo_equivocado():
    docs = documentos_demo("1712345678001", cantidad=25)
    with SimuladorSRI(docs, por_pagina=10) as sim, _portal(sim) as p:
        p.iniciar_sesion("demo", "demo")
        todos = list(p.buscar("compras", date(2026, 11, 1), date(2026, 11, 30)))
        with pytest.raises(RuntimeError, match="ya no está en la página"):
            todos[0].descargar_xml()


def test_filtra_por_tipo_y_por_rango_de_fechas():
    docs = documentos_demo("1712345678001", cantidad=30)
    with SimuladorSRI(docs, por_pagina=100) as sim, _portal(sim) as p:
        p.iniciar_sesion("demo", "demo")
        assert len(list(p.buscar("notas_credito", date(2026, 11, 1), date(2026, 11, 30)))) == 1
        assert len(list(p.buscar("retenciones", date(2026, 11, 1), date(2026, 11, 30)))) == 1
        todos = list(p.buscar("compras", date(2026, 11, 1), date(2026, 11, 30)))
        recorte = list(p.buscar("compras", date(2026, 11, 10), date(2026, 11, 20)))
        esperado = [d for d in docs if d.tipo == "compras" and date(2026, 11, 10) <= d.fecha <= date(2026, 11, 20)]
        assert len(todos) == 30 and {x.clave_acceso for x in recorte} == {d.clave for d in esperado} and 0 < len(recorte) < 30
        assert list(p.buscar("compras", date(2026, 5, 1), date(2026, 5, 31))) == []   # mes sin datos: lista vacía, sin error


def test_credenciales_incorrectas():
    with SimuladorSRI([]) as sim, _portal(sim) as p:
        with pytest.raises(CredencialesInvalidas):
            p.iniciar_sesion("demo", "clave-mala")
        assert sim.logins_fallidos == 1


def test_captcha_en_el_login_se_detecta_sin_intentar_resolverlo():
    with SimuladorSRI([], captcha_login=True) as sim, _portal(sim) as p:
        with pytest.raises(CaptchaRequerido, match="captcha"):
            p.iniciar_sesion("demo", "demo")
        assert sim.logins == 0 and sim.logins_fallidos == 0                          # ni siquiera envió las credenciales


def test_captcha_al_consultar():
    docs = documentos_demo("1712345678001", cantidad=5)
    with SimuladorSRI(docs, captcha_busqueda=True) as sim, _portal(sim) as p:
        p.iniciar_sesion("demo", "demo")
        with pytest.raises(CaptchaRequerido):
            list(p.buscar("compras", date(2026, 11, 1), date(2026, 11, 30)))


def test_espera_manual_permite_resolver_el_captcha_a_mano():
    docs = documentos_demo("1712345678001", cantidad=5)
    with SimuladorSRI(docs, captcha_login=True) as sim:
        threading.Timer(1.5, sim.resolver_captcha).start()                          # la persona lo resuelve a los 1,5 s
        with _portal(sim, espera_manual_s=10) as p:
            p.iniciar_sesion("demo", "demo")
            assert len(list(p.buscar("compras", date(2026, 11, 1), date(2026, 11, 30)))) == 5


def test_error_503_es_portal_no_disponible():
    docs = documentos_demo("1712345678001", cantidad=3)
    with SimuladorSRI(docs, fallos_503=1) as sim, _portal(sim) as p:
        p.iniciar_sesion("demo", "demo")
        with pytest.raises(PortalNoDisponible, match="503"):
            list(p.buscar("compras", date(2026, 11, 1), date(2026, 11, 30)))


def test_portal_sin_conexion():
    sim = SimuladorSRI([]).iniciar()
    url = sim.url
    sim.detener()
    p = PortalPlaywright(selectores._simulado(url), headless=True, timeout_s=3)
    with p:
        with pytest.raises(PortalNoDisponible):
            p.iniciar_sesion("demo", "demo")


def test_sesion_expirada_a_mitad_de_las_paginas():
    docs = documentos_demo("1712345678001", cantidad=25)
    with SimuladorSRI(docs, por_pagina=10, expirar_sesion_en_busqueda=2) as sim, _portal(sim, timeout_s=4) as p:
        p.iniciar_sesion("demo", "demo")
        with pytest.raises(SesionExpirada):
            list(p.buscar("compras", date(2026, 11, 1), date(2026, 11, 30)))


def test_cambio_en_el_portal_se_detecta_con_el_nombre_del_selector():
    docs = documentos_demo("1712345678001", cantidad=3)
    with SimuladorSRI(docs, portal_cambiado=True) as sim, _portal(sim, timeout_s=2) as p:
        p.iniciar_sesion("demo", "demo")
        with pytest.raises(CambioPortal, match="consulta_buscar"):
            list(p.buscar("compras", date(2026, 11, 1), date(2026, 11, 30)))


def test_selector_ajustado_desde_json_corrige_el_cambio(tmp_path, monkeypatch):
    """«Fáciles de ajustar»: se corrige un selector SIN tocar el código."""
    docs = documentos_demo("1712345678001", cantidad=3)
    with SimuladorSRI(docs, portal_cambiado=True) as sim:
        monkeypatch.setattr(settings, "SRI_PORTAL", "simulado")
        monkeypatch.setattr(settings, "SRI_SIMULADOR_URL", sim.url)
        archivo = tmp_path / "sri_selectores.json"
        archivo.write_text('{"consulta_buscar": "#btn-consultar"}', encoding="utf-8")
        monkeypatch.setattr(settings, "SRI_SELECTORES_ARCHIVO", archivo)
        with portales.crear_portal() as p:
            p.iniciar_sesion("demo", "demo")
            assert len(list(p.buscar("compras", date(2026, 11, 1), date(2026, 11, 30)))) == 3


def test_formulario_de_login_ausente_es_cambio_de_portal():
    sel = selectores._simulado("http://127.0.0.1:1")
    with SimuladorSRI([]) as sim:
        sel = selectores._simulado(sim.url)
        sel.login_usuario = "#no-existe"
        with PortalPlaywright(sel, headless=True, timeout_s=2) as p, pytest.raises(CambioPortal, match="login_usuario"):
            p.iniciar_sesion("demo", "demo")


# ------------------------------------------------------------------ el servicio completo con el navegador real
def test_sincronizacion_completa_con_navegador_real(contribuyente_sim, monkeypatch):
    c, cid, ruc = contribuyente_sim
    docs = documentos_demo(ruc, cantidad=25)
    with SimuladorSRI(docs, por_pagina=10) as sim:
        s = _correr(cid, sim, monkeypatch)
        assert (s.estado, s.descargados, s.duplicados, s.errores) == ("completada", 25, 0, 0), s.mensaje
        guardados = _docs(cid)
        assert len(guardados) == 25 and all(d.via == "portal" and d.xml_archivo for d in guardados)
        assert sum(1 for d in guardados if d.ride_archivo) == sum(1 for d in docs if d.tipo == "compras" and d.pdf)
        descargas = sim.descargas
        # segunda pasada: todo duplicado y no se pide ningún archivo más (RF-SRI-06)
        s2 = _correr(cid, sim, monkeypatch)
        assert (s2.descargados, s2.duplicados) == (0, 25) and sim.descargas == descargas
    # notas de crédito y retenciones, con la nota ligada a su factura (RF-SRI-10)
    with SimuladorSRI(docs, por_pagina=10) as sim:
        assert _correr(cid, sim, monkeypatch, "notas_credito").descargados == 1
        assert _correr(cid, sim, monkeypatch, "retenciones").descargados == 1
    por_tipo = {d.tipo: d for d in _docs(cid) if d.tipo != "factura"}
    assert por_tipo["nota_credito"].factura_relacionada_id is not None


def test_captcha_con_navegador_real_pide_intervencion_y_no_reintenta(contribuyente_sim, monkeypatch):
    c, cid, ruc = contribuyente_sim
    with SimuladorSRI(documentos_demo(ruc, cantidad=5), captcha_login=True) as sim:
        s = _correr(cid, sim, monkeypatch)
        assert (s.estado, s.codigo_error, s.intentos) == ("requiere_intervencion", "captcha", 1)
        assert sim.logins == 0
        assert "Se requiere su intervención" in c.get("/sincronizacion-sri").text


def test_503_se_reintenta_y_termina_bien(contribuyente_sim, monkeypatch):
    c, cid, ruc = contribuyente_sim
    with SimuladorSRI(documentos_demo(ruc, cantidad=6), fallos_503=2) as sim:
        s = _correr(cid, sim, monkeypatch)
        assert (s.estado, s.intentos, s.descargados) == ("completada", 3, 6), s.mensaje
        assert sim.logins == 3


def test_sesion_expirada_con_navegador_real_se_recupera_sin_duplicar(contribuyente_sim, monkeypatch):
    c, cid, ruc = contribuyente_sim
    docs = documentos_demo(ruc, cantidad=25)
    with SimuladorSRI(docs, por_pagina=10, expirar_sesion_en_busqueda=3) as sim:
        monkeypatch.setattr(settings, "SRI_TIMEOUT_SEGUNDOS", 4)
        s = _correr(cid, sim, monkeypatch)
        assert (s.estado, s.descargados, s.duplicados) == ("completada", 25, 0), s.mensaje
        assert s.intentos == 2 and sim.logins == 2 and len(_docs(cid)) == 25


def test_portal_cambiado_con_navegador_real_pide_ajustar_selectores(contribuyente_sim, monkeypatch):
    c, cid, ruc = contribuyente_sim
    monkeypatch.setattr(settings, "SRI_TIMEOUT_SEGUNDOS", 2)
    with SimuladorSRI(documentos_demo(ruc, cantidad=3), portal_cambiado=True) as sim:
        s = _correr(cid, sim, monkeypatch)
        assert (s.estado, s.codigo_error) == ("requiere_intervencion", "cambio_portal") and "consulta_buscar" in s.mensaje


def test_credenciales_malas_con_navegador_real(contribuyente_sim, monkeypatch):
    c, cid, ruc = contribuyente_sim
    with SimuladorSRI(documentos_demo(ruc, cantidad=3), usuarios={"demo": "otra-clave"}) as sim:
        s = _correr(cid, sim, monkeypatch)
        assert (s.estado, s.codigo_error, s.intentos, sim.logins_fallidos) == ("requiere_intervencion", "credenciales", 1, 1)


@pytest.mark.lento
def test_sincronizar_mas_de_500_comprobantes_con_navegador_real(contribuyente_sim, monkeypatch):
    c, cid, ruc = contribuyente_sim
    docs = documentos_demo(ruc, cantidad=520, con_ride=False)
    with SimuladorSRI(docs, por_pagina=50) as sim:
        t0 = time.monotonic()
        s = _correr(cid, sim, monkeypatch)
        duracion = time.monotonic() - t0
        assert (s.estado, s.descargados, s.errores) == ("completada", 520, 0), s.mensaje
        assert len(_docs(cid)) == 520
        assert duracion < 300, f"tardó {duracion:.0f} s"
        s2 = _correr(cid, sim, monkeypatch)
        assert (s2.descargados, s2.duplicados) == (0, 520)


def test_navegador_no_instalado_da_un_mensaje_claro(monkeypatch):
    from app.modules.sri.portal.errores import NavegadorNoDisponible
    import playwright.sync_api as api

    class Falso:
        def start(self): return self
        @property
        def chromium(self): raise api.Error("Executable doesn't exist")
        def stop(self): pass

    monkeypatch.setattr(api, "sync_playwright", lambda: Falso())
    with pytest.raises(NavegadorNoDisponible, match="playwright install chromium"):
        PortalPlaywright(selectores.Selectores()).__enter__()
