"""RN-02 (el XML del SRI prevalece sobre lo manual) e integración con la IA SIMULADA (compra sí, venta no)."""
from datetime import date

from app.database import SessionLocal
from app.models.contribuyente import Contribuyente
from app.modules.documentos import servicio as docs
from app.modules.ia import cola
from app.modules.sri import clave_acceso as ca
from app.modules.sri import ejemplos
from tests.ayudas import enviar, ver
from tests.ayudas_ia import (categorias, clas, doc, en_cola, escenario, ia, nueva_nota,  # noqa: F401
                             proveedor_nuevo, usuario_de)
from tests.ayudas_registro import bitacora, documentos, factura_form, guardar, post, retencion_form
from tests.ayudas_sri import factura, numero_de

PDF = b"%PDF-1.4 respaldo"


def _importar(cid: int, xml: bytes):
    with SessionLocal() as db:
        r = docs.importar_xml(db, db.get(Contribuyente, cid), xml, usuario_id=None, via="xml_manual")
        db.commit()
        return r.estado, r.documento.id if r.documento else None, r.mensaje


def _compra_manual(cid, proveedor, numero, **cambios):
    return factura_form(cid, operacion="compra", identificacion=proveedor[0], nombre=proveedor[1], numero=numero,
                        **cambios)


# ------------------------------------------------------------------ RN-02
def test_el_xml_por_clave_actualiza_el_registro_manual_sin_duplicar():
    c, cid, ruc = escenario()
    prov = proveedor_nuevo("Proveedor Real S.A.")
    clave, xml = factura(ruc, proveedor=prov, secuencial=810001)
    did = guardar(c, _compra_manual(cid, prov, numero_de(clave), clave_acceso=clave),
                  files={"adjunto": ("r.pdf", PDF)})
    adjunto, registrado = doc(did).adjunto_archivo, doc(did).registro_manual_en

    estado, mismo, mensaje = _importar(cid, xml)
    assert (estado, mismo) == ("nuevo", did), mensaje
    d = doc(did)
    assert (d.origen, d.emisor_razon_social, d.clave_acceso) == ("sri", prov[1], clave)
    assert str(d.total) != "135.00" and d.xml_archivo and d.items
    assert (d.adjunto_archivo, d.registro_manual_en) == (adjunto, registrado)     # se conserva
    assert len(documentos(cid)) == 1
    acciones = [a.accion for a in bitacora(did)]
    assert acciones == ["registro.crear", "registro.adjuntar", "documento.reemplazar_por_xml"]
    assert "antes Manual" in bitacora(did)[-1].detalle and "total 135.00" in bitacora(did)[-1].detalle
    assert c.get(f"/documentos/{did}/adjunto").content == PDF
    html = ver(c, f"/documentos/{did}")
    assert "Se registró a mano" in html and "/editar" not in html
    assert _importar(cid, xml)[0] == "duplicado"


def test_el_xml_sin_clave_en_el_manual_coincide_por_tipo_ruc_y_numero():
    c, cid, ruc = escenario()
    prov = proveedor_nuevo()
    clave, xml = factura(ruc, proveedor=prov, secuencial=810002)
    did = guardar(c, _compra_manual(cid, prov, numero_de(clave)))
    assert _importar(cid, xml)[:2] == ("nuevo", did)
    assert doc(did).origen == "sri" and doc(did).clave_acceso == clave and len(documentos(cid)) == 1


def test_el_xml_de_una_venta_actualiza_la_venta_manual_y_conserva_sus_notas():
    c, cid, ruc = escenario()
    clave, xml = ejemplos.factura(emisor_ruc=ruc, emisor_nombre="Comercial Andina S.A.", comprador_id="1790012345001",
                                  comprador_nombre="Cliente", fecha=date(2026, 11, 3), secuencial=810003,
                                  estab="001", pto="002", lineas=[("Servicio", 1, "500.00", 15)], con_sobre=True)
    fid = guardar(c, factura_form(cid, numero=numero_de(clave)))
    from tests.ayudas_registro import nota_form
    nid = guardar(c, nota_form(cid, fid))
    assert _importar(cid, xml)[:2] == ("nuevo", fid)
    assert doc(fid).origen == "sri" and str(doc(fid).total) == "575.00"
    assert doc(nid).factura_relacionada_id == fid and len(documentos(cid)) == 2


def test_el_xml_restablece_un_manual_anulado_y_lo_deja_anotado():
    c, cid, ruc = escenario()
    prov = proveedor_nuevo()
    clave, xml = factura(ruc, proveedor=prov, secuencial=810004)
    did = guardar(c, _compra_manual(cid, prov, numero_de(clave)))
    post(c, f"/registro-manual/{did}/anular", {"motivo": "error de digitación"})
    assert _importar(cid, xml)[:2] == ("nuevo", did)
    assert doc(did).vigente and "estaba anulado" in bitacora(did)[-1].detalle


def test_la_nota_del_sri_se_liga_a_la_factura_manual():
    c, cid, ruc = escenario()
    prov = proveedor_nuevo()
    nid = nueva_nota(c, cid, ruc, "001-002-000810005", prov)         # la nota llega primero
    fid = guardar(c, _compra_manual(cid, prov, "001-002-000810005"))
    assert doc(nid).factura_relacionada_id == fid


