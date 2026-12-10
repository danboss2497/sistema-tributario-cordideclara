"""RF-REP-05: el mismo reporte de la pantalla en Excel, CSV y PDF.

Los textos vienen de comprobantes de terceros: nunca deben actuar como fórmula al abrirlos en Excel.
"""
import csv
import io
import re
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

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


def a_xlsx(r: Reporte) -> bytes:
    libro = Workbook()
    libro.remove(libro.active)
    usados: set[str] = set()
    for s in r.secciones:
        hoja = libro.create_sheet(_nombre_de_hoja(s.titulo, usados))
        for i, texto in enumerate((r.titulo, r.subtitulo, s.titulo), 1):
            _celda(hoja, i, 1, texto).font = Font(bold=i != 2, size=13 if i == 1 else 11)
        for j, (nombre, tipo) in enumerate(s.columnas, 1):
            c = _celda(hoja, 5, j, nombre)
            c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="E5E7EB")
            c.alignment = Alignment(wrap_text=True, vertical="top")
            largo = max([len(nombre)] + [len(_visible(f[j - 1], tipo)) for f in _filas(s)])
            hoja.column_dimensions[get_column_letter(j)].width = min(max(largo + 2, 12), 45)
        for i, fila in enumerate(_filas(s), 6):
            for j, (valor, (_, tipo)) in enumerate(zip(fila, s.columnas), 1):
                if valor is not None:
                    c = _celda(hoja, i, j, valor, tipo)
                    if s.total and fila is s.total:
                        c.font = Font(bold=True)
        if not s.filas:
            _celda(hoja, 6, 1, s.vacio)
        hoja.freeze_panes = "A6"
    hoja = libro[libro.sheetnames[0]]
    for i, nota in enumerate(r.notas, hoja.max_row + 2):
        _celda(hoja, i, 1, nota).font = Font(italic=True)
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
    hoja = pdf.Documento(r.titulo)
    hoja.parrafo(r.titulo, 15, negrita=True)
    hoja.parrafo(r.subtitulo, 9)
    for s in r.secciones:
        hoja.parrafo(s.titulo, 11, negrita=True, antes=10)
        if not s.filas:
            hoja.parrafo(s.vacio)
            continue

        def texto(fila):
            return [_visible(v, tipo) if v is not None or fila is not s.total else ""
                    for v, (_, tipo) in zip(fila, s.columnas)]

        hoja.tabla([nombre for nombre, _ in s.columnas], [texto(f) for f in s.filas],
                   [tipo in NUMERICAS for _, tipo in s.columnas], texto(s.total) if s.total else None)
    if r.notas:
        hoja.parrafo("Notas", 10, negrita=True, antes=10)
        for nota in r.notas:
            hoja.parrafo(nota, 8)
    return hoja.terminar()


EXPORTADORES = {"xlsx": a_xlsx, "csv": a_csv, "pdf": a_pdf}


def exportar(r: Reporte, formato: str) -> bytes:
    return EXPORTADORES[formato](r)
