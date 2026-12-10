"""RF-SRI-04/05/06/10, RN-01/03 y RF-DOC: importar XML (carga manual), cifrado, duplicados, notas de crédito y pantallas."""
import io
import time
import zipfile
from datetime import date

from sqlalchemy import func, select

from app.config import settings
from app.database import SessionLocal
from app.models.auditoria import Auditoria
from app.models.documento import Documento, DocumentoItem, Sincronizacion
from app.modules.sri import ejemplos
from app.security import archivos
from tests.ayudas import entrar, enviar, token
from tests.ayudas_ia import marcar_eliminado
from tests.ayudas_sri import PROVEEDOR, contribuyente_con_credenciales, factura, nota_credito, numero_de, retencion


def _subir(c, cid, *archivos_, ruta="/sincronizacion-sri/xml"):
    files = [("archivos", (n, d, "application/octet-stream")) for n, d in archivos_]
    return c.post(ruta, data={"contribuyente_id": str(cid), "csrf": token(c)}, files=files)


def _docs(cid):
    with SessionLocal() as db:
        return list(db.scalars(select(Documento).where(Documento.contribuyente_id == cid).order_by(Documento.id)))


def _sync_ultima(cid):
    with SessionLocal() as db:
        return db.scalar(select(Sincronizacion).where(Sincronizacion.contribuyente_id == cid).order_by(Sincronizacion.id.desc()))


# ------------------------------------------------------------------ importación y respaldo cifrado
def test_cargar_xml_crea_el_documento_con_sus_datos_e_items():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    clave, xml = factura(ruc, secuencial=12345)
    r = _subir(c, cid, ("factura.xml", xml))
    assert r.status_code == 303
    [d] = _docs(cid)
    assert (d.clave_acceso, d.numero, d.tipo, d.operacion, d.origen, d.via) == (clave, "001-002-000012345", "factura", "compra", "sri", "xml_manual")
    assert (d.emisor_ruc, d.emisor_razon_social, d.fecha_emision) == (PROVEEDOR[0], PROVEEDOR[1], date(2026, 11, 3))
    assert (float(d.base_imponible), float(d.iva), float(d.total)) == (6.0, 0.53, 6.53)
    assert d.estado == "pendiente_clasificacion" and d.eliminado_en is None
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(DocumentoItem).where(DocumentoItem.documento_id == d.id)) == 2
    s = _sync_ultima(cid)
    assert (s.estado, s.descargados, s.duplicados, s.errores, s.canal) == ("completada", 1, 0, 0, "xml_manual")


def test_xml_y_ride_se_guardan_cifrados_y_se_recuperan_identicos():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    clave, xml = factura(ruc)
    pdf = ejemplos.ride_pdf(["RIDE de prueba", clave])
    _subir(c, cid, ("f1.xml", xml), ("f1.pdf", pdf))
    [d] = _docs(cid)
    assert d.xml_archivo and d.ride_archivo and d.xml_sha256
    for nombre, original in ((d.xml_archivo, xml), (d.ride_archivo, pdf)):
        en_disco = (settings.FILES_DIR / nombre).read_bytes()
        assert en_disco != original and PROVEEDOR[1].encode() not in en_disco and b"%PDF" not in en_disco
        assert archivos.leer_descifrado(nombre) == original
    # y la pantalla los entrega descifrados, siempre como descarga
    r = c.get(f"/documentos/{d.id}/archivo/xml")
    assert r.status_code == 200 and r.content == xml and "attachment" in r.headers["content-disposition"]
    assert r.headers["x-content-type-options"] == "nosniff"
    r = c.get(f"/documentos/{d.id}/archivo/ride")
    assert r.content == pdf and r.headers["content-type"] == "application/pdf"


def test_un_pdf_que_no_es_pdf_no_se_conserva_como_ride():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    _, xml = factura(ruc)
    _subir(c, cid, ("x.xml", xml), ("x.pdf", b"<html>no soy un pdf</html>"))
    [d] = _docs(cid)
    assert d.ride_archivo is None and d.xml_archivo


# ------------------------------------------------------------------ duplicados (RN-01 / RF-SRI-06)
def test_la_misma_clave_de_acceso_no_se_duplica_ni_toca_lo_guardado():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    _, xml = factura(ruc)
    _subir(c, cid, ("a.xml", xml))
    [d1] = _docs(cid)
    _subir(c, cid, ("copia.xml", xml), ("otra_copia.xml", xml))
    docs = _docs(cid)
    assert len(docs) == 1 and docs[0].xml_archivo == d1.xml_archivo      # no se reescribió nada
    s = _sync_ultima(cid)
    assert (s.descargados, s.duplicados) == (0, 2)


