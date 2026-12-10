"""RF-OCR-03, 04, 05 y 07: revisión y corrección, validaciones, duplicados, registro y clasificación."""
from datetime import date, timedelta
from html.parser import HTMLParser

import pytest
from sqlalchemy import select

from app.database import SessionLocal
from app.models.documento import Documento
from app.models.ia import ColaIA
from app.models.usuario import Usuario
from app.modules.sri import clave_acceso as ca
from app.modules.sri import ejemplos
from app.modules.usuarios import titular
from app.config import settings
from scripts import generar_ejemplos_ocr as g
from tests.ayudas import crear_contribuyente, ver
from tests.ayudas_ia import categorias, clas, doc, en_cola, escenario, importar
from tests.ayudas_ocr import (accion, bitacora, datos_de, del_contribuyente, escaneo, factura, formulario, leida,
                              respuesta_de, subir_uno, validar, versiones, vision)  # noqa: F401


def _documentos(cid):
    return del_contribuyente(cid)[1]


def _rechazo(c, eid, f, texto, **cambios):
    r = validar(c, eid, f, **cambios)
    assert r.status_code == 400, f"{r.status_code}: se esperaba «{texto}»"
    inicio = r.text.index("No se puede validar todavía")
    lista = r.text[inicio:r.text.index("</div>", inicio)]
    assert texto in lista, lista
    assert escaneo(eid).estado == "por_revisar"


# ------------------------------------------------------------------ pantalla de revisión (RF-OCR-03)
def test_la_revision_muestra_la_imagen_junto_a_los_datos(vision):
    c, cid, eid, f = leida(vision)
    pagina = ver(c, f"/facturas-escaneadas/{eid}")
    assert f'src="/facturas-escaneadas/{eid}/pagina/1"' in pagina
    for valor in (f.ruc, f.razon, f.numero, f.clave, "Arroz 1 kg", "12.60", "1.89", "14.49", f.forma_pago):
        assert f'value="{valor}"' in pagina, valor
    assert "Guardar" in pagina and "Validar y registrar" in pagina and "Descartar" in pagina and "Reprocesar" in pagina
    assert "No se puede validar todavía" not in pagina


class _Formulario(HTMLParser):
    """Lo que enviaría el navegador con el formulario de revisión tal como se muestra."""
    def __init__(self):
        super().__init__()
        self.dentro, self.select, self.datos = False, "", {}

    def handle_starttag(self, etiqueta, atributos):
        a = dict(atributos)
        if etiqueta == "form":
            self.dentro = a.get("id") == "revision"
        elif self.dentro and etiqueta == "input":
            self.datos.setdefault(a["name"], []).append(a.get("value") or "")
        elif self.dentro and etiqueta == "select":
            self.select = a["name"]
        elif self.select and etiqueta == "option" and "selected" in a:
            self.datos[self.select] = [a["value"]]

    def handle_endtag(self, etiqueta):
        if etiqueta == "form":
            self.dentro = False
        elif etiqueta == "select":
            self.select = ""


def test_validar_sin_tocar_nada_no_registra_una_correccion(vision):
    c, cid, eid, f = leida(vision)
    lector = _Formulario()
    lector.feed(ver(c, f"/facturas-escaneadas/{eid}"))
    r = c.post(f"/facturas-escaneadas/{eid}/guardar", data={**lector.datos, "accion": "validar"})
    assert r.status_code == 303, r.text
    assert [a.accion for a in bitacora(eid)] == ["escaneo.cargar", "escaneo.extraer", "escaneo.validar"]
    assert [v.tipo for v in versiones(eid)] == ["extraccion", "validacion"]
    assert _documentos(cid)[0].total == f.total


def test_se_avisa_la_baja_confianza_por_campo(vision):
    c, cid, ruc = escenario()
    f = factura(ruc)
    r = respuesta_de(f)
    r["confianza_campos"]["total"] = 0.4
    vision.lecturas.append(r)
    eid = subir_uno(c, cid, "foto.jpg", g.en_bytes(g.imagen(f), "JPEG"))
    assert "Confianza baja (40 %)" in ver(c, f"/facturas-escaneadas/{eid}")


