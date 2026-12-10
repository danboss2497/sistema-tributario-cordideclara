"""Reportes (RF-REP-01..07) y RF-DOC-05: cifras, filtros, exportaciones, panel y permisos. Sin IA ni red."""
import csv
import io
from datetime import date
from decimal import Decimal

import pypdfium2
from openpyxl import load_workbook
from sqlalchemy import select

from app.database import SessionLocal
from app.models.auditoria import Auditoria
from app.models.documento import Documento
from app.models.escaneo import Escaneo
from app.models.parametros import ValorReferencia
from app.modules.documentos import totales
from app.modules.reportes import consultas, exportar
from app.modules.reportes.modelo import Filtros, Reporte, Seccion
from tests.ayudas import crear_contribuyente, entrar, enviar, nuevo_cliente, ruc_nuevo, ver
from tests.ayudas_ia import categorias, escenario, importar, nueva_factura, nueva_nota, proveedor_nuevo, usuario_de
from tests.ayudas_registro import factura_form, guardar, nota_form, post, retencion_form
from tests.ayudas_sri import factura, retencion

D = Decimal
# 100 al 0 % y 50 al 15 % → base 150, IVA 7,50, total 157,50
LINEAS = [("Arroz", 1, "100.00", 0), ("Cuaderno", 1, "50.00", 15)]


def _categoria(nombre: str) -> int:
    return next(i for i, n in categorias() if n == nombre)


def _asignar(c, doc_id: int, categoria: str) -> None:
    assert enviar(c, f"/documentos/{doc_id}/categoria", categoria_id=_categoria(categoria)).status_code == 303


def _reporte(c, tipo: str, **filtros) -> Reporte:
    with SessionLocal() as db:
        return consultas.generar(db, usuario_de(c), tipo, Filtros(**filtros))


def _seccion(r: Reporte, empieza: str) -> Seccion:
    return next(s for s in r.secciones if s.titulo.startswith(empieza))


def _filas(r: Reporte, empieza: str) -> list[dict]:
    s = _seccion(r, empieza)
    return [dict(zip((n for n, _ in s.columnas), fila)) for fila in s.filas]


def _total(r: Reporte, empieza: str) -> dict:
    s = _seccion(r, empieza)
    return dict(zip((n for n, _ in s.columnas), s.total))


def _cambiar(doc_id: int, **campos) -> None:
    """Cambia la base directamente: sirve para fabricar datos que la aplicación no dejaría ingresar."""
    with SessionLocal() as db:
        d = db.get(Documento, doc_id)
        for k, v in campos.items():
            setattr(d, k, v)
        db.commit()


def _compras():
    """Factura de octubre (Alimentación) y de noviembre (Educación) con una nota de crédito de 3,50 + 0,53."""
    c, cid, ruc = escenario()
    proveedor = proveedor_nuevo()
    oct_id, _ = nueva_factura(c, cid, ruc, lineas=LINEAS, fecha=date(2026, 10, 5))
    nov_id, numero = nueva_factura(c, cid, ruc, lineas=LINEAS, proveedor=proveedor)
    nota_id = nueva_nota(c, cid, ruc, numero, proveedor)
    _asignar(c, oct_id, "Alimentación")
    _asignar(c, nov_id, "Educación")
    return c, cid, ruc, (oct_id, nov_id, nota_id)


