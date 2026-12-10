"""Correcciones: consentimiento (OpenAI), clave de 49 dígitos leída por OCR/IA, propina e ICE, actividad del proveedor
y persona beneficiaria en Vivienda. La IA y el OCR están simulados."""
from decimal import Decimal

from sqlalchemy import select

from app.database import SessionLocal
from app.models.contribuyente import Consentimiento
from app.models.documento import Documento
from app.modules.ia import privacidad
from app.modules.usuarios import consentimiento as texto_consent
from tests.ayudas import crear_contribuyente, entrar, enviar, ver
from tests.ayudas_ia import categorias, doc, escenario, ia, importar, nueva_factura  # noqa: F401
from tests.ayudas_ocr import (datos_de, escaneo, factura, respuesta_de, subir_uno, tesseract_falso,  # noqa: F401
                              validar, vision)
from tests.ayudas_registro import documentos, factura_form, guardar, rechazado
from tests.ayudas_sri import factura as factura_xml
from scripts import generar_ejemplos_ocr as g


def _jpg(f) -> bytes:
    return g.en_bytes(g.imagen(f), "JPEG")


def _mala(clave: str) -> str:
    """La misma clave con el dígito verificador cambiado."""
    return clave[:-1] + str((int(clave[-1]) + 1) % 10)


# ------------------------------------------------------------------ 1. consentimiento
def test_el_consentimiento_avisa_que_imagenes_y_datos_pueden_ir_a_openai():
    assert "OpenAI" in texto_consent.TEXTO and "imágenes" in texto_consent.TEXTO
    assert texto_consent.VERSION == "1.1"
    c = entrar()
    cid = crear_contribuyente(c)
    assert "OpenAI" in ver(c, f"/contribuyentes/{cid}/editar")


def test_un_consentimiento_anterior_pide_aceptar_el_texto_nuevo():
    c = entrar()
    cid = crear_contribuyente(c)
    enviar(c, f"/contribuyentes/{cid}/credenciales", acepta_consentimiento="on")
    with SessionLocal() as db:
        db.scalar(select(Consentimiento).where(Consentimiento.contribuyente_id == cid)).version_texto = "1.0"
        db.commit()
    pagina = ver(c, f"/contribuyentes/{cid}/editar")
    assert 'name="acepta_consentimiento"' in pagina and "OpenAI" in pagina
    enviar(c, f"/contribuyentes/{cid}/credenciales", acepta_consentimiento="on")
    with SessionLocal() as db:
        versiones = [x.version_texto for x in db.scalars(select(Consentimiento).where(
            Consentimiento.contribuyente_id == cid).order_by(Consentimiento.id))]
    assert versiones == ["1.0", "1.1"]
    assert 'name="acepta_consentimiento"' not in ver(c, f"/contribuyentes/{cid}/editar")


# ------------------------------------------------------------------ 2. clave de acceso leída
def test_una_clave_con_digito_verificador_malo_queda_vacia(vision):
    c, cid, ruc = escenario()
    f = factura(ruc)
    vision.lecturas.append(respuesta_de(f, clave_acceso=_mala(f.clave), numero_autorizacion=_mala(f.clave)))
    eid = subir_uno(c, cid, "foto.jpg", _jpg(f))
    datos = datos_de(eid)
    assert datos["clave_acceso"] == "" and datos["numero_autorizacion"] == ""
    assert "clave de acceso" in ver(c, f"/facturas-escaneadas/{eid}").lower()
    assert "escríbala a mano" in escaneo(eid).avisos


def test_una_clave_incompleta_no_se_completa(vision):
    c, cid, ruc = escenario()
    f = factura(ruc)
    vision.lecturas.append(respuesta_de(f, clave_acceso=f.clave[:48], numero_autorizacion=None))
    eid = subir_uno(c, cid, "foto.jpg", _jpg(f))
    assert datos_de(eid)["clave_acceso"] == ""


def test_una_clave_buena_escrita_en_grupos_se_conserva_sin_espacios(vision):
    c, cid, ruc = escenario()
    f = factura(ruc)
    en_grupos = " ".join(f.clave[i:i + 10] for i in range(0, 49, 10))
    vision.lecturas.append(respuesta_de(f, clave_acceso=en_grupos, numero_autorizacion="1234567890"))
    eid = subir_uno(c, cid, "foto.jpg", _jpg(f))
    assert datos_de(eid)["clave_acceso"] == f.clave and datos_de(eid)["numero_autorizacion"] == "1234567890"


