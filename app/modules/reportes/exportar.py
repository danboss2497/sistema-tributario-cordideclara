"""RF-REP-05: el mismo reporte de la pantalla en Excel, CSV y PDF.

Los textos vienen de comprobantes de terceros: nunca deben actuar como fórmula al abrirlos en Excel.
"""
import csv
import io
import re
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
from openpyxl.drawing.xdr import XDRPositiveSize2D
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.units import pixels_to_EMU

from app import marca
from app.config import BASE_DIR
from app.modules.reportes import pdf
from app.modules.reportes.modelo import Reporte, Seccion
from app.templating import dinero, porcentaje

FORMATOS = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "csv": "text/csv; charset=utf-8", "pdf": "application/pdf"}
NUMERICAS = ("dinero", "entero", "porcentaje")
_PELIGROSOS = ("=", "+", "-", "@", "\t", "\r")


def _filas(s: Seccion) -> list[list]:
    return s.filas + ([s.total] if s.total else [])


# ------------------------------------------------------------------ Excel
def _nombre_de_hoja(titulo: str, usados: set[str]) -> str:
    base = re.sub(r"[\[\]:*?/\\']", " ", titulo)[:31].strip() or "Hoja"
    nombre, n = base, 1
    while nombre.lower() in usados:
        n += 1
        nombre = f"{base[:27].strip()} ({n})"
    usados.add(nombre.lower())
    return nombre


def _celda(hoja, fila: int, columna: int, valor, tipo: str = "texto"):
    if isinstance(valor, str):
        c = hoja.cell(fila, columna, ILLEGAL_CHARACTERS_RE.sub(" ", valor))
        c.data_type = "s"                       # un texto que empiece con «=» sigue siendo texto
        return c
    c = hoja.cell(fila, columna, valor)
    if tipo == "dinero":
        c.number_format = "#,##0.00"
    elif tipo == "porcentaje":
        c.number_format = '0.00" %"'
    return c


def _hex(color) -> str:
    return color.hex.lstrip("#").upper()


def _estilos_xlsx() -> dict:
    fina = Side(style="thin", color=_hex(marca.LINEA))
    return {
        "titulo": Font(name="Calibri", bold=True, size=16, color=_hex(marca.PARAMO)),
        "subtitulo": Font(name="Calibri", size=10, color=_hex(marca.TINTA_2)),
        "seccion": Font(name="Calibri", bold=True, size=12, color=_hex(marca.TINTA)),
        "marca": Font(name="Calibri", size=9, color=_hex(marca.LAGUNA)),
        "cab_fuente": Font(name="Calibri", bold=True, size=10, color="FFFFFF"),
        "cab_relleno": PatternFill("solid", fgColor=_hex(marca.PARAMO)),
        "alterna": PatternFill("solid", fgColor=_hex(marca.NEBLINA)),
        "total_relleno": PatternFill("solid", fgColor=_hex(marca.LAGUNA_SUAVE)),
        "borde": Border(bottom=fina),
        "borde_total": Border(top=Side(style="medium", color=_hex(marca.TINTA)), bottom=fina),
        "acento": PatternFill("solid", fgColor=_hex(marca.MAIZ)),
    }


LOGO_XLSX = BASE_DIR / "app" / "static" / "marca" / "png" / "logotipo-320.png"


def _logo_xlsx(hoja, titulo: str, columnas: int) -> None:
    """Logotipo arriba a la derecha de la tabla (filas 1 a 3), sin tapar el título; si la tabla es angosta, a su lado."""
    if not LOGO_XLSX.is_file():
        return
    ancho, alto = 150, 32
    anchos = [round((hoja.column_dimensions[get_column_letter(j)].width or 8.43) * 7 + 5) for j in range(1, columnas + 1)]
    x = sum(anchos) - ancho - 4
    if x < len(titulo) * 10 + 16:                       # no cabe sin tapar el título: va después de la última columna
        columna, desplazamiento = columnas, 8
    else:
        columna, acumulado = 0, 0
        while acumulado + anchos[columna] <= x:
            acumulado += anchos[columna]
            columna += 1
        desplazamiento = x - acumulado
    imagen = XLImage(str(LOGO_XLSX))
    imagen.width, imagen.height = ancho, alto
    imagen.anchor = OneCellAnchor(_from=AnchorMarker(col=columna, colOff=pixels_to_EMU(desplazamiento), row=0,
                                                     rowOff=pixels_to_EMU(6)),
                                  ext=XDRPositiveSize2D(pixels_to_EMU(ancho), pixels_to_EMU(alto)))
    hoja.add_image(imagen)