# ------------------------------------------------------------------ RF-REP-01 y RF-DOC-05
def test_gastos_por_categoria_mes_y_anio_restando_la_nota_de_credito():
    c, cid, ruc, (_, nov_id, nota_id) = _compras()
    r = _reporte(c, "gastos", anio=2026)
    por_categoria = {f["Categoría"]: (f["Base imponible"], f["IVA"], f["Total"]) for f in _filas(r, "Por categoría")}
    assert por_categoria["Alimentación"] == (D("150.00"), D("7.50"), D("157.50"))
    assert por_categoria["Educación"] == (D("146.50"), D("6.97"), D("153.47"))
    for vacia in ("Vivienda", "Salud (medicina)", "Vestimenta", "Turismo"):      # las seis salen siempre
        assert por_categoria[vacia] == (0, 0, 0), vacia
    assert _total(r, "Por categoría")["Total"] == D("310.97")
    meses = {(f["Mes"], f["Categoría"]): f["Total"] for f in _filas(r, "Por mes")}
    assert meses == {("Octubre", "Alimentación"): D("157.50"), ("Noviembre", "Educación"): D("153.47")}
    detalle = _filas(r, "Documentos incluidos")
    assert [f["Total"] for f in detalle] == [D("157.50"), D("157.50"), D("-4.03")]
    assert {f["Origen"] for f in detalle} == {"SRI"}                                  # RF-REG-07

    # Las cifras son las mismas que las del Panel (una sola regla)
    with SessionLocal() as db:
        grupos, _ = totales.gasto_por_categoria(db, usuario_de(c))
    assert grupos[0].base + grupos[0].iva == D("310.97")

    noviembre = _reporte(c, "gastos", anio=2026, mes=11)
    assert _total(noviembre, "Por categoría")["Total"] == D("153.47")
    assert _reporte(c, "gastos", anio=2026, origen="manual").secciones[-1].filas == []
    assert _reporte(c, "gastos", anio=2025).secciones[-1].filas == []


def test_lo_eliminado_no_suma_y_una_nota_sin_factura_se_avisa():
    c, cid, ruc, (oct_id, _, _) = _compras()
    nueva_nota(c, cid, ruc, "001-001-000009999", proveedor_nuevo())
    with SessionLocal() as db:
        d = db.get(Documento, oct_id)
        d.eliminado_en, d.eliminado_por = d.creado_en, 1
        db.commit()
    r = _reporte(c, "gastos", anio=2026)
    assert _total(r, "Por categoría")["Total"] == D("153.47")
    assert "no restadas): 1." in " ".join(r.notas)


def test_la_pantalla_muestra_el_reporte_y_los_filtros():
    c, cid, _, _ = _compras()
    html = ver(c, "/reportes")
    assert "Gastos por categoría" in html and "$ 310,97" in html and "Maqueta" not in html
    assert f"/reportes/exportar/pdf?tipo=gastos&amp;contribuyente=&amp;anio=2026" in html
    html = ver(c, f"/reportes?tipo=gastos&contribuyente={cid}&anio=2026&mes=10")
    assert "Octubre 2026" in html and "$ 157,50" in html and "$ 153,47" not in html


# ------------------------------------------------------------------ RF-REP-02
def test_comparacion_con_los_valores_de_referencia():
    c, cid, ruc = escenario()
    for fecha, categoria in ((date(2019, 3, 5), "Alimentación"), (date(2019, 8, 5), "Alimentación"),
                             (date(2019, 8, 6), "Salud (medicina)"), (date(2019, 8, 7), "Vivienda")):
        did, _ = nueva_factura(c, cid, ruc, lineas=LINEAS, fecha=fecha)
        _asignar(c, did, categoria)
    with SessionLocal() as db:
        db.add_all([ValorReferencia(anio=2019, categoria_id=_categoria("Alimentación"), monto=D("630.00")),
                    ValorReferencia(anio=2019, categoria_id=_categoria("Salud (medicina)"), monto=D("100.00"))])
        db.commit()

    def filas(**filtros):
        return {f["Categoría"]: f for f in _filas(_reporte(c, "referencia", **filtros), "Comercial")}

    anual = filas(anio=2019)
    assert (anual["Alimentación"]["Gasto acumulado"], anual["Alimentación"]["% utilizado"],
            anual["Alimentación"]["Disponible"]) == (D("315.00"), D("50.00"), D("315.00"))
    assert (anual["Salud (medicina)"]["% utilizado"], anual["Salud (medicina)"]["Situación"],
            anual["Salud (medicina)"]["Disponible"]) == (D("157.50"), "Excedido", D("-57.50"))
    assert anual["Vivienda"]["% utilizado"] is None and anual["Vivienda"]["Situación"] == "Sin valor configurado"
    assert filas(anio=2019, mes=3)["Alimentación"]["Gasto acumulado"] == D("157.50")   # acumulado enero-marzo
    assert "Excedido" in ver(c, "/reportes?tipo=referencia&anio=2019")
    panel = ver(c, "/panel?anio=2019")
    assert "157,50 %" in panel and "Excedido" in panel


