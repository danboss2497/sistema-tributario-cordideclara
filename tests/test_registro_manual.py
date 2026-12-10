"""RF-REG-01/02/03/05/07 y RN-01/03/05/07 por la pantalla de registro manual, con permisos y CSRF."""
from datetime import date
from decimal import Decimal

from app.config import settings
from app.database import SessionLocal
from app.models.documento import Documento
from app.models.usuario import Usuario
from app.modules.documentos import totales
from app.modules.sri import clave_acceso as ca
from tests.ayudas import crear_contribuyente, entrar, enviar, nuevo_cliente, ruc_nuevo, ver
from tests.ayudas_ia import doc, escenario, nueva_factura, usuario_de
from tests.ayudas_registro import (CEDULA, CLIENTE, bitacora, documentos, factura_form, guardar, nota_form, post,
                                   rechazado, retencion_form)


def _neto(doc_id: int) -> Decimal:
    with SessionLocal() as db:
        return totales.total_neto(db, db.get(Documento, doc_id))


def _resumen(c, origen: str = ""):
    with SessionLocal() as db:
        u = db.get(Usuario, usuario_de(c).id)
        return (totales.ventas_registradas(db, u, origen)[0], totales.retenciones_de_compra(db, u, origen),
                totales.gasto_por_categoria(db, u, origen)[0])


# ------------------------------------------------------------------ altas
def test_la_pantalla_ofrece_los_tres_tipos_y_la_plantilla():
    c, cid, _ = escenario()
    for tipo in ("factura", "nota_credito", "retencion"):
        html = ver(c, f"/registro-manual?tipo={tipo}&contribuyente={cid}")
        assert f'href="/registro-manual/plantilla/{tipo}"' in html and "Maqueta" not in html
    assert 'name="operacion"' in ver(c, "/registro-manual")


def test_la_opcion_compra_se_puede_quitar(monkeypatch):
    monkeypatch.setattr(settings, "REG_PERMITIR_COMPRAS", False)
    c, cid, _ = escenario()
    assert 'id="operacion"' not in ver(c, "/registro-manual")
    rechazado(c, factura_form(cid, operacion="compra"), "Tipo de operación no admitido")


def test_alta_de_factura_de_venta_con_bases_por_tarifa():
    c, cid, ruc = escenario()
    datos = factura_form(cid)
    did = guardar(c, datos)
    d = doc(did)
    assert (d.origen, d.operacion, d.via, d.estado) == ("manual", "venta", "formulario", "pendiente_clasificacion")
    assert (d.emisor_ruc, d.receptor_identificacion, d.receptor_nombre) == (ruc, CLIENTE[0], CLIENTE[1])
    assert (d.base_imponible, d.iva, d.total) == (Decimal("120"), Decimal("15"), Decimal("135"))
    assert [(i.base_imponible, i.iva_porcentaje, i.iva_valor) for i in d.items] == [(100, 15, 15), (20, 0, 0)]
    assert d.registro_manual_en is not None and d.contraparte == CLIENTE[1]
    [alta] = bitacora(did)
    assert alta.accion == "registro.crear" and alta.usuario_id == usuario_de(c).id and "total 135.00" in alta.detalle
    assert CLIENTE[0] not in alta.detalle and CLIENTE[1] not in alta.detalle
    html = ver(c, f"/documentos/{did}")
    assert "origen Manual" in html and datos["numero"] in html


def test_consumidor_final_en_ventas():
    c, cid, _ = escenario()
    did = guardar(c, factura_form(cid, tipo_identificacion="consumidor_final", identificacion="", nombre=""))
    assert (doc(did).receptor_identificacion, doc(did).receptor_nombre) == ("9" * 13, "CONSUMIDOR FINAL")


