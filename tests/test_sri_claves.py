"""Descarga por claves de acceso (servicio oficial, aquí siempre SIMULADO) y ajustes del portal real."""
from datetime import date
from xml.sax.saxutils import escape

import httpx
import pytest

from app.modules.sri import servicio_web
from app.modules.sri.portal import selectores
from app.modules.sri.portal.errores import CaptchaRequerido
from app.modules.sri.portal.playwright_portal import PortalPlaywright
from app.modules.sri.simulador import SimuladorSRI, documentos_demo
from tests.ayudas import crear_contribuyente, enviar, entrar, ruc_nuevo, token
from tests.ayudas_sri import factura, ids_documentos
from tests.test_sri_playwright import NAVEGADOR


def _respuesta(interior: str) -> bytes:
    return ('<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>'
            '<ns2:autorizacionComprobanteResponse xmlns:ns2="http://ec.gob.sri.ws.autorizacion">'
            f"<RespuestaAutorizacionComprobante>{interior}</RespuestaAutorizacionComprobante>"
            "</ns2:autorizacionComprobanteResponse></soap:Body></soap:Envelope>").encode("utf-8")


def _autorizado(clave: str, xml: bytes, estado="AUTORIZADO") -> bytes:
    return _respuesta(f"<numeroComprobantes>1</numeroComprobantes><autorizaciones><autorizacion><estado>{estado}</estado>"
                      f"<numeroAutorizacion>{clave}</numeroAutorizacion><fechaAutorizacion>2026-11-03T10:00:00-05:00"
                      f"</fechaAutorizacion><comprobante>{escape(xml.decode())}</comprobante></autorizacion></autorizaciones>")


VACIA = _respuesta("<numeroComprobantes>0</numeroComprobantes><autorizaciones/>")
FUERA_DE_RANGO = _respuesta(
    "<autorizaciones><autorizacion><estado>RECHAZADA</estado><mensajes><mensaje><identificador>80</identificador>"
    "<informacionAdicional>No es posible validar la clave de acceso ya que la fecha de emision esta fuera del rango "
    "permitido.</informacionAdicional></mensaje></mensajes></autorizacion></autorizaciones>")


@pytest.fixture()
def sri(monkeypatch):
    """Servicio web simulado: {clave: bytes de respuesta | código HTTP}. Guarda las claves consultadas."""
    class Sri:
        respuestas: dict = {}
        consultadas: list = []

    s = Sri()
    s.respuestas, s.consultadas = {}, []

    def atender(peticion: httpx.Request):
        clave = peticion.content.decode().split("<claveAccesoComprobante>")[1][:49]
        s.consultadas.append(clave)
        r = s.respuestas.get(clave, VACIA)
        return httpx.Response(r) if isinstance(r, int) else httpx.Response(200, content=r)

    monkeypatch.setattr(servicio_web, "crear_cliente", lambda: httpx.Client(transport=httpx.MockTransport(atender)))
    monkeypatch.setattr(servicio_web.settings, "SRI_WS_PAUSA_SEGUNDOS", 0)
    return s


def _xml_crudo(ruc: str, **kw):
    return factura(ruc, con_sobre=False, **kw)


def _bitacora():
    from sqlalchemy import select
    from app.database import SessionLocal
    from app.models.documento import Sincronizacion
    with SessionLocal() as db:
        return db.scalar(select(Sincronizacion).order_by(Sincronizacion.id.desc()))


def _contribuyente():
    c = entrar("contador")
    ruc = ruc_nuevo()
    return c, crear_contribuyente(c, identificacion=ruc), ruc


def test_extrae_claves_validas_sin_repetir_de_cualquier_formato():
    a, _ = _xml_crudo("1712345678001")
    b, _ = _xml_crudo("1712345678001")
    mala = a[:48] + str((int(a[48]) + 1) % 10)
    texto = f"COMPROBANTE\tCLAVE_ACCESO\r\nFactura\t{a}\t{a}\r\nFactura;{b};9{b}\r\n{mala}\r\n"
    assert servicio_web.extraer_claves(texto.encode("latin-1")) == [a, b]
    assert servicio_web.extraer_claves(texto.encode("utf-16")) == [a, b]
    assert servicio_web.extraer_claves(b"sin claves 123") == []


