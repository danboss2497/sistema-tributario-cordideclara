"""RF-REG-01/02/03 con Excel: plantillas y lectura segura de .xlsx (openpyxl).

Seguridad: solo .xlsx; tamaño comprimido, descomprimido y número de filas acotados; se lee con `read_only`,
`data_only` (se toman los valores guardados: ninguna fórmula se evalúa) y sin vínculos externos ni macros; los
textos que parecen fórmulas se sanean en `validaciones.texto_seguro`.
"""
import io
import zipfile
from dataclasses import dataclass, field

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from app.config import settings
from app.modules.registro.formularios import CAMPOS_CABECERA, CAMPOS_LINEA, TIPOS_REGISTRO

HOJA = "Datos"
MARCA_EJEMPLO = "EJEMPLO"
MAX_DESCOMPRIMIDO = 30 * 1024 * 1024
MAX_ENTRADAS_ZIP = 500


class ExcelInvalido(ValueError):
    """El archivo completo no se puede usar. El mensaje es apto para el usuario."""


@dataclass(frozen=True)
class Plantilla:
    columnas: tuple[str, ...]
    ejemplo: tuple[str, ...]
    marca: str                      # columna que empieza con «EJEMPLO» en la fila de muestra
    ayuda: tuple[str, ...]


PLANTILLAS = {
    "factura": Plantilla(
        ("numero", "fecha", "tipo_operacion", "tipo_identificacion", "identificacion", "nombre", "descripcion",
         "cantidad", "base_imponible", "tarifa_iva", "iva", "total", "clave_acceso"),
        ("001-001-000000001", "03/11/2026", "venta", "ruc", "1790012345001", "EJEMPLO - borre esta fila",
         "Servicio de asesoría", "1", "100.00", "15", "15.00", "115.00", ""),
        "nombre",
        ("Una fila por ítem o tarifa de IVA. Las filas con el mismo número forman una sola factura.",
         "iva y total son de TODA la factura: escríbalos en la primera fila (o repita el mismo valor).",
         "tipo_operacion: venta o compra (vacío = venta). En compra, tipo_identificacion = ruc del proveedor.",
         "tipo_identificacion: cedula, ruc, pasaporte o consumidor_final.")),
    "nota_credito": Plantilla(
        ("numero", "fecha", "numero_factura_modificada", "motivo", "descripcion", "cantidad", "base_imponible",
         "tarifa_iva", "iva", "total", "clave_acceso"),
        ("001-001-000000001", "10/11/2026", "001-001-000000001", "EJEMPLO - borre esta fila", "Devolución", "1",
         "10.00", "15", "1.50", "11.50", ""),
        "motivo",
        ("numero_factura_modificada: factura de venta ya registrada en el sistema (obligatoria).",
         "Una fila por ítem. Las filas con el mismo número forman una sola nota de crédito.",
         "iva y total son de TODA la nota: escríbalos en la primera fila (o repita el mismo valor).")),
    "retencion": Plantilla(
        ("numero", "fecha", "periodo_fiscal", "tipo_identificacion", "identificacion", "proveedor",
         "sustento_numero", "sustento_fecha", "impuesto", "codigo", "porcentaje", "base_imponible",
         "valor_retenido", "clave_acceso"),
        ("001-001-000000001", "12/11/2026", "11/2026", "ruc", "1790012345001", "EJEMPLO - borre esta fila",
         "001-002-000000123", "03/11/2026", "renta", "312", "1.75", "100.00", "1.75", ""),
        "proveedor",
        ("Una fila por impuesto retenido. Las filas con el mismo número forman una sola retención.",
         "periodo_fiscal: MM/AAAA, el que indica el comprobante. impuesto: renta o iva.",
         "El código y el porcentaje de la fila de ejemplo son ilustrativos: use los de su comprobante.")),
}
# Columnas de Excel que se llaman distinto que el campo del formulario
_ALIAS = {"tipo_operacion": "operacion", "proveedor": "nombre"}
_NOMBRES_COLUMNA = {v: k for k, v in _ALIAS.items()}


def columna_de(tipo: str, campo: str) -> str:
    """Nombre de la columna que corresponde a un campo con error."""
    if campo == "factura":
        return "numero_factura_modificada"
    columna = _NOMBRES_COLUMNA.get(campo, campo)
    return columna if columna in PLANTILLAS[tipo].columnas else campo


def generar_plantilla(tipo: str) -> bytes:
    plantilla = PLANTILLAS[tipo]
    libro = Workbook()
    hoja = libro.active
    hoja.title = HOJA
    hoja.append(list(plantilla.columnas))
    hoja.append(list(plantilla.ejemplo))
    for celda in hoja[1]:
        celda.font = Font(bold=True)
        hoja.column_dimensions[celda.column_letter].width = max(16, len(str(celda.value)) + 2)
        # Formato de texto: así Excel no quita ceros iniciales ni convierte números de comprobante o periodos.
        hoja.column_dimensions[celda.column_letter].number_format = "@"
    for celda in hoja[2]:
        celda.number_format = "@"
        celda.font = Font(italic=True, color="888888")
    guia = libro.create_sheet("Instrucciones")
    guia.append([f"Plantilla: {TIPOS_REGISTRO[tipo]}. Llene la hoja «{HOJA}» sin cambiar los encabezados."])
    for linea in (*plantilla.ayuda, "Fechas: dd/mm/aaaa. Números sin separador de miles (1234.56).",
                  "Escriba valores, no fórmulas. La fila de ejemplo se ignora."):
        guia.append([linea])
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