def test_los_errores_se_muestran_y_no_se_guarda_nada():
    c, cid, _ = escenario()
    rechazado(c, factura_form(cid, identificacion="1790012345002"), "terminar en 001")
    rechazado(c, factura_form(cid, numero="1-1-1"), "000-000-000000000")
    rechazado(c, factura_form(cid, fecha="2090-01-01"), "no puede ser futura")
    rechazado(c, factura_form(cid, total="200"), "El total no cuadra")
    rechazado(c, factura_form(cid, clave_acceso="1" * 49), "dígito verificador")
    rechazado(c, factura_form(cid, tipo_identificacion="cedula", identificacion=CEDULA[:-1] + "9"), "dígito verificador")
    assert documentos(cid) == []


def test_clave_de_acceso_debe_describir_el_comprobante():
    c, cid, ruc = escenario()
    clave = ca.generar(date(2026, 11, 3), "factura", ruc, "001001", 4321)
    rechazado(c, factura_form(cid, numero="001-001-000004322", clave_acceso=clave), "no coincide")
    did = guardar(c, factura_form(cid, numero="001-001-000004321", clave_acceso=clave))
    assert doc(did).clave_acceso == clave


# ------------------------------------------------------------------ RN-01
def test_no_se_admiten_duplicados_con_ni_sin_clave():
    c, cid, ruc = escenario()
    datos = factura_form(cid)
    guardar(c, datos)
    rechazado(c, datos, "No se admiten duplicados")
    guardar(c, {**datos, "fecha": "2026-11-04"})             # otra fecha: no es el mismo comprobante
    guardar(c, retencion_form(cid, numero=datos["numero"]))  # otro tipo tampoco
    clave = ca.generar(date(2026, 11, 3), "factura", ruc, "001001", 777)
    con_clave = factura_form(cid, numero="001-001-000000777", clave_acceso=clave)
    guardar(c, con_clave)
    rechazado(c, con_clave, "No se admiten duplicados")
    assert len(documentos(cid)) == 4


def test_no_duplica_un_comprobante_del_sri():
    c, cid, ruc = escenario()
    did, numero = nueva_factura(c, cid, ruc, proveedor=("1790099999001", "Proveedor XML"))
    rechazado(c, factura_form(cid, operacion="compra", identificacion="1790099999001", numero=numero), "origen SRI")
    assert len(documentos(cid)) == 1


def test_un_registro_eliminado_se_puede_volver_a_ingresar():
    c, cid, ruc = escenario()
    clave = ca.generar(date(2026, 11, 3), "factura", ruc, "001001", 888)
    datos = factura_form(cid, numero="001-001-000000888", clave_acceso=clave)
    did = guardar(c, datos)
    post(c, f"/registro-manual/{did}/eliminar")
    assert guardar(c, datos) == did and doc(did).eliminado_en is None
    assert [a.accion for a in bitacora(did)] == ["registro.crear", "documento.eliminar", "registro.crear"]


# ------------------------------------------------------------------ RN-03
def test_nota_de_credito_ligada_sin_exceder_la_factura_y_total_neto():
    c, cid, _ = escenario()
    fid = guardar(c, factura_form(cid))                       # total 135
    rechazado(c, nota_form(cid, 0), "Elija una factura de venta")
    rechazado(c, nota_form(cid, fid, motivo=""), "obligatorio")
    rechazado(c, nota_form(cid, fid, fecha="2026-11-01"), "anterior a su factura")
    n1 = guardar(c, nota_form(cid, fid, "100.00"))            # 115
    rechazado(c, nota_form(cid, fid, "20.00"), "superarían el total")   # 23 > 20 disponibles
    n2 = guardar(c, nota_form(cid, fid, "10.00"))             # 11,50
    assert _neto(fid) == Decimal("8.50")
    d = doc(n1)
    f = doc(fid)
    assert (d.factura_relacionada_id, d.numero_modificado, d.cod_doc_modificado) == (fid, f.numero, "01")
    assert (d.operacion, d.receptor_nombre, d.motivo) == ("venta", CLIENTE[1], "Devolución parcial")
    html = ver(c, f"/documentos/{fid}")
    assert "Total neto" in html and "$ 8,50" in html

    post(c, f"/registro-manual/{n2}/anular", {"motivo": "Emitida por error"})
    assert _neto(fid) == Decimal("20.00")                     # la anulada ya no resta
    [ventas] = _resumen(c)[0]
    assert (ventas.facturado, ventas.notas_credito, ventas.neto) == (135, 115, 20)


