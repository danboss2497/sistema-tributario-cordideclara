"""Identidad de CordiDeclara: una sola fuente para los colores, tipografías y textos de marca.

La usan la hoja de estilos (sus variables se comprueban contra esta tabla en las pruebas), el PDF y el Excel de los
reportes, y el manual de marca. Si cambia un color aquí, cambie también `app/static/css/estilos.css`: la prueba
`tests/unit/test_marca.py` avisa si quedan distintos o si un par de colores deja de cumplir WCAG AA.
"""
from dataclasses import dataclass

NOMBRE = "CordiDeclara"
LEMA = "Sus comprobantes del SRI, clasificados y listos para declarar."
ORIGEN = "Instituto Universitario Cordillera · Proyecto Integrador"


@dataclass(frozen=True)
class Color:
    nombre: str
    hex: str
    uso: str


# ------------------------------------------------------------------ paleta (modo claro)
PARAMO = Color("Páramo", "#0b3437", "Superficies de marca: panel del acceso, menú, encabezado del PDF")
LAGUNA = Color("Laguna", "#0f6b66", "Acción principal, enlaces y foco")
LAGUNA_FUERTE = Color("Laguna fuerte", "#0b5551", "Acción principal al pasar el cursor")
LAGUNA_SUAVE = Color("Laguna suave", "#e4f1ef", "Fondo de lo seleccionado o activo")
MAIZ = Color("Maíz", "#e3b649", "Único acento: el sol del logo y detalles sobre Páramo (nunca texto sobre blanco)")
NEBLINA = Color("Neblina", "#f4f7f6", "Fondo de la aplicación")
BLANCO = Color("Blanco", "#ffffff", "Tarjetas, tablas y formularios")
TINTA = Color("Tinta", "#14201f", "Texto principal")
TINTA_2 = Color("Tinta secundaria", "#55696a", "Texto de apoyo")
LINEA = Color("Línea", "#e1e8e6", "Bordes decorativos y divisiones")
LINEA_CONTROL = Color("Línea de control", "#7e8f8d", "Borde de campos (3:1 o más)")

EXITO = Color("Éxito", "#1d6b43", "Validado, correcto")
EXITO_SUAVE = Color("Éxito suave", "#e7f3ec", "Fondo de éxito")
AVISO = Color("Aviso", "#8a5300", "Requiere revisión")
AVISO_SUAVE = Color("Aviso suave", "#fbf0dc", "Fondo de aviso")
ERROR = Color("Error", "#a3261d", "Error, excedido, eliminar")
ERROR_SUAVE = Color("Error suave", "#fbeae8", "Fondo de error")
INFO = Color("Información", "#1f5a87", "Mensajes informativos")
INFO_SUAVE = Color("Información suave", "#e8f0f7", "Fondo informativo")

# ------------------------------------------------------------------ modo oscuro
OSCURO = {
    "fondo": "#0d1817", "superficie": "#14211f", "superficie-2": "#1a2a28", "texto": "#e6eeec",
    "texto-2": "#a7b8b5", "linea": "#2a3c39", "linea-control": "#6f8582", "marca": "#5cc4b8",
    "marca-suave": "#173b37", "exito": "#6fcf97", "aviso": "#f0b85a", "error": "#ff8f84", "info": "#86b9e6",
}

# Una serie por categoría de gasto (gráficos y PDF). Distinguibles entre sí y con 3:1 o más sobre blanco.
SERIES = ("#0f6b66", "#a8740f", "#2f6db0", "#7a4b9a", "#b5523a", "#4f7a22", "#5f6f73")

PALETA = (PARAMO, LAGUNA, LAGUNA_FUERTE, LAGUNA_SUAVE, MAIZ, NEBLINA, BLANCO, TINTA, TINTA_2, LINEA, LINEA_CONTROL,
          EXITO, EXITO_SUAVE, AVISO, AVISO_SUAVE, ERROR, ERROR_SUAVE, INFO, INFO_SUAVE)

# ------------------------------------------------------------------ tipografía
FUENTE_TITULOS = "Sora"
FUENTE_TEXTO = "IBM Plex Sans"
FUENTE_MONO = "IBM Plex Mono"

# Pares que la interfaz usa de verdad: (texto, fondo, mínimo WCAG, para qué). 4,5 = texto normal; 3 = bordes,
# barras, iconos y texto grande.
PARES = (
    (TINTA.hex, BLANCO.hex, 4.5, "Texto principal en tarjetas"),
    (TINTA.hex, NEBLINA.hex, 4.5, "Texto principal en el fondo"),
    (TINTA_2.hex, BLANCO.hex, 4.5, "Texto de apoyo en tarjetas"),
    (TINTA_2.hex, NEBLINA.hex, 4.5, "Texto de apoyo en el fondo"),
    (BLANCO.hex, LAGUNA.hex, 4.5, "Botón principal"),
    (BLANCO.hex, LAGUNA_FUERTE.hex, 4.5, "Botón principal (cursor encima)"),
    (LAGUNA.hex, BLANCO.hex, 4.5, "Enlaces"),
    (LAGUNA_FUERTE.hex, LAGUNA_SUAVE.hex, 4.5, "Elemento activo del menú"),
    (BLANCO.hex, PARAMO.hex, 4.5, "Texto sobre Páramo"),
    ("#b9d3cf", PARAMO.hex, 4.5, "Texto secundario sobre Páramo"),
    (MAIZ.hex, PARAMO.hex, 4.5, "Acento sobre Páramo"),
    (EXITO.hex, EXITO_SUAVE.hex, 4.5, "Estado correcto"),
    (AVISO.hex, AVISO_SUAVE.hex, 4.5, "Estado por revisar"),
    (ERROR.hex, ERROR_SUAVE.hex, 4.5, "Estado de error"),
    (INFO.hex, INFO_SUAVE.hex, 4.5, "Mensaje informativo"),
    (LINEA_CONTROL.hex, BLANCO.hex, 3.0, "Borde de los campos"),
    (OSCURO["texto"], OSCURO["fondo"], 4.5, "Modo oscuro: texto"),
    (OSCURO["texto-2"], OSCURO["superficie"], 4.5, "Modo oscuro: texto de apoyo"),
    (OSCURO["marca"], OSCURO["superficie"], 4.5, "Modo oscuro: enlaces"),
    (OSCURO["fondo"], OSCURO["marca"], 4.5, "Modo oscuro: botón principal"),
    (OSCURO["exito"], OSCURO["superficie"], 4.5, "Modo oscuro: correcto"),
    (OSCURO["aviso"], OSCURO["superficie"], 4.5, "Modo oscuro: por revisar"),
    (OSCURO["error"], OSCURO["superficie"], 4.5, "Modo oscuro: error"),
    (OSCURO["linea-control"], OSCURO["superficie"], 3.0, "Modo oscuro: borde de los campos"),
    *((s, BLANCO.hex, 3.0, f"Serie de gráfico {i + 1}") for i, s in enumerate(SERIES)),
)


def luminancia(hex_color: str) -> float:
    """Luminancia relativa (WCAG 2.1)."""
    h = hex_color.lstrip("#")
    canales = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canales)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contraste(a: str, b: str) -> float:
    """Relación de contraste WCAG 2.1 entre dos colores (1 a 21)."""
    la, lb = sorted((luminancia(a), luminancia(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def rgb(hex_color: str) -> tuple[float, float, float]:
    """Color en tres valores de 0 a 1 (para el PDF)."""
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