def test_duplicado_dentro_del_mismo_lote():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    _, xml = factura(ruc)
    _subir(c, cid, ("a.xml", xml), ("b.xml", xml))
    assert len(_docs(cid)) == 1
    s = _sync_ultima(cid)
    assert (s.descargados, s.duplicados) == (1, 1)


def test_la_base_impide_claves_repetidas_aunque_falle_la_validacion():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    clave, xml = factura(ruc)
    _subir(c, cid, ("a.xml", xml))
    import sqlalchemy.exc
    with SessionLocal() as db:
        db.add(Documento(contribuyente_id=cid, tipo="factura", numero="x", fecha_emision=date.today(), emisor_ruc="1",
                         emisor_razon_social="x", clave_acceso=clave))
        try:
            db.commit()
            assert False, "debió fallar la restricción de unicidad"
        except sqlalchemy.exc.IntegrityError:
            db.rollback()


def test_el_mismo_comprobante_puede_estar_en_dos_contribuyentes_distintos():
    c = entrar("contador")
    cid1, ruc1 = contribuyente_con_credenciales(c)
    cid2, _ruc2 = contribuyente_con_credenciales(c)
    _, xml = factura(ruc1)
    _subir(c, cid1, ("a.xml", xml))
    r = _subir(c, cid2, ("a.xml", xml))
    assert r.status_code == 303
    assert len(_docs(cid1)) == 1 and len(_docs(cid2)) == 0         # el 2.º no es su comprobante (otro RUC)
    s = _sync_ultima(cid2)
    assert s.errores == 1 and "no pertenece a este contribuyente" in s.detalle_errores


def test_un_documento_eliminado_se_restaura_al_reimportar():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    _, xml = factura(ruc)
    _subir(c, cid, ("a.xml", xml))
    [d] = _docs(cid)
    viejo = d.xml_archivo
    marcar_eliminado(d.id)      # los del SRI ya no se eliminan desde la pantalla; puede haberlos de versiones previas
    assert (settings.FILES_DIR / viejo).exists()                                # los archivos se conservan
    assert c.get(f"/documentos/{d.id}").status_code == 404
    _subir(c, cid, ("a.xml", xml))
    docs = _docs(cid)
    assert len(docs) == 1 and docs[0].id == d.id and docs[0].eliminado_en is None
    assert not (settings.FILES_DIR / viejo).exists() and (settings.FILES_DIR / docs[0].xml_archivo).exists()
    with SessionLocal() as db:
        acciones = [a.accion for a in db.scalars(select(Auditoria).where(Auditoria.entidad == "documento", Auditoria.entidad_id == str(d.id)))]
    assert acciones == ["documento.crear", "documento.restaurar"]


# ------------------------------------------------------------------ pertenencia y rechazos
def test_xml_de_otro_contribuyente_se_rechaza():
    c = entrar("contador")
    cid, _ = contribuyente_con_credenciales(c)
    _, xml = factura("1799999999001")                  # comprador distinto
    _subir(c, cid, ("ajena.xml", xml))
    assert _docs(cid) == []
    s = _sync_ultima(cid)
    assert (s.estado, s.errores) == ("completada_con_errores", 1)


def test_cedula_de_persona_natural_coincide_con_su_ruc():
    c = entrar("contador")
    cid, _ = contribuyente_con_credenciales(c, ruc="1712345678")            # cédula de 10 dígitos
    _, xml = factura("1712345678001")                                       # el XML lleva el RUC (cédula + 001)
    _subir(c, cid, ("a.xml", xml))
    assert len(_docs(cid)) == 1


def test_archivos_invalidos_se_informan_sin_detener_el_lote():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    _, bueno = factura(ruc)
    _subir(c, cid, ("malo.xml", b"<html>no</html>"), ("bueno.xml", bueno), ("vacio.xml", b""))
    assert len(_docs(cid)) == 1
    s = _sync_ultima(cid)
    assert (s.descargados, s.errores) == (1, 2)
    assert "malo.xml" in s.detalle_errores and "vacio.xml" in s.detalle_errores


def test_subir_sin_archivos_xml_muestra_aviso():
    c = entrar("contador")
    cid, _ = contribuyente_con_credenciales(c)
    r = _subir(c, cid, ("notas.txt", b"hola"))
    assert "Seleccione al menos un archivo" in c.get(r.headers["location"]).text