def test_la_factura_con_notas_no_se_anula_ni_elimina_ni_se_vuelve_incoherente():
    c, cid, _ = escenario()
    datos = factura_form(cid)
    fid = guardar(c, datos)
    nid = guardar(c, nota_form(cid, fid, "100.00"))
    for ruta, extra in ((f"/registro-manual/{fid}/anular", {"motivo": "prueba"}),
                        (f"/registro-manual/{fid}/eliminar", {}), (f"/documentos/{fid}/eliminar", {})):
        post(c, ruta, extra)
        assert "notas de crédito vigentes" in ver(c, f"/documentos/{fid}")
    assert doc(fid).vigente
    rechazado(c, {**datos, "numero": "001-001-000099999"}, "no se puede cambiar su número",
              ruta=f"/registro-manual/{fid}/editar")
    menor = {**datos, "linea_base_imponible": ["50.00", "0"], "iva": "7.50", "total": "57.50"}
    rechazado(c, menor, "no puede ser menor", ruta=f"/registro-manual/{fid}/editar")
    post(c, f"/registro-manual/{nid}/eliminar")
    post(c, f"/registro-manual/{fid}/eliminar")
    assert doc(fid).eliminado_en is not None


def test_la_nota_no_puede_ligarse_a_facturas_ajenas_anuladas_o_de_compra():
    c, cid, _ = escenario()
    otro_cid = crear_contribuyente(c, identificacion=ruc_nuevo(), nombre="Otra empresa", tipo="juridica")
    ajena = guardar(c, factura_form(otro_cid))
    rechazado(c, nota_form(cid, ajena), "Elija una factura de venta")
    compra = guardar(c, factura_form(cid, operacion="compra"))
    rechazado(c, nota_form(cid, compra), "Elija una factura de venta")
    anulada = guardar(c, factura_form(cid))
    post(c, f"/registro-manual/{anulada}/anular", {"motivo": "No se concretó"})
    rechazado(c, nota_form(cid, anulada), "Elija una factura de venta")
    intruso, cid_intruso, _ = escenario()
    rechazado(intruso, nota_form(cid_intruso, ajena), "Elija una factura de venta")


# ------------------------------------------------------------------ RN-05
def test_la_retencion_va_al_periodo_fiscal_del_comprobante_no_a_la_fecha():
    c, cid, ruc = escenario()
    did = guardar(c, retencion_form(cid))                    # emitida en 11/2026, periodo 10/2026
    d = doc(did)
    assert (d.tipo, d.operacion, d.periodo_fiscal, d.total) == ("retencion", "compra", "2026-10", Decimal("6.25"))
    assert (d.emisor_ruc, d.contraparte, d.base_imponible, d.iva) == (ruc, "Proveedor Retenido S.A.", 0, 0)
    assert [(i.impuesto, i.codigo_retencion, i.porcentaje_retenido, i.valor_retenido) for i in d.items] == [
        ("renta", "312", Decimal("1.75"), Decimal("1.75")), ("iva", "725", 30, Decimal("4.50"))]
    [fila] = _resumen(c)[1]
    assert (fila.periodo, fila.origen, fila.renta, fila.iva, fila.total) == (
        "10/2026", "manual", Decimal("1.75"), Decimal("4.50"), Decimal("6.25"))
    html = ver(c, "/panel")
    assert "Retenciones de compra registradas" in html and "10/2026" in html