def test_corregir_conserva_lo_extraido_y_queda_en_la_bitacora(vision):
    c, cid, eid, f = leida(vision)
    r = accion(c, eid, "guardar", **formulario(f, forma_pago="Efectivo", emisor_razon_social="Nombre Corregido S.A."))
    assert r.status_code == 303 and datos_de(eid)["forma_pago"] == "Efectivo"
    extraccion, correccion = versiones(eid)
    assert (extraccion.tipo, correccion.tipo) == ("extraccion", "correccion")
    assert f.razon in extraccion.datos and "Nombre Corregido" in correccion.datos
    editar = [a for a in bitacora(eid) if a.accion == "escaneo.editar"]
    assert len(editar) == 1 and editar[0].usuario_id is not None
    assert "forma_pago: Tarjeta de debito → Efectivo" in editar[0].detalle
    assert "emisor_razon_social modificado" in editar[0].detalle and "Corregido" not in editar[0].detalle
    accion(c, eid, "guardar", **formulario(f, forma_pago="Efectivo", emisor_razon_social="Nombre Corregido S.A."))
    assert len(versiones(eid)) == 2                         # sin cambios no se registra nada
    assert "Historial de datos (2)" in ver(c, f"/facturas-escaneadas/{eid}")


# ------------------------------------------------------------------ validaciones (RF-OCR-04)
@pytest.mark.parametrize("cambios, texto", [
    ({"emisor_ruc": "179001234500"}, "13 dígitos"),
    ({"emisor_ruc": "1790012345009"}, "terminar en 001"),
    ({"emisor_ruc": "abc"}, "13 dígitos"),
    ({"emisor_razon_social": ""}, "Razón social"),
    ({"numero": "001-002-123"}, "000-000-000000000"),
    ({"numero": "1-2-3"}, "000-000-000000000"),
    ({"fecha_emision": "31/02/2026"}, "Fecha de emisión"),
    ({"fecha_emision": (date.today() + timedelta(days=3)).isoformat()}, "Fecha de emisión"),
    ({"numero_autorizacion": "123"}, "10, 37 o 49"),
    ({"clave_acceso": "1" * 48}, "49"),
    ({"total": "14.52"}, "No cuadra"),
    ({"subtotal": "13.60", "total": "15.49"}, "Los ítems suman"),
    ({"total": "-14.49"}, "Total"),
    ({"subtotal": "doce"}, "Subtotal"),
    ({"linea_descripcion": ["", "", ""]}, "Ítem 1"),
    ({"linea_cantidad": ["0", "1", "6"]}, "Ítem 1"),
    ({"linea_subtotal": ["-2.50", "3.50", "6.60"]}, "Ítem 1"),
    ({"linea_descripcion": [], "linea_cantidad": [], "linea_precio_unitario": [], "linea_subtotal": []},
     "al menos un ítem"),
    ({"receptor_identificacion": "1790012345001", "operacion": "venta"}, "emisor debe ser el propio"),
])
def test_cada_validacion_impide_registrar(vision, cambios, texto):
    c, cid, eid, f = leida(vision)
    _rechazo(c, eid, f, texto, **cambios)
    assert _documentos(cid) == []


def test_la_clave_debe_describir_la_factura(vision):
    c, cid, eid, f = leida(vision)
    otra = ca.generar(f.fecha, "factura", f.ruc, "001002", 999999999)
    _rechazo(c, eid, f, "no coincide", clave_acceso=otra, numero_autorizacion=otra)


def test_se_toleran_los_centavos_de_redondeo(vision):
    c, cid, eid, f = leida(vision)
    assert validar(c, eid, f, total="14.50").status_code == 303