# ------------------------------------------------------------------ RF-REP-03
def test_retenciones_recibidas_por_periodo_y_agente():
    c, cid, ruc = escenario()
    agente = proveedor_nuevo("Agente Uno S.A.")
    otro = proveedor_nuevo("Agente Dos S.A.")
    for fecha, quien in ((date(2026, 10, 12), agente), (date(2026, 11, 12), agente), (date(2026, 11, 13), otro)):
        importar(c, cid, retencion(ruc, "001-002-000000123", fecha=fecha, proveedor=quien)[1])
    r = _reporte(c, "retenciones_recibidas", anio=2026)
    por_periodo = [(f["Periodo fiscal"], f["Agente de retención"], f["Renta"], f["IVA"], f["Total retenido"])
                   for f in _filas(r, "Por periodo")]
    assert sorted(por_periodo) == [("10/2026", "Agente Uno S.A.", D("1.75"), D("4.50"), D("6.25")),
                                   ("11/2026", "Agente Dos S.A.", D("1.75"), D("4.50"), D("6.25")),
                                   ("11/2026", "Agente Uno S.A.", D("1.75"), D("4.50"), D("6.25"))]
    agentes = {f["Agente de retención"]: (f["Comprobantes"], f["Total retenido"])
               for f in _filas(r, "Total por agente")}
    assert agentes == {"Agente Uno S.A.": (2, D("12.50")), "Agente Dos S.A.": (1, D("6.25"))}
    assert _total(r, "Detalle")["Valor retenido"] == D("18.75") and _total(r, "Detalle")["Base"] is None
    octubre = _reporte(c, "retenciones_recibidas", anio=2026, mes=10)
    assert _total(octubre, "Por periodo")["Total retenido"] == D("6.25")


# ------------------------------------------------------------------ RF-REP-04
def test_ventas_netas_y_retenciones_de_compra():
    c = entrar("contador")
    cid = crear_contribuyente(c, identificacion=ruc_nuevo(), nombre="Vendedora S.A.")
    venta = guardar(c, factura_form(cid))                       # 120 + 15 = 135
    guardar(c, nota_form(cid, venta))                           # 10 + 1,50 = 11,50
    anulada = guardar(c, factura_form(cid))
    assert post(c, f"/registro-manual/{anulada}/anular", {"motivo": "Error de digitación"}).status_code == 303
    guardar(c, retencion_form(cid))                             # periodo 10/2026: 1,75 + 4,50

    r = _reporte(c, "ventas", anio=2026)
    mes = _filas(r, "Ventas por mes")
    assert [(f["Mes"], f["Facturas"], f["Base neta"], f["IVA neto"], f["Facturado"], f["Notas de crédito"],
             f["Venta neta"]) for f in mes] == [
        ("Noviembre 2026", 1, D("110.00"), D("13.50"), D("135.00"), D("11.50"), D("123.50"))]
    assert _total(r, "Detalle de ventas")["Neto"] == D("123.50")
    assert _filas(r, "Detalle de ventas")[0]["Origen"] == "Manual"
    assert [(f["Periodo fiscal"], f["Renta"], f["IVA"], f["Total retenido"])
            for f in _filas(r, "Por periodo y proveedor")] == [("10/2026", D("1.75"), D("4.50"), D("6.25"))]

    noviembre = _reporte(c, "ventas", anio=2026, mes=11)        # la retención es del periodo de octubre
    assert _seccion(noviembre, "Por periodo y proveedor").filas == []
    assert _reporte(c, "gastos", anio=2026).secciones[-1].filas == []                  # las ventas no son gasto