def a_xlsx(r: Reporte) -> bytes:
    """Misma estructura de siempre (A1 título, fila 5 encabezados, datos desde la fila 6) con la identidad de la marca:
    encabezado Páramo, filas alternas, total marcado, filtros, paneles fijos y hoja lista para imprimir."""
    e = _estilos_xlsx()
    libro = Workbook()
    libro.remove(libro.active)
    libro.properties.creator = marca.NOMBRE
    libro.properties.title = r.titulo
    usados: set[str] = set()
    for s in r.secciones:
        hoja = libro.create_sheet(_nombre_de_hoja(s.titulo, usados))
        hoja.sheet_view.showGridLines = False
        hoja.sheet_properties.tabColor = _hex(marca.LAGUNA)
        for i, (texto, estilo) in enumerate(((r.titulo, "titulo"), (r.subtitulo, "subtitulo"), (s.titulo, "seccion")), 1):
            _celda(hoja, i, 1, texto).font = e[estilo]
        hoja.row_dimensions[1].height = 24
        generado = f" · Generado el {r.generado:%d/%m/%Y %H:%M}" if r.generado else ""
        _celda(hoja, 4, 1, f"{marca.NOMBRE} · {marca.LEMA}{generado}").font = e["marca"]
        ultima_col = get_column_letter(len(s.columnas))
        for j, (nombre, tipo) in enumerate(s.columnas, 1):
            c = _celda(hoja, 5, j, nombre)
            c.font, c.fill = e["cab_fuente"], e["cab_relleno"]
            c.alignment = Alignment(wrap_text=True, vertical="center",
                                    horizontal="right" if tipo in NUMERICAS else "left")
            largo = max([len(nombre)] + [len(_visible(f[j - 1], tipo)) for f in _filas(s)])
            hoja.column_dimensions[get_column_letter(j)].width = min(max(largo + 3, 12), 48)
        hoja.row_dimensions[5].height = 22
        for i, fila in enumerate(_filas(s), 6):
            es_total = bool(s.total) and fila is s.total
            for j, (valor, (_, tipo)) in enumerate(zip(fila, s.columnas), 1):
                c = _celda(hoja, i, j, valor, tipo) if valor is not None else hoja.cell(i, j)
                c.border = e["borde_total"] if es_total else e["borde"]
                c.alignment = Alignment(vertical="top", wrap_text=tipo == "texto")
                if es_total:
                    c.font, c.fill = Font(name="Calibri", bold=True), e["total_relleno"]
                elif (i - 6) % 2 == 1:
                    c.fill = e["alterna"]
        if s.filas:
            fin_datos = 5 + len(s.filas)
            hoja.auto_filter.ref = f"A5:{ultima_col}{fin_datos}"
        else:
            _celda(hoja, 6, 1, s.vacio).font = e["subtitulo"]
        _logo_xlsx(hoja, r.titulo, len(s.columnas))
        hoja.freeze_panes = "A6"
        hoja.page_setup.orientation = "landscape"
        hoja.page_setup.fitToWidth, hoja.page_setup.fitToHeight = 1, 0
        hoja.sheet_properties.pageSetUpPr.fitToPage = True
        hoja.print_title_rows = "5:5"
        hoja.oddHeader.left.text = marca.NOMBRE
        hoja.oddHeader.right.text = r.titulo
        hoja.oddFooter.right.text = "Página &P de &N"
    hoja = libro[libro.sheetnames[0]]
    for i, nota in enumerate(r.notas, hoja.max_row + 2):
        _celda(hoja, i, 1, nota).font = Font(name="Calibri", italic=True, size=9, color=_hex(marca.TINTA_2))
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


# ------------------------------------------------------------------ CSV
def _csv(valor) -> str:
    """Formato de Excel en español (Ecuador): coma decimal. Un texto tipo fórmula se marca con apóstrofo."""
    if valor is None:
        return ""
    if isinstance(valor, Decimal):
        return f"{valor:.2f}".replace(".", ",")
    if isinstance(valor, str):
        return "'" + valor if valor.startswith(_PELIGROSOS) else valor
    return str(valor)


def a_csv(r: Reporte) -> bytes:
    """Una sola hoja: cada sección con su título y encabezados, separadas por una línea en blanco.
    Separador «;» y marca UTF-8 para que Excel muestre bien las tildes."""
    salida = io.StringIO()
    escritor = csv.writer(salida, delimiter=";", lineterminator="\r\n")
    escritor.writerow([_csv(r.titulo)])
    escritor.writerow([_csv(r.subtitulo)])
    for s in r.secciones:
        escritor.writerow([])
        escritor.writerow([_csv(s.titulo)])
        escritor.writerow([nombre for nombre, _ in s.columnas])
        escritor.writerows([[_csv(v) for v in fila] for fila in _filas(s)])
        if not s.filas:
            escritor.writerow([_csv(s.vacio)])
    if r.notas:
        escritor.writerow([])
        escritor.writerows([[_csv(n)] for n in r.notas])
    return salida.getvalue().encode("utf-8-sig")


# ------------------------------------------------------------------ PDF
def _visible(valor, tipo: str) -> str:
    """Como se lee en pantalla."""
    if valor is None:
        return "—" if tipo != "texto" else ""
    if tipo == "dinero":
        return dinero(valor)
    if tipo == "porcentaje":
        return porcentaje(valor)
    return str(valor)


def a_pdf(r: Reporte) -> bytes:
    def texto(s: Seccion, fila) -> list[str]:
        return [_visible(v, tipo) if v is not None or fila is not s.total else ""
                for v, (_, tipo) in zip(fila, s.columnas)]

    secciones = [pdf.SeccionPDF(s.titulo, s.columnas, [texto(s, f) for f in s.filas],
                                texto(s, s.total) if s.total else None, s.vacio) for s in r.secciones]
    return pdf.generar(r.titulo, r.subtitulo, secciones, r.notas, r.generado)


EXPORTADORES = {"xlsx": a_xlsx, "csv": a_csv, "pdf": a_pdf}


def exportar(r: Reporte, formato: str) -> bytes:
    return EXPORTADORES[formato](r)