def test_descarga_importa_y_no_vuelve_a_pedir_lo_que_ya_tiene(sri):
    c, cid, ruc = _contribuyente()
    clave, xml = _xml_crudo(ruc)
    sri.respuestas[clave] = _autorizado(clave, xml)
    r = c.post("/sincronizacion-sri/claves", data={"contribuyente_id": str(cid), "csrf": token(c)},
               files={"reporte": ("reporte.txt", f"CLAVE_ACCESO\n{clave}\n".encode(), "text/plain")})
    assert r.status_code == 303
    s = _bitacora()
    assert (s.canal, s.estado, s.descargados, s.errores) == ("claves", "completada", 1, 0)
    assert len(ids_documentos(cid)) == 1
    assert "Descarga por claves" in c.get("/sincronizacion-sri").text
    enviar(c, "/sincronizacion-sri/claves", contribuyente_id=str(cid), claves=clave)
    s = _bitacora()
    assert (s.descargados, s.duplicados) == (0, 1)
    assert sri.consultadas == [clave]


def test_errores_por_comprobante_no_detienen_el_resto(sri):
    c, cid, ruc = _contribuyente()
    buena, xml = _xml_crudo(ruc)
    vieja, _ = _xml_crudo(ruc, fecha=date(2025, 1, 5))
    inexistente, _ = _xml_crudo(ruc)
    ajena, xml_ajeno = _xml_crudo("1799999999001")
    anulada, xml_anulado = _xml_crudo(ruc)
    sri.respuestas.update({buena: _autorizado(buena, xml), vieja: FUERA_DE_RANGO,
                           ajena: _autorizado(ajena, xml_ajeno), anulada: _autorizado(anulada, xml_anulado, "ANULADO")})
    enviar(c, "/sincronizacion-sri/claves", contribuyente_id=str(cid),
           claves=" ".join([vieja, inexistente, ajena, anulada, buena]))
    s = _bitacora()
    assert (s.estado, s.descargados, s.errores) == ("completada_con_errores", 1, 4)
    for texto in ("cárguelo a mano", "no tiene un comprobante", "no pertenece", "Anulado"):
        assert texto in s.detalle_errores


@pytest.mark.parametrize("respuesta", [503, b"<html>mantenimiento</html>"])
def test_servicio_caido_reintenta_y_cierra_la_bitacora(sri, respuesta):
    c, cid, ruc = _contribuyente()
    clave, _ = _xml_crudo(ruc)
    sri.respuestas[clave] = respuesta
    enviar(c, "/sincronizacion-sri/claves", contribuyente_id=str(cid), claves=clave)
    s = _bitacora()
    assert (s.estado, s.codigo_error) == ("fallida", "portal_no_disponible")
    assert len(sri.consultadas) == 3 and ids_documentos(cid) == []


def test_sin_claves_validas_no_crea_sincronizacion(sri):
    c, cid, _ = _contribuyente()
    antes = _bitacora()
    enviar(c, "/sincronizacion-sri/claves", contribuyente_id=str(cid), claves="hola 123")
    assert (_bitacora() and _bitacora().id) == (antes and antes.id)
    assert sri.consultadas == []


def test_no_se_puede_descargar_para_un_contribuyente_ajeno(sri):
    _, cid, ruc = _contribuyente()
    clave, _ = _xml_crudo(ruc)
    r = enviar(entrar("contador"), "/sincronizacion-sri/claves", contribuyente_id=str(cid), claves=clave)
    assert r.status_code == 404 and sri.consultadas == []


# ------------------------------------------------------------------ portal
sin_navegador = pytest.mark.skipif(not NAVEGADOR, reason="Chromium de Playwright no está instalado")


@sin_navegador
def test_consulta_rechazada_por_captcha_invisible_lo_dice_y_propone_la_alternativa():
    with SimuladorSRI(documentos_demo("1712345678001", cantidad=2), captcha_rechazado=True) as sim:
        with PortalPlaywright(selectores._simulado(sim.url), headless=True, timeout_s=8) as p:
            p.iniciar_sesion("demo", "demo")
            with pytest.raises(CaptchaRequerido, match="claves de acceso"):
                list(p.buscar("compras", date(2026, 11, 1), date(2026, 11, 30)))


@sin_navegador
def test_selectores_reales_no_confunden_el_sello_invisible_y_leen_los_avisos():
    sel = selectores.Selectores()
    with PortalPlaywright(sel, headless=True) as p:
        p.page.set_content("<iframe src='about:blank#recaptcha/anchor?size=invisible' title='reCAPTCHA'></iframe>"
                           "<div class='g-recaptcha' data-size='invisible'>protegido por reCAPTCHA</div>"
                           "<div class='ui-messages'><span>No existen datos para los parámetros ingresados</span></div>")
        assert not p._visible(sel.captcha)
        assert p._visible(sel.res_vacio) and not p._visible(sel.captcha_rechazado)
        p.page.set_content("<iframe src='about:blank#recaptcha/bframe'></iframe><span>Captcha incorrecta</span>")
        assert p._visible(sel.captcha) and p._visible(sel.captcha_rechazado)
