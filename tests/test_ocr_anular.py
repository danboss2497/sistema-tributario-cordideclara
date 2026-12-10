"""«Anular» un documento escaneado ya registrado: motivo, borrado solo lógico, totales, clave liberada y permisos."""
from datetime import date

import pytest

from app.config import settings
from app.modules.sri import ejemplos
from scripts import generar_ejemplos_ocr as g
from tests.ayudas import entrar, token, ver
from tests.ayudas_ia import clas, doc, en_cola, escenario, importar, nueva_factura
from tests.ayudas_ocr import (accion, bitacora, del_contribuyente, escaneo, leida, respuesta_de, subir_uno, validar,
                              versiones, vision)  # noqa: F401
from tests.ayudas_registro import factura_form, guardar


def _registrada(vision_falsa):
    c, cid, eid, f = leida(vision_falsa)
    assert validar(c, eid, f).status_code == 303
    return c, cid, eid, f, escaneo(eid).documento_id


def _anular(c, eid, motivo="Se leyó mal el total", **extra):
    return accion(c, eid, "anular", motivo=motivo, **extra)


def _gasto_escaneado(c) -> str:
    panel = ver(c, "/panel?origen=escaneado")
    return panel[panel.index('id="gasto-real"'):panel.index('id="ventas-registradas"')]


def test_anular_conserva_todo_y_deja_de_contar(vision):
    c, cid, eid, f, did = _registrada(vision)
    archivo = escaneo(eid).archivo
    assert "14,49" in _gasto_escaneado(c)
    detalle = ver(c, f"/documentos/{did}")
    assert f'action="/facturas-escaneadas/{eid}/anular"' in detalle
    assert f'action="/facturas-escaneadas/{eid}/anular"' in ver(c, f"/facturas-escaneadas/{eid}")

    r = _anular(c, eid, volver="documento")
    assert r.headers["location"] == f"/documentos/{did}"
    d = doc(did)
    assert d.anulado_en and d.anulado_por and d.anulacion_motivo == "Se leyó mal el total"
    assert d.eliminado_en is None and (d.total, d.numero) == (f.total, f.numero) and len(d.items) == 3
    assert escaneo(eid).estado == "anulado" and escaneo(eid).documento_id == did
    assert (settings.FILES_DIR / archivo).exists() and [v.tipo for v in versiones(eid)][-1] == "validacion"
    assert "14,49" not in _gasto_escaneado(c) and en_cola(did) is None
    assert "Anulado" in ver(c, f"/documentos?contribuyente={cid}")
    assert "escaneo.anular" in [a.accion for a in bitacora(eid)]
    for pagina in (ver(c, f"/documentos/{did}"), ver(c, f"/facturas-escaneadas/{eid}")):
        assert "Se leyó mal el total" in pagina and "/anular" not in pagina
    assert "Las ventas no son un gasto" not in ver(c, f"/facturas-escaneadas/{eid}")


@pytest.mark.parametrize("motivo", ["", "  ", "ab"])
def test_el_motivo_es_obligatorio(vision, motivo):
    c, cid, eid, f, did = _registrada(vision)
    r = _anular(c, eid, motivo=motivo)
    assert "Motivo de anulación" in ver(c, r.headers["location"])
    assert doc(did).anulado_en is None and escaneo(eid).estado == "validado" and doc(did).clave_acceso == f.clave


def test_libera_la_clave_y_se_puede_registrar_bien_con_el_mismo_archivo(vision):
    c, cid, eid, f, did = _registrada(vision)
    _anular(c, eid)
    assert doc(did).clave_acceso is None and doc(did).numero_autorizacion == f.clave
    vision.lecturas.append(respuesta_de(f))
    nuevo = subir_uno(c, cid, "foto.jpg", g.en_bytes(g.imagen(f), "JPEG"))        # exactamente el mismo archivo
    assert escaneo(nuevo).estado == "por_revisar"
    assert "Ya está registrado" not in ver(c, f"/facturas-escaneadas/{nuevo}")
    assert validar(c, nuevo, f).status_code == 303
    anulado, vigente = del_contribuyente(cid)[1]
    assert anulado.id == did and anulado.anulado_en and vigente.anulado_en is None and vigente.clave_acceso == f.clave
    assert "14,49" in _gasto_escaneado(c) and "28,98" not in _gasto_escaneado(c)


