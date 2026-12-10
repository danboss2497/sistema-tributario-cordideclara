"""RF-REG-01/02/03 con Excel: plantillas, vista previa, confirmación, errores por fila y columna y seguridad."""
import io
import zipfile
from datetime import datetime
from decimal import Decimal

from openpyxl import load_workbook
from sqlalchemy import func, select

from app.config import settings
from app.database import SessionLocal
from app.models.auditoria import Auditoria
from app.models.documento import ImportacionExcel
from app.modules.registro import excel
from tests.ayudas import ver
from tests.ayudas_ia import doc, escenario, ia, usuario_de  # noqa: F401
from tests.ayudas_registro import (CLIENTE, bitacora, documentos, factura_form, fila_factura, guardar, libro, numero, post,
                                   subir, token_de_importacion)


def _confirmar(c, html):
    return post(c, "/registro-manual/importar/confirmar", {"token": token_de_importacion(html)})


def _aviso(c, respuesta) -> str:
    assert respuesta.status_code == 303, respuesta.text[:500]
    return ver(c, respuesta.headers["location"])


def _pendientes(cid) -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(ImportacionExcel)
                         .where(ImportacionExcel.contribuyente_id == cid))


# ------------------------------------------------------------------ plantillas
def test_las_plantillas_tienen_encabezados_exactos_y_el_ejemplo_se_ignora():
    c, cid, _ = escenario()
    for tipo, plantilla in excel.PLANTILLAS.items():
        r = c.get(f"/registro-manual/plantilla/{tipo}")
        assert r.status_code == 200 and f'filename="plantilla_{tipo}.xlsx"' in r.headers["content-disposition"]
        hoja = load_workbook(io.BytesIO(r.content))["Datos"]
        assert tuple(x.value for x in hoja[1]) == plantilla.columnas
        assert any(str(x.value).startswith("EJEMPLO") for x in hoja[2])
        assert "no tiene filas con datos" in _aviso(c, subir(c, cid, tipo, r.content))
    assert c.get("/registro-manual/plantilla/otra").status_code == 404
    assert documentos(cid) == []


# ------------------------------------------------------------------ dos pasos
def test_vista_previa_no_guarda_y_confirmar_importa_solo_lo_valido():
    c, cid, _ = escenario()
    mixta, mala = numero(), numero()
    archivo = libro(
        "factura",
        fila_factura(numero=mixta, iva=15, total=135),
        fila_factura(numero=mixta, descripcion="Libro", cantidad=2, base_imponible=20, tarifa_iva=0, iva=None,
                     total=None, fecha=None, nombre=None, identificacion=None),
        fila_factura(numero=mala, identificacion="123", total=999),
        fila_factura(fecha=datetime(2026, 11, 5), tipo_identificacion="consumidor_final", identificacion=None,
                     nombre=None))
    r = subir(c, cid, "factura", archivo)
    assert r.status_code == 200 and documentos(cid) == [] and _pendientes(cid) == 1
    assert "todavía no se guardó nada" in r.text and "Importar solo los 2 válido(s)" in r.text
    for texto in ("<td>identificacion</td>", "<td>total</td>", mala, "<td>4</td>"):
        assert texto in r.text, texto

    fin = _confirmar(c, r.text)
    assert fin.status_code == 200 and "<strong>2</strong> comprobante(s) creado(s)" in fin.text
    assert "<strong>1</strong> rechazado(s)" in fin.text
    primera, segunda = documentos(cid)
    assert (primera.numero, primera.total, primera.via, primera.origen) == (mixta, 135, "excel", "manual")
    assert [(i.descripcion, i.iva_porcentaje) for i in primera.items] == [("Servicio", 15), ("Libro", 0)]
    assert segunda.receptor_nombre == "CONSUMIDOR FINAL" and _pendientes(cid) == 0
    with SessionLocal() as db:
        [lote] = db.scalars(select(Auditoria).where(Auditoria.accion == "registro.importar_excel",
                                                    Auditoria.entidad_id == str(cid)))
        assert "2 creado(s), 1 rechazado(s)" in lote.detalle
    otra_vez = _aviso(c, _confirmar(c, r.text))
    assert "ya se confirmó o caducó" in otra_vez and len(documentos(cid)) == 2