def test_si_falta_la_clave_de_cifrado_no_se_importa(monkeypatch):
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    _, xml = factura(ruc)
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", "")
    r = _subir(c, cid, ("a.xml", xml))
    assert "ENCRYPTION_KEY" in c.get(r.headers["location"]).text
    assert _docs(cid) == []


def test_zip_con_xml_y_pdf_emparejados():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w") as z:
        for i in range(3):
            clave, xml = factura(ruc)
            z.writestr(f"carpeta/{clave}.xml", xml)
            if i < 2:
                z.writestr(f"carpeta/{clave}.pdf", ejemplos.ride_pdf([clave]))
        z.writestr("leeme.txt", "ignorar")
    _subir(c, cid, ("comprobantes.zip", memoria.getvalue()))
    docs = _docs(cid)
    assert len(docs) == 3 and sum(1 for d in docs if d.ride_archivo) == 2
    assert "ignorados" in _sync_ultima(cid).detalle_errores


def test_zip_corrupto_se_informa():
    c = entrar("contador")
    cid, _ = contribuyente_con_credenciales(c)
    r = _subir(c, cid, ("mal.zip", b"PK-esto-no-es-un-zip"))
    html = c.get(r.headers["location"]).text
    assert "Seleccione al menos un archivo" in html and "no es un ZIP válido" in html


# ------------------------------------------------------------------ notas de crédito (RF-SRI-10 / RN-03)
def test_nota_de_credito_se_liga_a_su_factura_si_la_factura_llega_primero():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    clave_f, xml_f = factura(ruc, secuencial=4000)
    clave_n, xml_n = nota_credito(ruc, numero_de(clave_f))
    _subir(c, cid, ("f.xml", xml_f), ("n.xml", xml_n))
    por_clave = {d.clave_acceso: d for d in _docs(cid)}
    assert por_clave[clave_n].factura_relacionada_id == por_clave[clave_f].id
    detalle = c.get(f"/documentos/{por_clave[clave_n].id}").text
    assert f"/documentos/{por_clave[clave_f].id}" in detalle
    assert "Notas de crédito de esta factura" in c.get(f"/documentos/{por_clave[clave_f].id}").text


def test_nota_de_credito_que_llega_antes_se_liga_cuando_llega_la_factura():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    clave_f, xml_f = factura(ruc, secuencial=4100)
    clave_n, xml_n = nota_credito(ruc, numero_de(clave_f))
    _subir(c, cid, ("n.xml", xml_n))
    [n] = _docs(cid)
    assert n.factura_relacionada_id is None
    assert "Factura no encontrada" in c.get(f"/documentos/{n.id}").text
    _subir(c, cid, ("f.xml", xml_f))
    por_clave = {d.clave_acceso: d for d in _docs(cid)}
    assert por_clave[clave_n].factura_relacionada_id == por_clave[clave_f].id


def test_la_nota_de_credito_no_se_liga_a_una_factura_de_otro_proveedor():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    clave_f, xml_f = factura(ruc, secuencial=4200, proveedor=("1791234567001", "Otro Proveedor S.A."))
    _, xml_n = nota_credito(ruc, numero_de(clave_f))      # mismo número de factura pero emisor distinto
    _subir(c, cid, ("f.xml", xml_f), ("n.xml", xml_n))
    nc = [d for d in _docs(cid) if d.tipo == "nota_credito"][0]
    assert nc.factura_relacionada_id is None


def test_en_el_listado_la_nota_de_credito_resta():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    clave_f, xml_f = factura(ruc, secuencial=4300)
    _, xml_n = nota_credito(ruc, numero_de(clave_f))
    _subir(c, cid, ("f.xml", xml_f), ("n.xml", xml_n))
    html = c.get("/documentos?tipo=nota_credito").text
    assert "- $ 4,03" in html


# ------------------------------------------------------------------ retenciones
def test_retencion_recibida_se_importa_como_venta_con_su_detalle():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    _, xml = retencion(ruc, "001-002-000012345")
    _subir(c, cid, ("r.xml", xml))
    [d] = _docs(cid)
    assert (d.tipo, d.operacion, d.periodo_fiscal, float(d.total)) == ("retencion", "venta", "2026-11", 6.25)
    with SessionLocal() as db:
        items = list(db.scalars(select(DocumentoItem).where(DocumentoItem.documento_id == d.id)))
    assert sorted((i.impuesto, float(i.valor_retenido)) for i in items) == [("iva", 4.5), ("renta", 1.75)]
    html = c.get(f"/documentos/{d.id}").text
    assert "Impuestos retenidos" in html and "RENTA" in html and "$ 6,25" in html
    assert PROVEEDOR[1] in c.get("/documentos").text           # en el listado: el agente que retuvo, no el propio contribuyente