def test_el_ocr_local_tampoco_deja_una_clave_invalida(tesseract_falso, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "OCR_MOTOR", "local")
    c, cid, ruc = escenario()
    f = factura(ruc)
    tesseract_falso.texto = f"R.U.C.: {f.ruc}\nNo. {f.numero}\n{_mala(f.clave)}\nTOTAL 14.49"
    eid = subir_uno(c, cid, "foto.jpg", _jpg(f))
    datos = datos_de(eid)
    assert datos["clave_acceso"] == "" and datos["numero_autorizacion"] == ""
    assert datos["numero"] == f.numero


# ------------------------------------------------------------------ 3. propina e ICE
def test_una_factura_escaneada_con_propina_e_ice_se_puede_validar(vision):
    c, cid, ruc = escenario()
    f = factura(ruc)
    total = f.total + Decimal("1.26") + Decimal("0.50")
    vision.lecturas.append(respuesta_de(f, propina=1.26, ice=0.50, total=float(total)))
    eid = subir_uno(c, cid, "foto.jpg", _jpg(f))
    assert datos_de(eid)["propina"] == "1.26" and datos_de(eid)["ice"] == "0.50"
    r = validar(c, eid, f, propina="1.26", ice="0.50", total=str(total))
    assert r.status_code == 303, r.text
    d = doc(escaneo(eid).documento_id)
    assert (d.propina, d.ice, d.total) == (Decimal("1.26"), Decimal("0.50"), total)
    assert (d.base_imponible, d.iva) == (f.subtotal, f.iva)
    assert "Propina" in ver(c, f"/documentos/{d.id}")
    assert "Base + IVA no es igual" not in ver(c, "/reportes?tipo=inconsistencias")


def test_sin_propina_ni_ice_el_total_sigue_teniendo_que_cuadrar(vision):
    c, cid, ruc = escenario()
    f = factura(ruc)
    vision.lecturas.append(respuesta_de(f))
    eid = subir_uno(c, cid, "foto.jpg", _jpg(f))
    r = validar(c, eid, f, total=str(f.total + Decimal("1.26")))
    assert "No cuadra" in r.text and escaneo(eid).documento_id is None


def test_el_registro_manual_acepta_propina_e_ice_aparte():
    c, cid, _ = escenario()
    datos = factura_form(cid)
    total = Decimal(datos["total"]) + Decimal("3.00")
    rechazado(c, {**datos, "total": str(total)}, "no cuadra")
    guardar(c, {**datos, "propina": "2.00", "ice": "1.00", "total": str(total)})
    [d] = documentos(cid)
    assert (d.propina, d.ice, d.total) == (Decimal("2.00"), Decimal("1.00"), total)


def _xml_con_propina_e_ice(ruc: str) -> bytes:
    _, xml = factura_xml(ruc, con_sobre=False, lineas=[("Cerveza 330 ml", 1, "10.00", 15)])
    return (xml.replace(b"<propina>0.00</propina><importeTotal>11.50</importeTotal>",
                        b"<propina>1.00</propina><importeTotal>14.50</importeTotal>")
            .replace(b"<totalConImpuestos>",
                     b"<totalConImpuestos><totalImpuesto><codigo>3</codigo><codigoPorcentaje>3011</codigoPorcentaje>"
                     b"<baseImponible>10.00</baseImponible><valor>2.00</valor></totalImpuesto>", 1))


def test_el_xml_del_sri_trae_propina_e_ice_por_separado():
    c, cid, ruc = escenario()
    d = doc(importar(c, cid, _xml_con_propina_e_ice(ruc)))
    assert (d.base_imponible, d.iva, d.ice, d.propina, d.total) == (
        Decimal("10.00"), Decimal("1.50"), Decimal("2.00"), Decimal("1.00"), Decimal("14.50"))


# ------------------------------------------------------------------ 4. actividad del proveedor
def _xml_con_actividad(ruc: str, actividad: str) -> bytes:
    _, xml = factura_xml(ruc, con_sobre=False)
    return xml.replace(b"<infoAdicional>", b'<infoAdicional><campoAdicional nombre="Actividad economica">'
                       + actividad.encode() + b"</campoAdicional>")


