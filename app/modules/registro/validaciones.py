"""RF-REG-04: validación de campos sueltos. Sirve igual para el formulario (texto) y para Excel (número, fecha…).

Cada función devuelve el valor ya convertido o lanza ValorInvalido con un mensaje apto para el usuario.
"""
import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from app.modules.sri import clave_acceso as ca

CENTAVO = Decimal("0.01")
MAXIMO_DINERO = Decimal("999999999.99")
FECHA_MINIMA = date(2000, 1, 1)
CONSUMIDOR_FINAL = "9999999999999"
TIPOS_IDENTIFICACION = {"cedula": "Cédula", "ruc": "RUC", "pasaporte": "Pasaporte",
                        "consumidor_final": "Consumidor final"}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
_INICIO_PELIGROSO = "=+-@ "     # inicio de fórmula en una hoja de cálculo (inyección de fórmulas)


class ValorInvalido(ValueError):
    pass


# ------------------------------------------------------------------ texto
def _crudo(valor: object) -> str:
    """El valor tal como se escribió (sin sanear): para campos con formato estricto."""
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    return "" if valor is None else str(valor).strip()


def texto_seguro(valor: object) -> str:
    """Texto plano, sin caracteres de control y sin un inicio que una hoja de cálculo tome como fórmula."""
    limpio = _CONTROL.sub(" ", _crudo(valor))
    return re.sub(r"\s+", " ", limpio).strip().lstrip(_INICIO_PELIGROSO)


def texto(valor: object, *, minimo: int = 1, maximo: int = 300) -> str:
    t = texto_seguro(valor)
    if not t:
        raise ValorInvalido("Este dato es obligatorio.")
    if len(t) < minimo:
        raise ValorInvalido(f"Escriba al menos {minimo} caracteres.")
    if len(t) > maximo:
        raise ValorInvalido(f"Máximo {maximo} caracteres.")
    return t


# ------------------------------------------------------------------ identificación
def _provincia_valida(identificacion_: str) -> bool:
    return 1 <= int(identificacion_[:2]) <= 24 or identificacion_[:2] == "30"


def cedula_valida(cedula: str) -> bool:
    """10 dígitos, provincia válida y dígito verificador (módulo 10)."""
    if not re.fullmatch(r"[0-9]{10}", cedula) or not _provincia_valida(cedula):
        return False
    suma = 0
    for posicion, digito in enumerate(cedula[:9]):
        producto = int(digito) * (2 if posicion % 2 == 0 else 1)
        suma += producto - 9 if producto > 9 else producto
    return (10 - suma % 10) % 10 == int(cedula[9])


def ruc_valido(ruc: str) -> bool:
    """13 dígitos, provincia válida y terminado en 001."""
    return bool(re.fullmatch(r"[0-9]{13}", ruc)) and _provincia_valida(ruc) and ruc.endswith("001")


_REGLAS_IDENTIFICACION = {
    "cedula": (cedula_valida, "La cédula debe tener 10 dígitos y un dígito verificador correcto "
                              "(en Excel, escríbala como texto para no perder el cero inicial)."),
    "ruc": (ruc_valido, "El RUC debe tener 13 dígitos, provincia válida y terminar en 001."),
    "pasaporte": (lambda v: bool(re.fullmatch(r"[A-Z0-9]{3,20}", v)),
                  "El pasaporte debe tener entre 3 y 20 letras o números, sin espacios."),
}


def identificacion(tipo: object, valor: object, permitidos: tuple[str, ...]) -> tuple[str, str]:
    """(tipo, identificación). `permitidos` limita los tipos según el documento (p. ej. consumidor final)."""
    t = _crudo(tipo).lower().replace(" ", "_").replace("é", "e")
    if t not in permitidos:
        raise ValorInvalido("Tipo de identificación no admitido aquí. Use: "
                            + ", ".join(TIPOS_IDENTIFICACION[p] for p in permitidos) + ".")
    v = _crudo(valor).upper()
    if t == "consumidor_final":
        if v not in ("", CONSUMIDOR_FINAL):
            raise ValorInvalido(f"El consumidor final se identifica con {CONSUMIDOR_FINAL}.")
        return t, CONSUMIDOR_FINAL
    if v == CONSUMIDOR_FINAL:
        raise ValorInvalido(f"{CONSUMIDOR_FINAL} solo corresponde a «consumidor final».")
    es_valida, mensaje = _REGLAS_IDENTIFICACION[t]
    if not es_valida(v):
        raise ValorInvalido(mensaje)
    return t, v


def identificaciones_equivalentes(ident: str) -> list[str]:
    """La cédula y el RUC de una persona natural (cédula + 001) identifican a la misma persona."""
    if len(ident) == 10 and ident.isdigit():
        return [ident, ident + "001"]
    if len(ident) == 13 and ident.endswith("001"):
        return [ident, ident[:10]]
    return [ident]