# ------------------------------------------------------------------ RF-REP-07
def test_inconsistencias_pendientes_duplicados_y_totales():
    c, cid, ruc = escenario()
    proveedor = proveedor_nuevo()
    a, numero = nueva_factura(c, cid, ruc, lineas=LINEAS, proveedor=proveedor)
    b, _ = nueva_factura(c, cid, ruc, lineas=LINEAS, proveedor=proveedor)
    suelta = nueva_nota(c, cid, ruc, "001-001-000009999", proveedor_nuevo())
    _asignar(c, a, "Alimentación")
    r = _reporte(c, "inconsistencias", anio=2026)
    assert {f["Número"] for f in _filas(r, "Documentos pendientes")} >= {_numero(b)}
    assert numero not in {f["Número"] for f in _filas(r, "Documentos pendientes")}
    assert _seccion(r, "Posibles duplicados").filas == []
    assert [f["Número"] for f in _filas(r, "Totales que no cuadran")] == [_numero(suelta)]

    _cambiar(b, numero=numero, fecha_emision=date(2026, 11, 20), total=D("170.00"))
    with SessionLocal() as db:
        db.add(Escaneo(contribuyente_id=cid, usuario_id=usuario_de(c).id, lote="x", nombre_original="foto.jpg",
                       estado="por_revisar"))
        db.commit()
    r = _reporte(c, "inconsistencias", anio=2026)
    assert [f["Número"] for f in _filas(r, "Posibles duplicados")] == [numero, numero]
    descuadre = next(f for f in _filas(r, "Totales que no cuadran") if f["Número"] == numero)
    assert descuadre["Diferencia"] == D("12.50") and "Base + IVA" in descuadre["Problema"]
    assert [f["Archivo"] for f in _filas(r, "Facturas escaneadas")] == ["foto.jpg"]
    html = ver(c, "/reportes?tipo=inconsistencias")
    assert f'href="/documentos/{b}"' in html and "foto.jpg" in html


def _numero(doc_id: int) -> str:
    with SessionLocal() as db:
        return db.get(Documento, doc_id).numero


def test_lineas_que_no_suman_y_notas_que_superan_la_factura():
    c, cid, ruc = escenario()
    proveedor = proveedor_nuevo()
    fid, numero = nueva_factura(c, cid, ruc, lineas=[("Tornillo", 1, "1.00", 0)], proveedor=proveedor)
    nueva_nota(c, cid, ruc, numero, proveedor)                    # la nota (4,03) supera la factura (1,00)
    _cambiar(fid, base_imponible=D("2.00"), total=D("2.00"))      # las líneas suman 1,00
    problemas = [f["Problema"] for f in _filas(_reporte(c, "inconsistencias", anio=2026), "Totales que no cuadran")]
    assert any("líneas no suman la base" in p for p in problemas)
    assert any("superan el total" in p for p in problemas)


# ------------------------------------------------------------------ RF-REP-05: exportaciones
def _csv(contenido: bytes) -> list[list[str]]:
    assert contenido.startswith(b"\xef\xbb\xbf")
    return list(csv.reader(io.StringIO(contenido.decode("utf-8-sig")), delimiter=";"))


def _texto_pdf(contenido: bytes) -> tuple[str, int]:
    documento = pypdfium2.PdfDocument(contenido)
    texto = "\n".join(documento[i].get_textpage().get_text_range() for i in range(len(documento)))
    paginas = len(documento)
    documento.close()
    return texto, paginas


