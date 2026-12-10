"""PDF de los reportes con la identidad de CordiDeclara (ReportLab, A4 horizontal).

- Encabezado Páramo con el isotipo dibujado en vectores (no depende de imágenes) y el título del reporte.
- Tipografías IBM Plex Sans / Mono y Sora incrustadas (licencia OFL, en app/recursos/fuentes_pdf): cubren tildes y ñ,
  y el texto se puede copiar y buscar.
- Cifras clave grandes antes de la primera tabla con totales; tablas con encabezado repetido en cada página, filas
  alternas y la fila de total marcada. El texto largo se reparte en líneas: nunca se recorta.
- Pie con la marca y «Página n de N».
"""
from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (KeepTogether, LongTable, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from app import marca
from app.config import BASE_DIR

ANCHO, ALTO = landscape(A4)
MARGEN = 14 * mm
ALTO_CABECERA = 22 * mm
FUENTES = BASE_DIR / "app" / "recursos" / "fuentes_pdf"

C = {nombre: colors.HexColor(valor.hex) for nombre, valor in {
    "paramo": marca.PARAMO, "laguna": marca.LAGUNA, "laguna_suave": marca.LAGUNA_SUAVE, "maiz": marca.MAIZ,
    "neblina": marca.NEBLINA, "tinta": marca.TINTA, "tinta_2": marca.TINTA_2, "linea": marca.LINEA}.items()}
SOBRE_PARAMO_2 = colors.HexColor("#a9c4c0")


@lru_cache(maxsize=1)
def _registrar_fuentes() -> None:
    for nombre, archivo in (("Plex", "IBMPlexSans-Regular.ttf"), ("Plex-SemiBold", "IBMPlexSans-SemiBold.ttf"),
                            ("Plex-Bold", "IBMPlexSans-Bold.ttf"), ("Plex-Mono", "IBMPlexMono-Regular.ttf"),
                            ("Sora", "Sora-Bold.ttf")):
        pdfmetrics.registerFont(TTFont(nombre, str(FUENTES / archivo)))


def _estilos() -> dict[str, ParagraphStyle]:
    base = ParagraphStyle("base", fontName="Plex", fontSize=8, leading=10.2, textColor=C["tinta"],
                          splitLongWords=1)
    return {
        "titulo": ParagraphStyle("titulo", base, fontName="Sora", fontSize=17, leading=21, spaceAfter=2),
        "subtitulo": ParagraphStyle("subtitulo", base, fontSize=9.5, leading=13, textColor=C["tinta_2"]),
        "seccion": ParagraphStyle("seccion", base, fontName="Sora", fontSize=11.5, leading=15, spaceBefore=12,
                                  spaceAfter=6),
        "celda": base,
        "celda_der": ParagraphStyle("celda_der", base, alignment=TA_RIGHT),
        "total": ParagraphStyle("total", base, fontName="Plex-Bold"),
        "total_der": ParagraphStyle("total_der", base, fontName="Plex-Bold", alignment=TA_RIGHT),
        "cab": ParagraphStyle("cab", base, fontName="Plex-SemiBold", fontSize=7.6, leading=9.4,
                              textColor=colors.white),
        "cab_der": ParagraphStyle("cab_der", base, fontName="Plex-SemiBold", fontSize=7.6, leading=9.4,
                                  textColor=colors.white, alignment=TA_RIGHT),
        "vacio": ParagraphStyle("vacio", base, fontSize=9, textColor=C["tinta_2"]),
        "nota": ParagraphStyle("nota", base, fontSize=7.8, leading=10.5, textColor=C["tinta_2"]),
        "kpi_etq": ParagraphStyle("kpi_etq", base, fontName="Plex-Mono", fontSize=6.8, leading=9,
                                  textColor=C["tinta_2"], alignment=TA_LEFT),
        "kpi_valor": ParagraphStyle("kpi_valor", base, fontName="Sora", fontSize=17, leading=21),
        "kpi_etq_claro": ParagraphStyle("kpi_etq_claro", base, fontName="Plex-Mono", fontSize=6.8, leading=9,
                                        textColor=SOBRE_PARAMO_2),
        "kpi_valor_claro": ParagraphStyle("kpi_valor_claro", base, fontName="Sora", fontSize=17, leading=21,
                                          textColor=colors.white),
    }


def _p(texto: str, estilo: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(texto).replace("\n", "<br/>"), estilo)


# ------------------------------------------------------------------ marca en cada página
def _isotipo(c: rl_canvas.Canvas, x: float, y: float, lado: float) -> None:
    """El isotipo de app/static/marca/isotipo.svg (lienzo 64×64) dibujado con vectores; (x, y) es la esquina inferior."""
    e = lado / 64

    def punto(px: float, py: float) -> tuple[float, float]:
        return x + px * e, y + (64 - py) * e

    c.setFillColor(colors.white)
    c.setFillAlpha(0.10)
    c.roundRect(x, y, lado, lado, 12 * e, stroke=0, fill=1)
    c.setFillAlpha(1)
    camino = c.beginPath()
    camino.moveTo(*punto(8, 54))
    for px, py in ((24, 26), (32, 38), (42, 20), (56, 54)):
        camino.lineTo(*punto(px, py))
    camino.close()
    c.setFillColor(colors.white)
    c.drawPath(camino, stroke=0, fill=1)
    c.setFillColor(C["maiz"])
    c.circle(*punto(16, 15), 6 * e, stroke=0, fill=1)


@dataclass
class _Marco:
    titulo: str
    subtitulo: str
    generado: datetime | None = None


class _Lienzo(rl_canvas.Canvas):
    """Guarda cada página para escribir «Página n de N» al final, cuando ya se sabe N."""

    marco: _Marco

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._paginas: list[dict] = []

    def showPage(self):                     # noqa: N802 (nombre de ReportLab)
        self._paginas.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._paginas)
        for estado in self._paginas:
            self.__dict__.update(estado)
            self._decorar(total)
            super().showPage()
        super().save()

    def _decorar(self, total: int) -> None:
        self.saveState()
        # Banda superior Páramo con el isotipo, la marca y el título del reporte a la derecha.
        self.setFillColor(C["paramo"])
        self.rect(0, ALTO - ALTO_CABECERA, ANCHO, ALTO_CABECERA, stroke=0, fill=1)
        self.setFillColor(C["maiz"])
        self.rect(0, ALTO - ALTO_CABECERA - 1.2, ANCHO, 1.2, stroke=0, fill=1)
        lado = 9.5 * mm
        y_logo = ALTO - ALTO_CABECERA / 2 - lado / 2
        _isotipo(self, MARGEN, y_logo, lado)
        self.setFillColor(colors.white)
        self.setFont("Sora", 13)
        self.drawString(MARGEN + lado + 3 * mm, y_logo + lado - 11, "Cordi")
        ancho_cordi = pdfmetrics.stringWidth("Cordi", "Sora", 13)
        self.setFillColor(C["maiz"])
        self.drawString(MARGEN + lado + 3 * mm + ancho_cordi, y_logo + lado - 11, "Declara")
        self.setFillColor(SOBRE_PARAMO_2)
        self.setFont("Plex-Mono", 6.3)
        self.drawString(MARGEN + lado + 3 * mm, y_logo + 1.5, "GESTIÓN TRIBUTARIA · SRI")
        self.setFillColor(colors.white)
        self.setFont("Plex-SemiBold", 9.5)
        self.drawRightString(ANCHO - MARGEN, y_logo + lado - 10, self.marco.titulo)
        self.setFillColor(SOBRE_PARAMO_2)
        self.setFont("Plex", 7.5)
        self.drawRightString(ANCHO - MARGEN, y_logo + 1.5, self.marco.subtitulo[:140])
        # Pie: línea fina, marca y número de página.
        self.setStrokeColor(C["linea"])
        self.setLineWidth(0.6)
        self.line(MARGEN, MARGEN - 3 * mm, ANCHO - MARGEN, MARGEN - 3 * mm)
        self.setFillColor(C["tinta_2"])
        self.setFont("Plex", 7)
        self.drawString(MARGEN, MARGEN - 7 * mm, f"{marca.NOMBRE} · {marca.ORIGEN.split(' · ')[0]} · "
                                                  "Clasifica y organiza; no sustituye la declaración oficial ante el SRI.")
        self.setFont("Plex-SemiBold", 7.5)
        pagina = f"Página {self._pageNumber} de {total}"
        self.drawRightString(ANCHO - MARGEN, MARGEN - 7 * mm, pagina)
        if self.marco.generado:
            self.setFont("Plex", 7)
            self.drawRightString(ANCHO - MARGEN - pdfmetrics.stringWidth(pagina, "Plex-SemiBold", 7.5) - 4 * mm,
                                 MARGEN - 7 * mm, f"Generado el {self.marco.generado:%d/%m/%Y %H:%M}")
        self.restoreState()