# ------------------------------------------------------------------ lectura
def maximo_bytes() -> int:
    return int(settings.REG_EXCEL_MAX_MB * 1024 * 1024)


def _revisar_archivo(nombre: str, contenido: bytes) -> None:
    if not (nombre or "").lower().endswith(".xlsx"):
        raise ExcelInvalido("Solo se admiten archivos .xlsx.")
    if len(contenido) > maximo_bytes():
        raise ExcelInvalido(f"El archivo supera el tamaño máximo ({settings.REG_EXCEL_MAX_MB:g} MB).")
    try:
        with zipfile.ZipFile(io.BytesIO(contenido)) as z:
            entradas = z.infolist()
    except zipfile.BadZipFile:
        raise ExcelInvalido("El archivo no es un Excel .xlsx válido.") from None
    if len(entradas) > MAX_ENTRADAS_ZIP or sum(i.file_size for i in entradas) > MAX_DESCOMPRIMIDO:
        raise ExcelInvalido("El archivo es demasiado grande al descomprimirlo.")


def _filas_crudas(contenido: bytes, columnas: int) -> list[tuple]:
    try:
        libro = load_workbook(io.BytesIO(contenido), read_only=True, data_only=True, keep_links=False)
        try:
            hoja = libro[HOJA] if HOJA in libro.sheetnames else libro.worksheets[0]
            hoja.reset_dimensions()          # no confiar en las dimensiones que declare el archivo
            filas = []
            limite = settings.REG_EXCEL_MAX_FILAS
            for numero, fila in enumerate(hoja.iter_rows(max_col=columnas, values_only=True), 1):
                if numero > limite * 3 + 10:
                    raise ExcelInvalido(f"El archivo tiene demasiadas filas (máximo {limite}).")
                filas.append(tuple(fila) + (None,) * (columnas - len(fila)))
            return filas
        finally:
            libro.close()
    except ExcelInvalido:
        raise
    except Exception:                        # archivo dañado o que no es una hoja de cálculo
        raise ExcelInvalido("El archivo no es un Excel .xlsx válido.") from None


@dataclass
class Fila:
    numero: int                              # número de fila en Excel
    valores: dict


def leer(tipo: str, nombre: str, contenido: bytes) -> list[Fila]:
    """Filas con datos de la hoja «Datos» (sin encabezado, filas vacías ni la de ejemplo)."""
    _revisar_archivo(nombre, contenido)
    plantilla = PLANTILLAS[tipo]
    crudas = _filas_crudas(contenido, len(plantilla.columnas))
    encabezado = tuple(str(c or "").strip().lower() for c in crudas[0]) if crudas else ()
    if encabezado != plantilla.columnas:
        raise ExcelInvalido("Los encabezados no coinciden con la plantilla: descargue la plantilla y no los cambie.")
    filas = []
    for numero, cruda in enumerate(crudas[1:], 2):
        valores = dict(zip(plantilla.columnas, cruda))
        if all(str("" if x is None else x).strip() == "" for x in cruda):
            continue
        if str(valores.get(plantilla.marca) or "").strip().upper().startswith(MARCA_EJEMPLO):
            continue
        filas.append(Fila(numero, {_ALIAS.get(k, k): x for k, x in valores.items()}))
    if not filas:
        raise ExcelInvalido("El archivo no tiene filas con datos.")
    if len(filas) > settings.REG_EXCEL_MAX_FILAS:
        raise ExcelInvalido(f"El archivo tiene demasiadas filas (máximo {settings.REG_EXCEL_MAX_FILAS}).")
    return filas


# ------------------------------------------------------------------ agrupar filas en comprobantes
@dataclass
class Grupo:
    numero: str
    filas: list[int] = field(default_factory=list)
    cabecera: dict = field(default_factory=dict)
    lineas: list[dict] = field(default_factory=list)
    conflictos: list[tuple[int, str]] = field(default_factory=list)   # (fila, campo) que contradice a la primera


def _texto(valor: object) -> str:
    return str("" if valor is None else valor).strip()


def _clave_de_grupo(tipo: str, valores: dict) -> tuple:
    numero = _texto(valores.get("numero"))
    # En compras, dos proveedores pueden usar el mismo número.
    if tipo == "factura" and _texto(valores.get("operacion")).lower() == "compra":
        return numero, "compra", _texto(valores.get("identificacion"))
    return (numero,)


def agrupar(tipo: str, filas: list[Fila]) -> list[Grupo]:
    """Una factura con varias filas (ítems o tarifas) es un solo comprobante, agrupado por su número."""
    cabeceras = CAMPOS_CABECERA[tipo] + (("numero_factura_modificada",) if tipo == "nota_credito" else ())
    grupos: dict[tuple, Grupo] = {}
    for fila in filas:
        clave = _clave_de_grupo(tipo, fila.valores)
        if not clave[0]:
            clave = ("", fila.numero)                    # sin número: cada fila se informa por separado
        grupo = grupos.setdefault(clave, Grupo(_texto(fila.valores.get("numero"))))
        grupo.filas.append(fila.numero)
        for campo in cabeceras:
            valor = fila.valores.get(campo)
            if _texto(valor) == "":
                continue
            if _texto(grupo.cabecera.get(campo)) == "":
                grupo.cabecera[campo] = valor
            elif _texto(grupo.cabecera[campo]) != _texto(valor):
                grupo.conflictos.append((fila.numero, campo))
        grupo.lineas.append({campo: fila.valores.get(campo) for campo in CAMPOS_LINEA[tipo]})
    return list(grupos.values())