def test_un_emisor_igual_al_contribuyente_no_es_una_compra(vision):
    c, cid, ruc = escenario()
    f = factura("1790012345001", ruc=ruc, cliente="Cliente Ejemplo S.A.")
    vision.lecturas.append(respuesta_de(f))
    eid = subir_uno(c, cid, "venta.jpg", g.en_bytes(g.imagen(f), "JPEG"))
    assert escaneo(eid).operacion == "venta"                    # se deduce solo
    _rechazo(c, eid, f, "no puede ser el propio", operacion="compra")
    r = validar(c, eid, f, operacion="venta", receptor_identificacion=ruc)
    assert r.status_code == 400 and "no puede ser el propio contribuyente" in r.text
    assert validar(c, eid, f, operacion="venta").status_code == 303
    [d] = _documentos(cid)
    assert (d.operacion, d.receptor_identificacion, d.estado) == ("venta", "1790012345001", "pendiente_clasificacion")
    assert en_cola(d.id) is None                                # una venta no se clasifica
    assert "no se clasifican" in ver(c, f"/facturas-escaneadas/{eid}")


# ------------------------------------------------------------------ registro y clasificación (RF-OCR-07)
def test_validar_registra_el_documento_y_lo_clasifica(vision):
    c, cid, eid, f = leida(vision)
    r = validar(c, eid, f)
    assert r.status_code == 303
    [d] = _documentos(cid)
    d = doc(d.id)
    assert (d.origen, d.via, d.tipo, d.operacion, d.numero) == ("escaneado", "ocr", "factura", "compra", f.numero)
    assert (d.clave_acceso, d.numero_autorizacion, d.forma_pago) == (f.clave, f.clave, f.forma_pago)
    assert (d.base_imponible, d.iva, d.total) == (f.subtotal, f.iva, f.total)
    assert [i.base_imponible for i in d.items] == f.subtotales() and sum(i.iva_valor for i in d.items) == f.iva
    e = escaneo(eid)
    assert (e.estado, e.documento_id) == ("validado", d.id) and e.validado_por and e.validado_en
    assert d.adjunto_archivo == e.archivo
    # RF-OCR-07: se clasificó solo
    assert vision.llamadas == 1 and clas(d.id) is not None and d.categoria_id == categorias()[0][0]
    pagina = ver(c, f"/facturas-escaneadas/{eid}")
    assert "Documento registrado" in pagina and categorias()[0][1] in pagina and "Validar y registrar" not in pagina
    acciones = [a.accion for a in bitacora(eid)]
    assert acciones[:2] == ["escaneo.cargar", "escaneo.extraer"] and acciones[-1] == "escaneo.validar"


def test_con_baja_confianza_queda_para_revision_humana(vision):
    vision.por_palabra = {"arroz": (0, 0.3), "aceite": (0, 0.3), "leche": (0, 0.3)}
    c, cid, eid, f = leida(vision)
    validar(c, eid, f)
    [d] = _documentos(cid)
    assert d.estado == "requiere_revision"                      # RN-04
    assert "Requiere revisión humana (RN-04)" in ver(c, f"/facturas-escaneadas/{eid}")


def test_si_la_ia_de_clasificacion_falla_el_documento_se_conserva(vision, monkeypatch):
    c, cid, eid, f = leida(vision)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    assert validar(c, eid, f).status_code == 303
    [d] = _documentos(cid)
    assert d.estado == "pendiente_clasificacion"
    with SessionLocal() as db:
        assert db.scalar(select(ColaIA).where(ColaIA.documento_id == d.id)) is not None
    assert "OPENAI_API_KEY" in ver(c, f"/facturas-escaneadas/{eid}")


def test_aparece_en_documentos_panel_y_detalle_con_origen_escaneado(vision):
    c, cid, eid, f = leida(vision)
    validar(c, eid, f)
    [d] = _documentos(cid)
    lista = ver(c, f"/documentos?contribuyente={cid}")
    assert f.numero in lista and "Escaneado" in lista
    panel = ver(c, "/panel?origen=escaneado")
    gasto = panel[panel.index('id="gasto-real"'):panel.index('id="ventas-registradas"')]
    assert "Comercial Andina" in gasto and "14,49" in gasto
    detalle = ver(c, f"/documentos/{d.id}")
    assert "Escaneado" in detalle and f.forma_pago in detalle and f'href="/facturas-escaneadas/{eid}"' in detalle
    assert f'action="/documentos/{d.id}/eliminar"' not in detalle