# ------------------------------------------------------------------ número, fechas y clave de acceso
def numero_comprobante(valor: object) -> str:
    v = _crudo(valor)
    if not re.fullmatch(r"[0-9]{3}-[0-9]{3}-[0-9]{9}", v):
        raise ValorInvalido("Use el formato 000-000-000000000 (3, 3 y 9 dígitos).")
    return v


def _convertir_fecha(valor: object) -> date:
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    v = _crudo(valor)
    if not v:
        raise ValorInvalido("Este dato es obligatorio.")
    for formato in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(v, formato).date()
        except ValueError:
            continue
    raise ValorInvalido("Fecha no válida: use aaaa-mm-dd o dd/mm/aaaa.")


def fecha(valor: object, hoy: date | None = None) -> date:
    """Acepta una fecha de Excel, aaaa-mm-dd o dd/mm/aaaa. Ni futura ni anterior a FECHA_MINIMA."""
    f = _convertir_fecha(valor)
    if f > (hoy or date.today()):
        raise ValorInvalido("La fecha no puede ser futura.")
    if f < FECHA_MINIMA:
        raise ValorInvalido(f"La fecha no puede ser anterior al {FECHA_MINIMA:%d/%m/%Y}.")
    return f


def periodo_fiscal(valor: object, hoy: date | None = None) -> str:
    """MM/AAAA (como en el comprobante de retención) → «AAAA-MM» (como se guarda)."""
    if isinstance(valor, (date, datetime)):       # Excel convierte «11/2026» en fecha
        mes, anio = valor.month, valor.year
    else:
        m = re.fullmatch(r"([0-9]{2})/([0-9]{4})", _crudo(valor))
        if not m or not 1 <= int(m.group(1)) <= 12:
            raise ValorInvalido("Use el formato MM/AAAA (p. ej. 11/2026).")
        mes, anio = int(m.group(1)), int(m.group(2))
    hoy = hoy or date.today()
    if (anio, mes) > (hoy.year, hoy.month) or anio < FECHA_MINIMA.year:
        raise ValorInvalido("El periodo fiscal no puede ser futuro ni anterior al año 2000.")
    return f"{anio:04d}-{mes:02d}"


def clave_acceso(valor: object) -> str | None:
    """Opcional. Si se escribe: 49 dígitos con dígito verificador módulo 11 (la misma regla que el XML del SRI)."""
    v = _crudo(valor)
    if not v:
        return None
    try:
        ca.validar(v)
    except ca.ClaveInvalida as e:
        raise ValorInvalido(str(e)) from None
    return v


def clave_describe(clave: str, tipo: str, emisor: str, numero: str, emision: date) -> bool:
    """La clave debe describir el mismo comprobante (si no, el XML del SRI podría reemplazar otro registro)."""
    p = ca.validar(clave)
    return (ca.CODIGOS_TIPO.get(p.codigo_tipo) == tipo and p.ruc in identificaciones_equivalentes(emisor)
            and p.numero == numero and p.fecha == emision)


# ------------------------------------------------------------------ números
def _decimal(valor: object) -> Decimal:
    if isinstance(valor, bool):
        raise ValorInvalido("Escriba un número.")
    v = repr(valor) if isinstance(valor, float) else _crudo(valor)
    if not v:
        raise ValorInvalido("Este dato es obligatorio.")
    if "," in v and "." not in v:
        v = v.replace(",", ".")
    if len(v) > 24 or not re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", v):
        raise ValorInvalido("Escriba un número sin separador de miles (p. ej. 1234.56).")
    return Decimal(v)


def _con_decimales(d: Decimal, paso: Decimal, decimales: int) -> Decimal:
    redondeado = d.quantize(paso, rounding=ROUND_HALF_UP)
    if abs(redondeado - d) > Decimal("0.000000001"):     # tolera el ruido de los números de Excel
        raise ValorInvalido(f"Máximo {decimales} decimales.")
    return redondeado


def dinero(valor: object) -> Decimal:
    d = _decimal(valor)
    if not 0 <= d <= MAXIMO_DINERO:
        raise ValorInvalido("El valor debe estar entre 0 y 999999999.99.")
    return _con_decimales(d, CENTAVO, 2)


def precio_unitario(valor: object) -> Decimal:
    """Como el dinero, pero con hasta 6 decimales (así vienen en las facturas)."""
    d = _decimal(valor)
    if not 0 <= d <= MAXIMO_DINERO:
        raise ValorInvalido("El valor debe estar entre 0 y 999999999.99.")
    return _con_decimales(d, Decimal("0.000001"), 6)


def porcentaje(valor: object) -> Decimal:
    d = _decimal(valor)
    if not 0 < d <= 100:
        raise ValorInvalido("El porcentaje debe ser mayor que 0 y máximo 100.")
    return _con_decimales(d, CENTAVO, 2)


def cantidad(valor: object) -> Decimal:
    """Vacía = 1."""
    if not _crudo(valor):
        return Decimal(1)
    d = _decimal(valor)
    if not 0 < d <= Decimal("9999999"):
        raise ValorInvalido("La cantidad debe ser mayor que 0.")
    return _con_decimales(d, Decimal("0.000001"), 6)