# ------------------------------------------------------------------ auditoría y permisos
def test_cada_documento_importado_queda_en_la_bitacora_de_auditoria():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    _, xml = factura(ruc)
    _subir(c, cid, ("a.xml", xml))
    [d] = _docs(cid)
    with SessionLocal() as db:
        a = db.scalar(select(Auditoria).where(Auditoria.accion == "documento.crear", Auditoria.entidad_id == str(d.id)))
    assert a is not None and a.usuario_id and "Factura 001-002-" in a.detalle and "xml_manual" in a.detalle


def test_otro_usuario_no_ve_ni_descarga_los_documentos_ajenos():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    _, xml = factura(ruc)
    _subir(c, cid, ("a.xml", xml))
    [d] = _docs(cid)
    otro = entrar("contador")
    assert otro.get(f"/documentos/{d.id}").status_code == 404
    assert otro.get(f"/documentos/{d.id}/archivo/xml").status_code == 404
    assert enviar(otro, f"/documentos/{d.id}/eliminar").status_code == 404
    assert PROVEEDOR[1] not in otro.get("/documentos").text
    assert _subir(otro, cid, ("a.xml", xml)).status_code == 404            # tampoco puede cargar en un contribuyente ajeno


def test_el_rol_contribuyente_solo_consulta_sus_documentos():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    # el contribuyente se asocia por correo del titular
    from tests.ayudas import crear_usuario
    correo = crear_usuario("contribuyente")
    enviar(c, f"/contribuyentes/{cid}", identificacion=ruc, nombre="Comercial Andina S.A.", tipo="juridica",
           correo_titular=correo, activo="on")
    _, xml = factura(ruc)
    _subir(c, cid, ("a.xml", xml))
    [d] = _docs(cid)
    solo = entrar("contribuyente", correo=correo)
    assert PROVEEDOR[1] in solo.get("/documentos").text
    assert solo.get(f"/documentos/{d.id}").status_code == 200
    assert "Eliminar documento" not in solo.get(f"/documentos/{d.id}").text
    assert enviar(solo, f"/documentos/{d.id}/eliminar").status_code == 403
    assert solo.get("/sincronizacion-sri").status_code == 403
    assert _subir(solo, cid, ("a.xml", xml)).status_code == 403


def test_subir_exige_csrf_y_sesion():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    _, xml = factura(ruc)
    r = c.post("/sincronizacion-sri/xml", data={"contribuyente_id": str(cid), "csrf": "malo"},
               files=[("archivos", ("a.xml", xml, "text/xml"))])
    assert r.status_code == 403
    from tests.ayudas import nuevo_cliente
    r = nuevo_cliente().post("/sincronizacion-sri/xml", data={"contribuyente_id": str(cid)})
    assert r.status_code in (303, 403) and _docs(cid) == []


# ------------------------------------------------------------------ listado: filtros y búsqueda (RF-DOC)
def _cargar_variados(c, cid, ruc):
    _, f1 = factura(ruc, fecha=date(2026, 11, 3), secuencial=7001, proveedor=("1790012345001", "Supermercados La Estrella S.A."))
    _, f2 = factura(ruc, fecha=date(2026, 10, 15), secuencial=7002, proveedor=("1791234567001", "Farmacias Cruz Azul S.A."))
    clave_r, r1 = retencion(ruc, "001-002-000007001", fecha=date(2026, 11, 12))
    _subir(c, cid, ("1.xml", f1), ("2.xml", f2), ("3.xml", r1))
    return clave_r


def test_listado_con_busqueda_y_filtros():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    clave_r = _cargar_variados(c, cid, ruc)
    todo = c.get(f"/documentos?contribuyente={cid}").text
    assert "Supermercados La Estrella" in todo and "Farmacias Cruz Azul" in todo and "3 documento(s)" in todo
    assert "Farmacias" not in c.get("/documentos?q=estrella").text                       # razón social, sin mayúsculas
    assert "Farmacias" in c.get("/documentos?q=1791234567001").text                     # por RUC
    assert "Farmacias" in c.get("/documentos?q=000007002").text                         # por número
    assert "1 documento(s)" in c.get(f"/documentos?q={clave_r}").text                   # por clave de acceso
    assert "1 documento(s)" in c.get("/documentos?tipo=retencion").text
    assert "2 documento(s)" in c.get("/documentos?tipo=factura").text
    assert "1 documento(s)" in c.get("/documentos?desde=2026-11-01&hasta=2026-11-05").text
    assert "3 documento(s)" in c.get("/documentos?origen=sri").text and "Ningún documento" in c.get("/documentos?origen=manual").text
    assert "Ningún documento" in c.get("/documentos?estado=validado").text
    assert "3 documento(s)" in c.get("/documentos?estado=pendiente_clasificacion").text