# ------------------------------------------------------------------ RN-07 / RF-REG-05
def test_editar_deja_valores_antes_y_despues_sin_datos_personales():
    c, cid, _ = escenario()
    datos = factura_form(cid)
    did = guardar(c, datos)
    assert "Asesoría" in ver(c, f"/registro-manual/{did}/editar")
    r = post(c, f"/registro-manual/{did}/editar", {**datos, "linea_base_imponible": ["200.00", "20.00"],
                                                   "iva": "30.00", "total": "250.00", "nombre": "Otro Cliente Privado"})
    assert r.status_code == 303
    d = doc(did)
    assert (d.total, d.iva, len(d.items), d.receptor_nombre) == (250, 30, 2, "Otro Cliente Privado")
    ultimo = bitacora(did)[-1]
    assert ultimo.accion == "registro.editar" and "total: 135.00 → 250.00" in ultimo.detalle
    assert "nombre modificado" in ultimo.detalle and "Privado" not in ultimo.detalle


def test_anular_y_eliminar_conservan_el_registro_y_no_cuentan():
    c, cid, _ = escenario()
    anulado = guardar(c, factura_form(cid))
    borrado = guardar(c, factura_form(cid))
    queda = guardar(c, factura_form(cid))
    post(c, f"/registro-manual/{anulado}/anular", {"motivo": ""})
    assert doc(anulado).anulado_en is None                    # el motivo es obligatorio
    post(c, f"/registro-manual/{anulado}/anular", {"motivo": "Venta no realizada"})
    post(c, f"/registro-manual/{borrado}/eliminar")
    assert len(documentos(cid)) == 3                          # siguen en la base (borrado lógico)
    a, b = doc(anulado), doc(borrado)
    assert a.anulado_por == usuario_de(c).id and a.anulacion_motivo == "Venta no realizada"
    assert b.eliminado_en is not None and c.get(f"/documentos/{borrado}").status_code == 404
    [ventas] = _resumen(c)[0]
    assert (ventas.facturas, ventas.neto) == (1, 135) and queda
    lista = ver(c, "/documentos")
    assert "Anulado" in lista and doc(borrado).numero not in lista
    assert [x.accion for x in bitacora(anulado)][-1] == "registro.anular"
    assert [x.accion for x in bitacora(borrado)][-1] == "documento.eliminar"
    # Un anulado ya no se edita
    assert c.get(f"/registro-manual/{anulado}/editar").status_code == 303
    r = post(c, f"/registro-manual/{anulado}/editar", factura_form(cid))
    assert r.status_code == 303 and doc(anulado).total == 135


def test_los_documentos_del_sri_no_se_editan_ni_anulan_ni_eliminan_desde_el_registro():
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    for ruta in (f"/registro-manual/{did}/anular", f"/registro-manual/{did}/eliminar",
                 f"/registro-manual/{did}/editar"):
        post(c, ruta, {**factura_form(cid), "motivo": "intento"})
        assert doc(did).vigente and doc(did).origen == "sri"
    assert "Solo se pueden modificar" in ver(c, f"/documentos/{did}") or doc(did).vigente
    assert c.get(f"/registro-manual/{did}/editar").status_code == 303
    assert f"/registro-manual/{did}/editar" not in ver(c, f"/documentos/{did}")


# ------------------------------------------------------------------ RF-REG-07
def test_el_origen_se_muestra_y_se_filtra_en_documentos_y_panel():
    c, cid, ruc = escenario()
    _, numero_sri = nueva_factura(c, cid, ruc)
    manual = factura_form(cid)
    guardar(c, manual)
    solo_manual = ver(c, "/documentos?origen=manual")
    assert manual["numero"] in solo_manual and numero_sri not in solo_manual and "<td>Manual</td>" in solo_manual
    solo_sri = ver(c, "/documentos?origen=sri")
    assert numero_sri in solo_sri and manual["numero"] not in solo_sri
    assert manual["numero"] in ver(c, "/documentos?origen=manual&tipo=factura&desde=2026-11-01&hasta=2026-11-30")
    assert _resumen(c, "sri")[0] == [] and len(_resumen(c, "manual")[0]) == 1
    assert _resumen(c, "manual")[2] == [] and len(_resumen(c, "sri")[2]) == 1
    panel = ver(c, "/panel?origen=manual")
    assert "Ventas registradas" in panel and "<td>Manual</td>" in panel