def test_los_cinco_reportes_se_exportan_en_los_tres_formatos():
    c, cid, ruc, _ = _compras()
    guardar(c, factura_form(cid))
    importar(c, cid, retencion(ruc, "001-002-000000123")[1])
    for tipo, titulo in consultas.TIPOS_REPORTE.items():
        for formato, mime in exportar.FORMATOS.items():
            r = c.get(f"/reportes/exportar/{formato}?tipo={tipo}&anio=2026")
            assert r.status_code == 200, (tipo, formato)
            assert r.headers["content-type"].startswith(mime.split(";")[0])
            assert r.headers["content-disposition"] == f'attachment; filename="reporte_{tipo}_2026.{formato}"'
            if formato == "xlsx":
                assert load_workbook(io.BytesIO(r.content)).worksheets[0]["A1"].value == titulo
            elif formato == "csv":
                assert _csv(r.content)[0] == [titulo]
            else:
                assert r.content.startswith(b"%PDF-") and titulo in _texto_pdf(r.content)[0]


def test_las_cifras_exportadas_son_las_del_reporte():
    c, cid, _, _ = _compras()
    base = f"?tipo=gastos&contribuyente={cid}&anio=2026&mes=11"
    libro = load_workbook(io.BytesIO(c.get("/reportes/exportar/xlsx" + base).content))
    hoja = libro.worksheets[0]
    filas = {f[0]: f[1:] for f in hoja.iter_rows(min_row=6, values_only=True) if f[0]}
    assert [float(v) for v in filas["Educación"]] == [146.5, 6.97, 153.47]           # números, no texto
    assert hoja.max_column == 4 and hoja["B6"].number_format == "#,##0.00"

    tabla = _csv(c.get("/reportes/exportar/csv" + base).content)
    assert ["Educación", "146,50", "6,97", "153,47"] in tabla and ["Total", "146,50", "6,97", "153,47"] in tabla

    texto, _ = _texto_pdf(c.get("/reportes/exportar/pdf" + base).content)
    assert "Educación" in texto and "$ 153,47" in texto and "Noviembre 2026" in texto


def test_un_texto_de_un_comprobante_nunca_es_una_formula():
    c, cid, ruc = escenario()
    fid, _ = nueva_factura(c, cid, ruc, lineas=LINEAS)
    malo = '=HYPERLINK("http://ejemplo.com";"clic")'
    _cambiar(fid, emisor_razon_social=malo)
    libro = load_workbook(io.BytesIO(c.get("/reportes/exportar/xlsx?anio=2026").content))
    celdas = [x for h in libro.worksheets for fila in h.iter_rows() for x in fila if x.value == malo]
    assert celdas and all(x.data_type == "s" for x in celdas)
    tabla = _csv(c.get("/reportes/exportar/csv?anio=2026").content)
    celdas = [x for fila in tabla for x in fila if "HYPERLINK" in x]
    assert celdas == ["'" + malo]
    _cambiar(fid, emisor_razon_social="<script>alert(1)</script> (\\) Ñandú")
    assert "<script>alert" not in ver(c, "/reportes?anio=2026")
    assert "Ñandú" in _texto_pdf(c.get("/reportes/exportar/pdf?anio=2026").content)[0]


def test_el_pdf_pagina_las_tablas_largas_sin_recortar_texto():
    largo = "Distribuidora de nombre extraordinariamente largo para probar el salto de línea CIERRE"
    columnas = [("Número", "texto"), ("Proveedor", "texto"), ("Total", "dinero")]
    r = Reporte("gastos", "Prueba", "sub", [Seccion("Larga", columnas, [[f"N{i:04d}", largo, D(i)] for i in range(200)])])
    texto, paginas = _texto_pdf(exportar.a_pdf(r))
    assert paginas > 3 and "N0000" in texto and "N0199" in texto and texto.count("CIERRE") == 200
    assert f"Página {paginas} de {paginas}" in texto and texto.count("Proveedor") == paginas