def test_no_se_puede_validar_dos_veces(vision):
    c, cid, eid, f = leida(vision)
    validar(c, eid, f)
    r = validar(c, eid, f)
    assert r.status_code == 303 and "No se puede" in ver(c, r.headers["location"])
    for nombre in ("descartar", "reprocesar", "duplicado"):
        r = accion(c, eid, nombre)
        assert r.status_code == 303
    assert escaneo(eid).estado == "validado" and len(_documentos(cid)) == 1


# ------------------------------------------------------------------ duplicados (RF-OCR-05, RN-01, RN-02)
def _escanear_otra_vez(c, cid, vision, f):
    """La misma factura en otra foto (otro archivo)."""
    vision.lecturas.append(respuesta_de(f))
    return subir_uno(c, cid, "otra.png", g.en_bytes(g.imagen(f, 1000, 1414)))


def test_duplicado_por_clave_o_por_ruc_numero_y_fecha(vision):
    c, cid, eid, f = leida(vision)
    validar(c, eid, f)
    segundo = _escanear_otra_vez(c, cid, vision, f)
    pagina = ver(c, f"/facturas-escaneadas/{segundo}")
    assert "Ya está registrado" in pagina and "RN-01" in pagina and "Marcar como duplicado" in pagina
    for cambios in ({}, {"clave_acceso": "", "numero_autorizacion": ""}):     # por clave y por RUC+número+fecha
        r = validar(c, segundo, f, **cambios)
        assert r.status_code == 400 and "Ya está registrado" in r.text
    assert len(_documentos(cid)) == 1 and escaneo(segundo).estado == "por_revisar"
    accion(c, segundo, "duplicado")
    e = escaneo(segundo)
    assert e.estado == "duplicado" and e.duplicado_de_id == _documentos(cid)[0].id and e.documento_id is None
    assert "escaneo.duplicado" in [a.accion for a in bitacora(segundo)]


def test_el_xml_del_sri_prevalece(vision):
    c, cid, ruc = escenario()
    clave, xml = ejemplos.factura(emisor_ruc="1790012345001", emisor_nombre="Proveedor del SRI", comprador_id=ruc,
                                  comprador_nombre="Comercial Andina S.A.", fecha=date(2026, 11, 3), secuencial=880001,
                                  estab="001", pto="002", lineas=[("Producto", 1, "10.00", 15)])
    did = importar(c, cid, xml)
    antes = doc(did)
    f = factura(ruc, secuencial=880001)                       # mismo RUC, número y fecha, con otros montos
    eid = _escanear_otra_vez(c, cid, vision, f)
    assert "prevalece (RN-02)" in ver(c, f"/facturas-escaneadas/{eid}")
    r = validar(c, eid, f, clave_acceso="", numero_autorizacion="")
    assert r.status_code == 400 and "prevalece" in r.text
    despues = doc(did)
    assert (despues.origen, despues.total, despues.emisor_razon_social) == ("sri", antes.total, "Proveedor del SRI")
    assert len(_documentos(cid)) == 1 and clave


def test_el_xml_que_llega_despues_reemplaza_al_escaneo_y_conserva_el_archivo(vision):
    c, cid, ruc = escenario()
    f = factura(ruc, secuencial=880002)
    eid = _escanear_otra_vez(c, cid, vision, f)
    assert validar(c, eid, f, clave_acceso="", numero_autorizacion="").status_code == 303
    _, xml = ejemplos.factura(emisor_ruc=f.ruc, emisor_nombre="Proveedor del SRI", comprador_id=ruc,
                              comprador_nombre="Comercial Andina S.A.", fecha=f.fecha, secuencial=880002,
                              estab="001", pto="002", lineas=[("Producto", 1, "10.00", 15)])
    did = importar(c, cid, xml)
    [d] = _documentos(cid)
    assert (d.id, d.origen) == (did, "sri") and d.adjunto_archivo == escaneo(eid).archivo
    assert (settings.FILES_DIR / d.adjunto_archivo).exists()
    pagina = ver(c, f"/facturas-escaneadas/{eid}")
    assert "origen SRI" in pagina and "reemplazó los datos de este escaneo" in pagina