# ------------------------------------------------------------------ autorización, sesión y CSRF
def test_otro_usuario_no_registra_ve_ni_modifica_lo_ajeno():
    c, cid, _ = escenario()
    did = guardar(c, factura_form(cid))
    intruso, cid_intruso, _ = escenario()
    assert post(intruso, "/registro-manual", factura_form(cid)).status_code == 404
    assert intruso.get(f"/registro-manual?contribuyente={cid}").status_code == 404
    assert intruso.get(f"/registro-manual/{did}/editar").status_code == 404
    for ruta in ("editar", "anular", "eliminar", "adjunto"):
        assert post(intruso, f"/registro-manual/{did}/{ruta}", factura_form(cid_intruso)).status_code == 404, ruta
    assert intruso.get(f"/documentos/{did}").status_code == 404
    assert doc(did).vigente and CLIENTE[1] not in ver(intruso, "/documentos") and CLIENTE[1] not in ver(intruso, "/panel")
    assert len(documentos(cid)) == 1


def test_rol_contribuyente_solo_consulta():
    c = entrar("contador")
    correo = f"titular{ruc_nuevo()}@ejemplo.com"
    cid = crear_contribuyente(c, identificacion=ruc_nuevo(), nombre="Mi empresa", tipo="juridica",
                              correo_titular=correo)
    did = guardar(c, factura_form(cid))
    from tests.ayudas import crear_usuario
    with SessionLocal() as db:
        from sqlalchemy import select
        crear = crear_usuario("contribuyente")
        db.scalar(select(Usuario).where(Usuario.correo == crear)).correo = correo
        db.commit()
    solo = entrar("contribuyente", correo=correo)
    assert solo.get(f"/documentos/{did}").status_code == 200
    assert f"/registro-manual/{did}/editar" not in ver(solo, f"/documentos/{did}")
    assert solo.get("/registro-manual").status_code == 403
    assert solo.get("/registro-manual/plantilla/factura").status_code == 403
    assert post(solo, "/registro-manual", factura_form(cid)).status_code == 403
    assert post(solo, f"/registro-manual/{did}/eliminar").status_code == 403


def test_sesion_y_csrf_obligatorios():
    c, cid, _ = escenario()
    did = guardar(c, factura_form(cid))
    anonimo = nuevo_cliente()
    for ruta in ("/registro-manual", "/registro-manual/plantilla/factura", f"/registro-manual/{did}/editar",
                 f"/documentos/{did}/adjunto"):
        r = anonimo.get(ruta)
        assert r.status_code == 303 and r.headers["location"].startswith("/login"), ruta
    for ruta in ("/registro-manual", f"/registro-manual/{did}/editar", f"/registro-manual/{did}/anular",
                 f"/registro-manual/{did}/eliminar", f"/registro-manual/{did}/adjunto", "/registro-manual/importar",
                 "/registro-manual/importar/confirmar"):
        r = c.post(ruta, data={**factura_form(cid), "motivo": "x y z", "csrf": "malo"})
        assert r.status_code == 403, ruta
    assert doc(did).vigente and len(documentos(cid)) == 1


def test_el_contenido_se_escapa_en_pantalla():
    c, cid, _ = escenario()
    did = guardar(c, factura_form(cid, nombre="<script>alert(1)</script>"))
    for ruta in (f"/documentos/{did}", "/documentos", f"/registro-manual?contribuyente={cid}",
                 f"/registro-manual/{did}/editar"):
        assert "<script>alert(1)" not in ver(c, ruta), ruta


def test_eliminar_datos_del_titular_borra_respaldos_y_motivos():
    c, cid, _ = escenario()
    did = guardar(c, factura_form(cid), files={"adjunto": ("r.pdf", b"%PDF-1.4 datos")})
    archivo = settings.FILES_DIR / doc(did).adjunto_archivo
    post(c, f"/registro-manual/{did}/anular", {"motivo": "Pedido de Juan"})
    assert archivo.exists()
    enviar(c, f"/contribuyentes/{cid}/eliminar-datos", confirmar="ELIMINAR")
    d = doc(did)
    assert not archivo.exists() and d.adjunto_archivo is None and d.anulacion_motivo is None
