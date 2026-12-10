"""PDF y Excel con la identidad de CordiDeclara, probados sin base de datos ni servidor (solo el modelo Reporte)."""
import io
from datetime import datetime
from decimal import Decimal as D

import pypdfium2
from openpyxl import load_workbook

from app import marca
from app.modules.reportes import exportar
from app.modules.reportes.modelo import Reporte, Seccion

COLUMNAS = [("Categoría", "texto"), ("Base imponible", "dinero"), ("IVA", "dinero"), ("Total", "dinero")]


def _reporte(filas: int = 3, generado: datetime | None = None) -> Reporte:
    datos = [[f"Categoría {i}", D("10.00") * i, D("1.50") * i, D("11.50") * i] for i in range(1, filas + 1)]
    total = [None, sum(f[1] for f in datos), sum(f[2] for f in datos), sum(f[3] for f in datos)]
    return Reporte("gastos", "Gastos por categoría", "Año 2026 · Origen: Todos",
                   [Seccion("Por categoría", COLUMNAS, datos, ["Total", *total[1:]])],
                   ["Las notas de crédito restan en el mes de su factura."], generado)


def _texto(pdf: bytes) -> tuple[str, int]:
    doc = pypdfium2.PdfDocument(pdf)
    try:
        return "\n".join(doc[i].get_textpage().get_text_range() for i in range(len(doc))), len(doc)
    finally:
        doc.close()


# ------------------------------------------------------------------ PDF
def test_el_pdf_lleva_marca_cifras_clave_y_numeracion():
    texto, paginas = _texto(exportar.a_pdf(_reporte(generado=datetime(2026, 12, 10, 16, 5))))
    assert paginas == 1
    for parte in ("Cordi", "Declara", "GESTIÓN TRIBUTARIA", "Gastos por categoría", "Año 2026 · Origen: Todos",
                  "BASE IMPONIBLE", "$ 69,00", "Página 1 de 1", "Generado el 10/12/2026 16:05",
                  "Instituto Universitario Cordillera"):
        assert parte in texto, parte


def test_el_pdf_incrusta_las_fuentes_de_la_marca():
    pdf = exportar.a_pdf(_reporte())
    assert pdf.startswith(b"%PDF-") and b"/FontFile2" in pdf         # TrueType incrustada (subconjunto)
    for fuente in (b"Plex", b"Sora"):
        assert fuente in pdf


def test_el_pdf_repite_el_encabezado_y_el_total_no_queda_solo():
    texto, paginas = _texto(exportar.a_pdf(_reporte(filas=120)))
    assert paginas > 2 and texto.count("Base imponible") == paginas
    ultima = pypdfium2.PdfDocument(exportar.a_pdf(_reporte(filas=120)))
    final = ultima[len(ultima) - 1].get_textpage().get_text_range()
    ultima.close()
    assert "Total" in final and "Categoría 120" in final            # el total va con al menos su última fila


def test_el_pdf_escapa_el_texto_de_terceros():
    r = _reporte()
    r.secciones[0].filas[0][0] = "<b>Ñandú & Cía</b> (\\)"
    texto, _ = _texto(exportar.a_pdf(r))
    assert "<b>Ñandú & Cía</b>" in texto


# ------------------------------------------------------------------ Excel
def test_el_excel_conserva_la_estructura_y_aplica_la_marca():
    libro = load_workbook(io.BytesIO(exportar.a_xlsx(_reporte(generado=datetime(2026, 12, 10, 16, 5)))))
    hoja = libro.worksheets[0]
    assert (hoja["A1"].value, hoja["A2"].value, hoja["A3"].value) == ("Gastos por categoría",
                                                                        "Año 2026 · Origen: Todos", "Por categoría")
    assert "Generado el 10/12/2026 16:05" in hoja["A4"].value and marca.NOMBRE in hoja["A4"].value
    assert [hoja.cell(5, j).value for j in range(1, 5)] == [n for n, _ in COLUMNAS]
    assert hoja["A5"].fill.fgColor.rgb.endswith(marca.PARAMO.hex.lstrip("#").upper())
    assert hoja["A5"].font.color.rgb.endswith("FFFFFF") and hoja["A5"].font.bold
    assert hoja["B6"].number_format == "#,##0.00" and hoja.max_column == 4
    assert hoja.freeze_panes == "A6" and hoja.auto_filter.ref == "A5:D8"
    assert hoja["A9"].value == "Total" and hoja["A9"].font.bold
    assert hoja.page_setup.orientation == "landscape" and libro.properties.creator == marca.NOMBRE
    assert len(hoja._images) == 1                                    # logotipo arriba a la derecha


def test_el_excel_alterna_el_color_de_las_filas():
    hoja = load_workbook(io.BytesIO(exportar.a_xlsx(_reporte(filas=4)))).worksheets[0]
    neblina = marca.NEBLINA.hex.lstrip("#").upper()
    assert not hoja["A6"].fill.fgColor.rgb.endswith(neblina)
    assert hoja["A7"].fill.fgColor.rgb.endswith(neblina)