def test_tambien_se_puede_registrar_a_mano_despues(vision):
    c, cid, eid, f, did = _registrada(vision)
    _anular(c, eid)
    nuevo = guardar(c, factura_form(cid, operacion="compra", identificacion=f.ruc, nombre=f.razon, numero=f.numero,
                                    fecha=f.fecha.isoformat(), clave_acceso=f.clave))
    assert nuevo != did and doc(nuevo).clave_acceso == f.clave


def test_un_manual_anulado_sigue_ocupando_su_numero(vision):
    c, cid, _ = escenario()
    datos = factura_form(cid)
    did = guardar(c, datos)
    from tests.ayudas_registro import post, rechazado
    post(c, f"/registro-manual/{did}/anular", {"motivo": "Venta no realizada"})
    rechazado(c, datos, "No se admiten duplicados")


def test_no_se_anula_dos_veces_ni_lo_que_no_esta_registrado(vision):
    c, cid, eid, f = leida(vision)
    r = _anular(c, eid)
    assert "Solo se puede anular" in ver(c, r.headers["location"]) and escaneo(eid).estado == "por_revisar"
    validar(c, eid, f)
    _anular(c, eid)
    primera = doc(escaneo(eid).documento_id).anulado_en
    r = _anular(c, eid, motivo="otra vez")
    assert "Solo se puede anular" in ver(c, r.headers["location"])
    assert doc(escaneo(eid).documento_id).anulado_en == primera


def test_si_llego_el_xml_del_sri_ya_no_se_anula(vision):
    c, cid, eid, f, did = _registrada(vision)
    _, xml = ejemplos.factura(emisor_ruc=f.ruc, emisor_nombre="Proveedor del SRI", comprador_id=f.cliente_id,
                              comprador_nombre="Comercial Andina S.A.", fecha=f.fecha, secuencial=f.secuencial,
                              estab="001", pto="002", lineas=[("Producto", 1, "10.00", 15)])
    from app.database import SessionLocal
    from app.models.documento import Documento
    with SessionLocal() as db:                     # el XML coincide por emisor y número
        db.get(Documento, did).clave_acceso = None
        db.commit()
    assert importar(c, cid, xml) == did
    r = _anular(c, eid)
    assert "Solo se puede anular" in ver(c, r.headers["location"]) and doc(did).anulado_en is None
    assert "/anular" not in ver(c, f"/documentos/{did}")


def test_la_factura_con_notas_de_credito_no_se_anula(vision):
    c, cid, eid, f, did = _registrada(vision)
    from tests.ayudas_ia import nueva_nota
    nueva_nota(c, cid, f.cliente_id, f.numero, (f.ruc, f.razon))
    r = _anular(c, eid)
    assert "notas de crédito" in ver(c, r.headers["location"])
    assert doc(did).anulado_en is None and escaneo(eid).estado == "validado"


def test_anular_exige_permiso_y_csrf(vision):
    c, cid, eid, f, did = _registrada(vision)
    assert _anular(entrar("contador"), eid).status_code == 404
    assert _anular(entrar("contribuyente"), eid).status_code == 403
    token(c)
    for datos in ({"motivo": "prueba"}, {"motivo": "prueba", "csrf": "falso"}):
        assert c.post(f"/facturas-escaneadas/{eid}/anular", data=datos).status_code == 403
    assert doc(did).anulado_en is None


def test_anular_descarta_lo_pendiente_de_la_ia(vision, monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "clave-falsa")
    c, cid, eid, f = leida(vision)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")           # la clasificación queda en cola
    validar(c, eid, f)
    did = escaneo(eid).documento_id
    assert en_cola(did) is not None
    _anular(c, eid)
    assert en_cola(did) is None and clas(did) is None


def test_una_factura_del_sri_no_tiene_boton_de_anular(vision):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc, fecha=date(2026, 11, 3))
    assert "/anular" not in ver(c, f"/documentos/{did}")