def test_filtros_hostiles_no_rompen_el_listado():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    _cargar_variados(c, cid, ruc)
    for q in ("%", "_", "' OR 1=1 --", "<script>alert(1)</script>", "\\"):
        r = c.get("/documentos", params={"q": q})
        assert r.status_code == 200 and "<script>alert(1)</script>" not in r.text
    assert c.get("/documentos?pagina=abc&desde=no&categoria=x&contribuyente=9999999999").status_code == 200
    assert "Ningún documento" in c.get("/documentos?q=%25").text                          # «%» no es comodín


def test_paginacion_del_listado():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w") as z:
        for i in range(55):
            clave, xml = factura(ruc, fecha=date(2026, 11, 1 + i % 28))
            z.writestr(f"{clave}.xml", xml)
    _subir(c, cid, ("lote.zip", memoria.getvalue()))
    p1 = c.get(f"/documentos?contribuyente={cid}").text
    assert "55 documento(s)" in p1 and "Página 1 de 2" in p1 and "pagina=2" in p1
    p2 = c.get(f"/documentos?contribuyente={cid}&pagina=2").text
    assert "Página 2 de 2" in p2 and "← Anterior" in p2 and p2.count("/documentos/") >= 5


# ------------------------------------------------------------------ rendimiento: lote de 500+ sin bloquear la app
def test_lote_de_600_comprobantes_se_importa_en_segundo_plano_sin_bloquear(monkeypatch):
    monkeypatch.setattr(settings, "SRI_TRABAJOS", "hilo")        # hilos reales, como en producción
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    memoria = io.BytesIO()
    claves = []
    with zipfile.ZipFile(memoria, "w", zipfile.ZIP_DEFLATED) as z:
        for i in range(600):
            clave, xml = ejemplos.factura(emisor_ruc=PROVEEDOR[0], emisor_nombre=PROVEEDOR[1], comprador_id=ruc,
                                          comprador_nombre="Comercial Andina S.A.", fecha=date(2026, 11, 1 + i % 28),
                                          secuencial=900000 + i, estab="001", pto="003",
                                          lineas=[(f"Producto {i}", 1 + i % 4, "2.50", 15), ("Servicio", 1, "1.00", 0)])
            claves.append(clave)
            z.writestr(f"{clave}.xml", xml)
    inicio = time.monotonic()
    r = _subir(c, cid, ("lote600.zip", memoria.getvalue()))
    assert r.status_code == 303 and time.monotonic() - inicio < 5           # la petición vuelve enseguida
    # Mientras el hilo trabaja, la aplicación sigue respondiendo.
    tiempos = []
    fin = time.monotonic() + 120
    while time.monotonic() < fin:
        t0 = time.monotonic()
        assert c.get("/panel").status_code == 200 and c.get("/documentos").status_code == 200
        tiempos.append(time.monotonic() - t0)
        s = _sync_ultima(cid)
        if s.estado not in ("en_cola", "en_curso"):
            break
        time.sleep(0.2)
    s = _sync_ultima(cid)
    assert (s.estado, s.descargados, s.duplicados, s.errores, s.encontrados) == ("completada", 600, 0, 0, 600), s.mensaje
    assert max(tiempos) < 3, f"la web se bloqueó {max(tiempos):.1f} s mientras se importaba"
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Documento).where(Documento.contribuyente_id == cid)) == 600
        assert db.scalar(select(func.count()).select_from(Auditoria).where(Auditoria.accion == "documento.crear")) >= 600
    # volver a cargar el mismo lote no duplica nada y es rápido (RF-SRI-06)
    r = _subir(c, cid, ("lote600.zip", memoria.getvalue()))
    for _ in range(300):
        s = _sync_ultima(cid)
        if s.estado not in ("en_cola", "en_curso"):
            break
        time.sleep(0.2)
    assert (s.descargados, s.duplicados) == (0, 600)