def test_la_actividad_del_proveedor_se_envia_a_la_ia(ia):
    c, cid, ruc = escenario()
    doc_id = importar(c, cid, _xml_con_actividad(ruc, "Venta al por menor de medicamentos"))
    assert doc(doc_id).emisor_actividad == "Venta al por menor de medicamentos"
    enviar(c, f"/documentos/{doc_id}/clasificar")
    assert ia.carga()["actividad"] == "Venta al por menor de medicamentos"


def test_sin_actividad_conocida_no_se_inventa(ia):
    c, cid, ruc = escenario()
    doc_id, _ = nueva_factura(c, cid, ruc)
    enviar(c, f"/documentos/{doc_id}/clasificar")
    assert "actividad" not in ia.carga()


def test_la_actividad_se_puede_escribir_en_el_registro_manual_y_en_el_escaneo(vision):
    c, cid, ruc = escenario()
    f = factura(ruc)
    vision.lecturas.append(respuesta_de(f, emisor_actividad="Farmacia"))
    eid = subir_uno(c, cid, "foto.jpg", _jpg(f))
    assert datos_de(eid)["emisor_actividad"] == "Farmacia"
    assert validar(c, eid, f, emisor_actividad="Farmacia").status_code == 303
    assert doc(escaneo(eid).documento_id).emisor_actividad == "Farmacia"
    guardar(c, factura_form(cid, operacion="compra", tipo_identificacion="ruc", identificacion="1790012345001",
                            emisor_actividad="Ferretería"))
    assert "Ferretería" in {d.emisor_actividad for d in documentos(cid)}


# ------------------------------------------------------------------ 4b. beneficiario en Vivienda
def _categoria(nombre: str) -> int:
    return next(i for i, n in categorias() if n == nombre)


def _asignar(c, doc_id: int, nombre: str):
    return enviar(c, f"/documentos/{doc_id}/categoria", categoria_id=str(_categoria(nombre)))


def test_al_ser_vivienda_se_guarda_el_beneficiario_y_se_puede_cambiar(ia):
    c, cid, ruc = escenario()
    doc_id, _ = nueva_factura(c, cid, ruc)
    assert doc(doc_id).beneficiario is None
    _asignar(c, doc_id, "Vivienda")
    assert doc(doc_id).beneficiario == "Comercial Andina S.A."
    r = enviar(c, f"/documentos/{doc_id}/beneficiario", beneficiario="=María Pérez (hija)")
    assert r.status_code == 303
    assert doc(doc_id).beneficiario == "María Pérez (hija)"
    assert "María Pérez" in ver(c, f"/documentos/{doc_id}")
    _asignar(c, doc_id, "Alimentación")
    assert doc(doc_id).beneficiario is None


def test_la_clasificacion_de_la_ia_en_vivienda_tambien_guarda_el_beneficiario(ia):
    ia.por_palabra = {"": (1, 0.95)}               # la segunda categoría ofrecida es Vivienda
    assert categorias()[1][1] == "Vivienda"
    c, cid, ruc = escenario()
    doc_id, _ = nueva_factura(c, cid, ruc)
    enviar(c, f"/documentos/{doc_id}/clasificar")
    assert doc(doc_id).beneficiario == "Comercial Andina S.A."


def test_el_beneficiario_de_otro_usuario_no_se_puede_tocar_ni_se_envia_a_la_ia(ia):
    c, cid, ruc = escenario()
    doc_id, _ = nueva_factura(c, cid, ruc, lineas=[("Arriendo de Rigoberto Quimí", 1, "100.00", 0)])
    _asignar(c, doc_id, "Vivienda")
    enviar(c, f"/documentos/{doc_id}/beneficiario", beneficiario="Rigoberto Quimí")
    assert enviar(entrar(), f"/documentos/{doc_id}/beneficiario", beneficiario="Intruso").status_code == 404
    with SessionLocal() as db:
        d = db.get(Documento, doc_id)
        assert "Rigoberto" not in str(privacidad.construir_carga(d, d.items))


def test_el_beneficiario_sale_en_la_exportacion_y_se_borra_con_el_titular(ia):
    c, cid, ruc = escenario()
    doc_id, _ = nueva_factura(c, cid, ruc)
    _asignar(c, doc_id, "Vivienda")
    assert "beneficiario" in c.get(f"/contribuyentes/{cid}/exportar").text
    enviar(c, f"/contribuyentes/{cid}/eliminar-datos", confirmar="ELIMINAR")
    with SessionLocal() as db:
        assert db.get(Documento, doc_id).beneficiario is None