# ------------------------------------------------------------------ piezas del contenido
NUMERICAS = ("dinero", "entero", "porcentaje")


def _anchos(columnas: list[tuple[str, str]], filas: list[list[str]], util: float) -> list[float]:
    """Reparte el ancho según el contenido: los números no se parten; el texto largo cede espacio."""
    pesos = []
    for i, (nombre, tipo) in enumerate(columnas):
        largo = max([len(f[i]) for f in filas] + [min(len(nombre), 14)])
        pesos.append(max(min(largo, 12 if tipo in NUMERICAS else 38), 5))
    total = sum(pesos)
    return [util * p / total for p in pesos]


def _cifras_clave(columnas: list[tuple[str, str]], total: list[str], estilos) -> Table | None:
    celdas = [(nombre, valor) for (nombre, tipo), valor in zip(columnas, total) if tipo == "dinero" and valor]
    if not celdas:
        return None
    celdas = celdas[-4:]
    fila = []
    for n, (nombre, valor) in enumerate(celdas):
        principal = n == len(celdas) - 1
        fila.append([_p(nombre.upper(), estilos["kpi_etq_claro" if principal else "kpi_etq"]),
                     _p(valor, estilos["kpi_valor_claro" if principal else "kpi_valor"])])
    ancho = min(62 * mm, (ANCHO - 2 * MARGEN) / len(celdas))
    t = Table([fila], colWidths=[ancho] * len(celdas), hAlign="LEFT")
    estilo = [("BOX", (0, 0), (-1, -1), 0.6, C["linea"]), ("LINEAFTER", (0, 0), (-2, -1), 0.6, C["linea"]),
              ("BACKGROUND", (0, 0), (-1, -1), colors.white), ("BACKGROUND", (-1, 0), (-1, 0), C["paramo"]),
              ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
              ("LEFTPADDING", (0, 0), (-1, -1), 9), ("VALIGN", (0, 0), (-1, -1), "TOP")]
    t.setStyle(TableStyle(estilo))
    return t


