"""Dos reglas heredadas: no venderse a sí mismo y «Eliminar documento» solo para registros manuales."""
from tests.ayudas import crear_contribuyente, entrar, enviar, ver
from tests.ayudas_ia import doc, escenario, nueva_factura
from tests.ayudas_registro import CEDULA, documentos, factura_form, guardar, post, rechazado
from tests.ayudas_ocr import accion, del_contribuyente, leida, validar, vision  # noqa: F401


def test_una_venta_al_propio_contribuyente_se_rechaza():
    c = entrar("contador")
    ruc = CEDULA + "001"          # RUC de persona natural: su cédula (con dígito verificador válido) es la misma persona
    cid = crear_contribuyente(c, identificacion=ruc, nombre="Persona de Prueba", tipo="natural")
    for tipo, identificacion in (("ruc", ruc), ("cedula", CEDULA), ("pasaporte", ruc)):
        rechazado(c, factura_form(cid, tipo_identificacion=tipo, identificacion=identificacion),
                  "propio contribuyente")
    assert documentos(cid) == []
    guardar(c, factura_form(cid))                                 # a otro cliente sí


def test_una_compra_no_se_ve_afectada_por_esa_regla():
    c, cid, _ = escenario()
    guardar(c, factura_form(cid, operacion="compra"))
    assert len(documentos(cid)) == 1


def test_tampoco_al_editar_se_puede_poner_al_propio_contribuyente():
    c, cid, ruc = escenario()
    datos = factura_form(cid)
    did = guardar(c, datos)
    rechazado(c, {**datos, "identificacion": ruc}, "propio contribuyente", ruta=f"/registro-manual/{did}/editar")
    assert doc(did).receptor_identificacion != ruc


def test_un_documento_del_sri_no_se_elimina_desde_esa_accion():
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    assert f"/documentos/{did}/eliminar" not in ver(c, f"/documentos/{did}")
    r = enviar(c, f"/documentos/{did}/eliminar")
    assert "Solo se pueden eliminar los registros ingresados a mano" in ver(c, r.headers["location"])
    assert doc(did).eliminado_en is None


def test_un_documento_escaneado_tampoco(vision):  # noqa: F811
    c, cid, eid, f = leida(vision)
    validar(c, eid, f)
    [d] = del_contribuyente(cid)[1]
    r = enviar(c, f"/documentos/{d.id}/eliminar")
    assert "origen Escaneado y se conserva" in ver(c, r.headers["location"])
    assert doc(d.id).eliminado_en is None
    assert accion(c, eid, "descartar").status_code == 303 and len(del_contribuyente(cid)[1]) == 1


def test_un_registro_manual_se_sigue_pudiendo_eliminar():
    c, cid, _ = escenario()
    did = guardar(c, factura_form(cid))
    assert f"/documentos/{did}/eliminar" in ver(c, f"/documentos/{did}")
    assert post(c, f"/documentos/{did}/eliminar").status_code == 303
    assert doc(did).eliminado_en is not None