def test_duplicado_aunque_otros_datos_esten_mal(vision):
    c, cid, eid, f = leida(vision)
    validar(c, eid, f)
    segundo = _escanear_otra_vez(c, cid, vision, f)
    accion(c, segundo, "guardar", **formulario(f, numero="mal", fecha_emision="", total="1"))
    assert "Ya está registrado" in ver(c, f"/facturas-escaneadas/{segundo}")      # por la clave de acceso


def test_no_se_puede_marcar_duplicado_lo_que_no_lo_es(vision):
    c, cid, eid, f = leida(vision)
    accion(c, eid, "duplicado")
    assert escaneo(eid).estado == "por_revisar"


def test_otro_contribuyente_no_cuenta_como_duplicado(vision):
    c, cid, eid, f = leida(vision)
    validar(c, eid, f)
    otro_cid = crear_contribuyente(c)
    from app.models.contribuyente import Contribuyente
    with SessionLocal() as db:
        otro_ruc = db.get(Contribuyente, otro_cid).identificacion
    g2 = factura(otro_ruc, secuencial=f.secuencial)
    eid2 = _escanear_otra_vez(c, otro_cid, vision, g2)
    assert "Ya está registrado" not in ver(c, f"/facturas-escaneadas/{eid2}")


# ------------------------------------------------------------------ descarte y derechos del titular
def test_descartar_es_logico(vision):
    c, cid, eid, f = leida(vision)
    archivo = escaneo(eid).archivo
    accion(c, eid, "descartar")
    e = escaneo(eid)
    assert e.estado == "descartado" and e.eliminado_en is not None and e.eliminado_por
    assert (settings.FILES_DIR / archivo).exists() and len(versiones(eid)) == 1     # nada se borra (RN-07)
    assert "escaneo.descartar" in [a.accion for a in bitacora(eid)]
    pagina = ver(c, f"/facturas-escaneadas/{eid}")
    assert "Descartado" in pagina and 'value="validar"' not in pagina and "/reprocesar" not in pagina
    assert validar(c, eid, f).status_code == 303 and _documentos(cid) == []


def test_el_panel_cuenta_lo_pendiente_de_revisar(vision):
    c, cid, eid, f = leida(vision)
    assert 'id="ocr-por-revisar">1<' in ver(c, "/panel")
    validar(c, eid, f)
    assert 'id="ocr-por-revisar">0<' in ver(c, "/panel")


def test_eliminar_los_datos_del_titular_incluye_los_escaneos(vision):
    c, cid, eid, f = leida(vision)
    archivo = escaneo(eid).archivo
    from app.models.contribuyente import Contribuyente
    with SessionLocal() as db:
        contribuyente = db.get(Contribuyente, cid)
        [exportado] = titular.exportar(contribuyente, db)["facturas_escaneadas"]
        assert exportado["datos_leidos"]["numero"] == f.numero and exportado["enviado_a_openai"] is True
        usuario = db.scalar(select(Usuario).where(Usuario.correo == c.correo))
        titular.eliminar_datos(db, contribuyente, usuario.id)
        db.commit()
    e = escaneo(eid)
    assert (e.estado, e.archivo, e.datos, e.nombre_original) == ("descartado", None, "", "")
    assert not (settings.FILES_DIR / archivo).exists() and all(v.datos == "" for v in versiones(eid))
    with SessionLocal() as db:
        assert db.scalar(select(Documento).where(Documento.contribuyente_id == cid,
                                                 Documento.eliminado_en.is_(None))) is None