def _tabla(columnas: list[tuple[str, str]], filas: list[list[str]], total: list[str] | None, estilos) -> LongTable:
    util = ANCHO - 2 * MARGEN
    todas = filas + ([total] if total else [])
    numerica = [tipo in NUMERICAS for _, tipo in columnas]
    if len(columnas) > 8:                                   # tablas muy anchas: letra algo menor
        estilos = {k: ParagraphStyle(k + "_chica", e, fontSize=e.fontSize - 1, leading=e.leading - 1.2)
                   for k, e in estilos.items()}
    cab = [_p(nombre, estilos["cab_der" if numerica[i] else "cab"]) for i, (nombre, _) in enumerate(columnas)]
    cuerpo = []
    for n, fila in enumerate(todas):
        es_total = total is not None and n == len(todas) - 1
        clave = "total" if es_total else "celda"
        cuerpo.append([_p(v, estilos[clave + ("_der" if numerica[i] else "")]) for i, v in enumerate(fila)])
    t = LongTable([cab] + cuerpo, colWidths=_anchos(columnas, todas, util), repeatRows=1, hAlign="LEFT")
    estilo = [("BACKGROUND", (0, 0), (-1, 0), C["paramo"]),
              ("VALIGN", (0, 0), (-1, -1), "TOP"),
              ("TOPPADDING", (0, 0), (-1, -1), 3.6), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.6),
              ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
              ("TOPPADDING", (0, 0), (-1, 0), 5), ("BOTTOMPADDING", (0, 0), (-1, 0), 5),
              ("LINEBELOW", (0, 1), (-1, -1), 0.35, C["linea"])]
    for n in range(1, len(cuerpo) + 1):
        if n % 2 == 0:
            estilo.append(("BACKGROUND", (0, n), (-1, n), C["neblina"]))
    if total:
        estilo += [("LINEABOVE", (0, -1), (-1, -1), 1.1, C["tinta"]), ("BACKGROUND", (0, -1), (-1, -1), C["laguna_suave"]),
                   ("NOSPLIT", (0, -3 if len(cuerpo) > 2 else 1), (-1, -1))]   # el total nunca queda solo en una hoja
    t.setStyle(TableStyle(estilo))
    return t


# ------------------------------------------------------------------ documento
@dataclass
class SeccionPDF:
    titulo: str
    columnas: list[tuple[str, str]]
    filas: list[list[str]]                 # ya como se leen en pantalla
    total: list[str] | None
    vacio: str


def generar(titulo: str, subtitulo: str, secciones: list[SeccionPDF], notas: list[str],
            generado: datetime | None = None) -> bytes:
    _registrar_fuentes()
    estilos = _estilos()
    salida = io.BytesIO()
    doc = SimpleDocTemplate(salida, pagesize=(ANCHO, ALTO), leftMargin=MARGEN, rightMargin=MARGEN,
                            topMargin=ALTO_CABECERA + 8 * mm, bottomMargin=MARGEN + 2 * mm,
                            title=titulo, subject=subtitulo, author=marca.NOMBRE, creator=marca.NOMBRE)
    historia = [_p(titulo, estilos["titulo"]), _p(subtitulo, estilos["subtitulo"]), Spacer(1, 4 * mm)]
    con_cifras = next((s for s in secciones if s.total and s.filas), None)
    if con_cifras is not None:
        cifras = _cifras_clave(con_cifras.columnas, con_cifras.total, estilos)
        if cifras is not None:
            historia += [cifras, Spacer(1, 2 * mm)]
    if notas:                              # al inicio: explican cómo leer las cifras y no quedan solas al final
        historia += [_p(n, estilos["nota"]) for n in notas] + [Spacer(1, 1 * mm)]
    for s in secciones:
        encabezado = _p(s.titulo, estilos["seccion"])
        if not s.filas:
            historia.append(KeepTogether([encabezado, _p(s.vacio, estilos["vacio"])]))
            continue
        historia += [encabezado, _tabla(s.columnas, s.filas, s.total, estilos)]

    class Lienzo(_Lienzo):
        marco = _Marco(titulo, subtitulo, generado)

    doc.build(historia, canvasmaker=Lienzo)
    return salida.getvalue()