def test_duplicados_en_excel_se_rechazan_y_se_informan():
    c, cid, _ = escenario()
    existente = factura_form(cid)
    guardar(c, existente)
    nuevo = numero()
    r = subir(c, cid, "factura", libro(
        "factura", fila_factura(numero=existente["numero"]), fila_factura(numero=nuevo),
        fila_factura(numero=nuevo)))                          # fila repetida: los totales dejan de cuadrar
    assert "No se admiten duplicados" in r.text and "El total no cuadra" in r.text
    assert "No hay nada que importar" in r.text and _pendientes(cid) == 0 and len(documentos(cid)) == 1


def test_lo_que_deja_de_ser_valido_entre_los_dos_pasos_no_se_importa():
    c, cid, _ = escenario()
    n = numero()
    r = subir(c, cid, "factura", libro("factura", fila_factura(numero=n), fila_factura()))
    guardar(c, factura_form(cid, numero=n))                   # alguien la registra antes de confirmar
    fin = _confirmar(c, r.text)
    assert "<strong>1</strong> comprobante(s) creado(s)" in fin.text and "No se admiten duplicados" in fin.text
    assert len(documentos(cid)) == 2


def test_filas_que_se_contradicen_dentro_del_mismo_comprobante():
    c, cid, _ = escenario()
    n = numero()
    r = subir(c, cid, "factura", libro("factura", fila_factura(numero=n),
                                       fila_factura(numero=n, nombre="Otro cliente")))
    assert "No coincide con la primera fila" in r.text and "<td>nombre</td>" in r.text


def test_notas_de_credito_y_retenciones_desde_excel():
    c, cid, _ = escenario()
    datos = factura_form(cid)                                 # total 135
    fid = guardar(c, datos)

    def nota(base, **cambios):
        iva = float((Decimal(str(base)) * 15 / 100).quantize(Decimal("0.01")))
        return {"numero": numero(), "fecha": "10/11/2026", "numero_factura_modificada": datos["numero"],
                "motivo": "Devolución", "descripcion": "Ítem", "base_imponible": base, "tarifa_iva": 15, "iva": iva,
                "total": base + iva, **cambios}

    r = subir(c, cid, "nota_credito", libro(
        "nota_credito", nota(80), nota(80), nota(5, numero_factura_modificada="001-001-000999999"),
        nota(5, numero_factura_modificada=None)))
    assert "superarían el total" in r.text and "No hay una factura de venta vigente" in r.text
    assert "Indique la factura" in r.text and "<td>numero_factura_modificada</td>" in r.text
    _confirmar(c, r.text)
    notas = [d for d in documentos(cid) if d.tipo == "nota_credito"]
    assert [(n.factura_relacionada_id, n.total) for n in notas] == [(fid, 92)]      # la 2.ª excedía

    ret = {"numero": numero(), "fecha": "12/11/2026", "periodo_fiscal": "10/2026", "tipo_identificacion": "ruc",
           "identificacion": CLIENTE[0], "proveedor": "Proveedor", "sustento_numero": "001-002-000000123",
           "impuesto": "renta", "codigo": 312, "porcentaje": 1.75, "base_imponible": 100, "valor_retenido": 1.75}
    iva = {**ret, "impuesto": "iva", "codigo": 725, "porcentaje": 30, "base_imponible": 15, "valor_retenido": 4.5}
    mala = {**ret, "numero": numero(), "valor_retenido": 9}
    r = subir(c, cid, "retencion", libro("retencion", ret, iva, mala))
    assert "<td>valor_retenido</td>" in r.text
    _confirmar(c, r.text)
    [retencion] = [d for d in documentos(cid) if d.tipo == "retencion"]
    assert (retencion.periodo_fiscal, retencion.total, len(retencion.items)) == ("2026-10", Decimal("6.25"), 2)