def test_retencion_manual_y_luego_su_xml():
    c, cid, ruc = escenario()
    clave, xml = ejemplos.retencion(emisor_ruc=ruc, emisor_nombre="Comercial Andina S.A.", sujeto_id="1790012345001",
                                    sujeto_nombre="Proveedor", fecha=date(2026, 11, 12), secuencial=810006,
                                    num_doc_sustento="001-002-000000123", fecha_sustento=date(2026, 11, 3),
                                    retenciones=[("1", "312", "100.00", "1.75")], estab="001", pto="002",
                                    version="2.0.0")
    did = guardar(c, retencion_form(cid, numero=numero_de(clave)))
    assert _importar(cid, xml)[:2] == ("nuevo", did)
    assert doc(did).origen == "sri" and str(doc(did).total) == "1.75" and len(documentos(cid)) == 1


# ------------------------------------------------------------------ IA (simulada)
def test_compra_manual_queda_pendiente_se_clasifica_en_lote_y_entra_al_gasto(ia):
    c, cid, ruc = escenario()
    prov = proveedor_nuevo("Librería Central")
    indice = [n for _, n in categorias()].index("Educación")
    ia.por_palabra = {"libro": (indice, 0.95)}
    did = guardar(c, _compra_manual(cid, prov, "001-001-000820001"))
    assert ia.llamadas == 0 and doc(did).estado == "pendiente_clasificacion"      # registrar no gasta crédito
    assert (doc(did).emisor_ruc, doc(did).receptor_identificacion) == (prov[0], ruc)

    enviar(c, "/ia/clasificar-pendientes")
    assert ia.llamadas == 1 and doc(did).estado == "clasificado"
    enviado = ia.carga()
    assert enviado["proveedor"] == "Librería Central"
    assert [i["descripcion"] for i in enviado["items"]] == ["Asesoría", "Libro técnico"]     # por ítem
    assert doc(did).items[1].categoria_id == categorias()[indice][0]
    panel = ver(c, "/panel?origen=manual")
    assert "Educación" in panel and "Todavía no hay facturas de compra" not in panel


def test_la_regla_del_proveedor_se_aplica_a_otra_compra_manual(ia):
    c, cid, ruc = escenario()
    prov = proveedor_nuevo("Farmacia")
    primera = guardar(c, _compra_manual(cid, prov, "001-001-000820002"))
    enviar(c, f"/documentos/{primera}/categoria", categoria_id=categorias()[2][0], recordar="on")
    segunda = guardar(c, _compra_manual(cid, prov, "001-001-000820003"))
    enviar(c, f"/documentos/{segunda}/clasificar")
    assert ia.llamadas == 0 and clas(segunda).origen == "regla"


def test_la_venta_y_la_retencion_manuales_no_llaman_a_la_ia(ia):
    c, cid, _ = escenario()
    venta = guardar(c, factura_form(cid))
    retencion = guardar(c, retencion_form(cid))
    enviar(c, "/ia/clasificar-pendientes")
    for did in (venta, retencion):
        enviar(c, f"/documentos/{did}/clasificar")
        enviar(c, f"/documentos/{did}/validar")
        assert en_cola(did) is None and clas(did) is None and doc(did).estado == "pendiente_clasificacion"
    assert ia.llamadas == 0
    assert "Todavía no hay facturas de compra" in ver(c, "/panel")      # no suman al gasto


def test_una_compra_anulada_no_se_clasifica_ni_suma(ia):
    c, cid, _ = escenario()
    did = guardar(c, _compra_manual(cid, proveedor_nuevo(), "001-001-000820004"))
    with SessionLocal() as db:
        usuario = db.merge(usuario_de(c))
        cola.encolar(db, usuario, docs.obtener(db, usuario, did))
        db.commit()
    post(c, f"/registro-manual/{did}/anular", {"motivo": "no corresponde"})
    assert en_cola(did) is None
    enviar(c, "/ia/clasificar-pendientes")
    enviar(c, f"/documentos/{did}/clasificar")
    assert ia.llamadas == 0 and "Todavía no hay facturas de compra" in ver(c, "/panel")


def test_editar_las_lineas_vuelve_a_pendiente_y_editar_otra_cosa_no(ia):
    c, cid, _ = escenario()
    prov = proveedor_nuevo()
    datos = _compra_manual(cid, prov, "001-001-000820005")
    did = guardar(c, datos)
    enviar(c, f"/documentos/{did}/clasificar")
    categoria = doc(did).categoria_id
    assert post(c, f"/registro-manual/{did}/editar", {**datos, "fecha": "2026-11-04"}).status_code == 303
    assert (doc(did).estado, doc(did).categoria_id, clas(did) is not None) == ("clasificado", categoria, True)
    cambiado = {**datos, "linea_descripcion": ["Asesoría", "Medicinas"]}
    assert post(c, f"/registro-manual/{did}/editar", cambiado).status_code == 303
    assert (doc(did).estado, doc(did).categoria_id, clas(did)) == ("pendiente_clasificacion", None, None)
    assert ia.llamadas == 1


def test_baja_confianza_en_compra_manual_no_se_valida_sin_revision(ia):
    c, cid, _ = escenario()
    ia.por_palabra = {"asesoría": (0, 0.2)}
    did = guardar(c, _compra_manual(cid, proveedor_nuevo(), "001-001-000820006"))
    enviar(c, f"/documentos/{did}/clasificar")
    enviar(c, f"/documentos/{did}/validar")
    assert doc(did).estado == "requiere_revision"                    # RN-04 (Fase 3) sigue mandando