def test_formato_o_filtros_raros():
    c, cid, _, _ = _compras()
    assert c.get("/reportes/exportar/exe?tipo=gastos").status_code == 404
    r = c.get("/reportes?tipo=nada&anio=abc&mes=99&origen=zzz&contribuyente=abc")
    assert r.status_code == 200 and "$ 310,97" in r.text
    assert c.get("/reportes?tipo=referencia&anio=todos").status_code == 200
    assert c.get("/reportes?tipo=gastos&anio=todos").status_code == 200
    r = c.get('/reportes/exportar/csv?anio=2026&origen=%22%0d%0aX')
    assert r.headers["content-disposition"] == 'attachment; filename="reporte_gastos_2026.csv"'


# ------------------------------------------------------------------ permisos
def test_nadie_ve_ni_exporta_los_reportes_de_otro():
    c, cid, ruc, _ = _compras()
    importar(c, cid, retencion(ruc, "001-002-000000123")[1])
    intruso = entrar("contador")
    for tipo in consultas.TIPOS_REPORTE:
        assert intruso.get(f"/reportes?tipo={tipo}&contribuyente={cid}").status_code == 404
        for formato in exportar.FORMATOS:
            assert intruso.get(f"/reportes/exportar/{formato}?tipo={tipo}&contribuyente={cid}").status_code == 404
        html = ver(intruso, f"/reportes?tipo={tipo}&anio=2026")
        assert ruc not in html and "Supermercados" not in html and "$ 310,97" not in html
        assert "Supermercados" not in intruso.get(f"/reportes/exportar/csv?tipo={tipo}&anio=2026").text
    assert "$ 310,97" not in ver(intruso, f"/panel?contribuyente={cid}&anio=2026")


def test_el_titular_consulta_y_exporta_solo_lo_suyo_y_sin_escaneos():
    contador = entrar("contador")
    titular = entrar("contribuyente")
    ruc = ruc_nuevo()
    cid = crear_contribuyente(contador, identificacion=ruc, nombre="Del Titular SA", correo_titular=titular.correo)
    importar(contador, cid, factura(ruc, lineas=LINEAS, proveedor=proveedor_nuevo(), secuencial=777001)[1])
    assert "$ 157,50" in ver(titular, "/reportes")
    assert titular.get("/reportes/exportar/xlsx?tipo=gastos").status_code == 200
    html = ver(titular, "/reportes?tipo=inconsistencias")
    assert "Pendiente de clasificación" in html and "Facturas escaneadas sin registrar" not in html


def test_sin_sesion_no_hay_reportes_y_la_exportacion_queda_en_la_bitacora():
    anonimo = nuevo_cliente()
    for ruta in ("/reportes", "/reportes/exportar/pdf?tipo=gastos"):
        r = anonimo.get(ruta)
        assert r.status_code == 303 and r.headers["location"].startswith("/login")
    c, cid, _, _ = _compras()
    c.get(f"/reportes/exportar/pdf?tipo=gastos&contribuyente={cid}&anio=2026")
    with SessionLocal() as db:
        a = db.scalar(select(Auditoria).where(Auditoria.usuario_id == usuario_de(c).id,
                                              Auditoria.accion == "reporte.exportar"))
    assert a.entidad_id == str(cid) and a.detalle == "Gastos por categoría · 2026 · pdf"


# ------------------------------------------------------------------ RF-REP-06: panel
def test_el_panel_grafica_datos_reales():
    vacio = entrar("contador")
    html = ver(vacio, "/panel")
    assert "7.420,50" not in html and "Maqueta" not in html and "No hay gasto en" in html

    c, cid, _, _ = _compras()
    html = ver(c, "/panel")
    assert "Gráfico de gasto por categoría" in html and "Evolución mensual del gasto" in html
    assert 'id="kpi-gasto">$ 310,97<' in html and 'id="kpi-documentos">3<' in html
    assert 'title="Octubre: $ 157,50"' in html and 'title="Noviembre: $ 153,47"' in html
    assert 'id="kpi-gasto">$ 0,00<' in ver(c, "/panel?anio=2025")
    assert 'id="kpi-gasto">$ 0,00<' in ver(c, "/panel?origen=manual")