def test_compra_desde_excel_queda_pendiente_sin_llamar_a_la_ia(ia):
    c, cid, _ = escenario()
    n = numero()
    r = subir(c, cid, "factura", libro(
        "factura", fila_factura(numero=n, tipo_operacion="compra", identificacion="1790012345001", nombre="Prov A"),
        fila_factura(numero=n, tipo_operacion="compra", identificacion="1790099999001", nombre="Prov B")))
    _confirmar(c, r.text)
    docs = documentos(cid)                                    # mismo número, distinto proveedor: dos facturas
    assert [(d.operacion, d.estado) for d in docs] == [("compra", "pendiente_clasificacion")] * 2
    assert ia.llamadas == 0


# ------------------------------------------------------------------ seguridad
def test_solo_xlsx_validos_y_de_tamano_acotado(monkeypatch):
    c, cid, _ = escenario()
    bueno = libro("factura", fila_factura())
    zip_cualquiera = io.BytesIO()
    with zipfile.ZipFile(zip_cualquiera, "w") as z:
        z.writestr("hola.txt", "no soy excel")
    for nombre, contenido, mensaje in (
            ("datos.csv", b"a,b", "Solo se admiten archivos .xlsx"), ("datos.xls", bueno, "Solo se admiten"),
            ("datos.xlsx", b"esto no es excel", "no es un Excel"),
            ("datos.xlsx", zip_cualquiera.getvalue(), "no es un Excel"),
            ("datos.xlsx", libro("factura", fila_factura(), encabezado=["numero", "otra"]), "encabezados")):
        assert mensaje in _aviso(c, subir(c, cid, "factura", contenido, nombre)), (nombre, mensaje)
    monkeypatch.setattr(settings, "REG_EXCEL_MAX_FILAS", 2)
    muchas = libro("factura", *[fila_factura() for _ in range(3)])
    assert "demasiadas filas" in _aviso(c, subir(c, cid, "factura", muchas))
    monkeypatch.setattr(settings, "REG_EXCEL_MAX_MB", 0.001)
    assert "tamaño máximo" in _aviso(c, subir(c, cid, "factura", bueno))
    assert documentos(cid) == [] and _pendientes(cid) == 0


def test_un_archivo_que_se_infla_al_descomprimir_se_rechaza():
    c, cid, _ = escenario()
    bomba = io.BytesIO()
    with zipfile.ZipFile(bomba, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/worksheets/sheet1.xml", b"0" * (excel.MAX_DESCOMPRIMIDO + 1))
    assert "descomprimirlo" in _aviso(c, subir(c, cid, "factura", bomba.getvalue()))


def test_las_formulas_no_se_evaluan_ni_se_guardan_como_tales():
    c, cid, _ = escenario()
    con_formula = libro("factura", fila_factura(total="=100+15"))      # sin valor guardado: no se calcula
    assert "obligatorio" in subir(c, cid, "factura", con_formula).text
    archivo = libro("factura", fila_factura(nombre="+cmd|' /C calc'!A0", descripcion="@SUM(1+1)"),
                    fila_factura(nombre="-2+3+cmd", descripcion="  =1+1"))
    wb = load_workbook(io.BytesIO(archivo))          # además, textos que empiezan con «=» guardados como TEXTO
    wb["Datos"]["F2"].value, wb["Datos"]["F2"].data_type = '=HYPERLINK("http://malo","x")', "s"
    salida = io.BytesIO()
    wb.save(salida)
    _confirmar(c, subir(c, cid, "factura", salida.getvalue()).text)
    guardados = documentos(cid)
    textos = [d.receptor_nombre for d in guardados] + [i.descripcion for d in guardados for i in d.items]
    assert len(guardados) == 2 and not any(t[0] in "=+-@" for t in textos), textos


def test_la_importacion_es_solo_del_usuario_y_su_contribuyente():
    c, cid, _ = escenario()
    intruso, cid_intruso, _ = escenario()
    archivo = libro("factura", fila_factura())
    assert subir(intruso, cid, "factura", archivo).status_code == 404
    r = subir(c, cid, "factura", archivo)
    assert "ya se confirmó o caducó" in _aviso(intruso, _confirmar(intruso, r.text))
    assert documentos(cid) == [] and documentos(cid_intruso) == []
    _confirmar(c, r.text)
    assert len(documentos(cid)) == 1 and documentos(cid)[0].creado_por == usuario_de(c).id


def test_el_archivo_en_espera_va_cifrado_y_caduca():
    from datetime import timedelta
    from app.models.usuario import ahora
    c, cid, _ = escenario()
    r = subir(c, cid, "factura", libro("factura", fila_factura()))
    with SessionLocal() as db:
        p = db.scalar(select(ImportacionExcel).where(ImportacionExcel.contribuyente_id == cid))
        assert not p.contenido_cifrado.startswith(b"PK")
        p.creado_en = ahora() - timedelta(hours=2)
        db.commit()
    assert "caducó" in _aviso(c, _confirmar(c, r.text)) and documentos(cid) == []


def test_numero_de_factura_ambiguo_en_notas_de_credito():
    c, cid, _ = escenario()
    datos = factura_form(cid)
    guardar(c, datos)
    guardar(c, {**datos, "fecha": "2026-11-04"})          # mismo número, otra fecha
    fila = {"numero": numero(), "fecha": "10/11/2026", "numero_factura_modificada": datos["numero"],
            "motivo": "Devolución", "descripcion": "Ítem", "base_imponible": 10, "tarifa_iva": 15, "iva": 1.5,
            "total": 11.5}
    assert "Hay varias facturas" in subir(c, cid, "nota_credito", libro("nota_credito", fila)).text
    assert len(documentos(cid)) == 2


def test_el_error_senala_la_fila_correcta_aunque_haya_filas_sin_detalle():
    c, cid, _ = escenario()
    n = numero()
    sin_detalle = fila_factura(numero=n, descripcion=None, cantidad=None, base_imponible=None, tarifa_iva=None)
    mala = fila_factura(numero=n, base_imponible="abc")
    r = subir(c, cid, "factura", libro("factura", sin_detalle, mala))
    assert "<td>3</td>" in r.text and "<td>base_imponible</td>" in r.text


def test_la_bitacora_de_lo_importado_guarda_la_direccion_ip():
    c, cid, _ = escenario()
    _confirmar(c, subir(c, cid, "factura", libro("factura", fila_factura())).text)
    [creado] = documentos(cid)
    [alta] = bitacora(creado.id)
    assert alta.accion == "registro.crear" and alta.ip


def test_el_resumen_final_repite_el_motivo_real_de_cada_rechazo():
    c, cid, _ = escenario()
    existente = factura_form(cid)
    guardar(c, existente)
    r = subir(c, cid, "factura", libro("factura", fila_factura(), fila_factura(total=999),
                                       fila_factura(numero=existente["numero"])))
    fin = _confirmar(c, r.text)
    assert "<strong>1</strong> comprobante(s) creado(s)" in fin.text
    assert "El total no cuadra" in fin.text and "No se admiten duplicados" in fin.text
    assert "<td>total</td>" in fin.text and "No era válido en la vista previa" not in fin.text
    creado = documentos(cid)[-1]
    assert len(documentos(cid)) == 2 and [a.accion for a in bitacora(creado.id)] == ["registro.crear"]


def test_lo_rechazado_en_la_vista_previa_no_se_importa_aunque_despues_sea_valido():
    c, cid, _ = escenario()
    existente = factura_form(cid)
    previo = guardar(c, existente)
    r = subir(c, cid, "factura", libro("factura", fila_factura(), fila_factura(numero=existente["numero"])))
    post(c, f"/registro-manual/{previo}/eliminar")            # deja de estar duplicado entre los dos pasos
    fin = _confirmar(c, r.text)
    assert "<strong>1</strong> comprobante(s) creado(s)" in fin.text
    assert "No era válido en la vista previa" in fin.text
    assert len([d for d in documentos(cid) if d.eliminado_en is None]) == 1
