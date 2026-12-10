"""Clave de acceso del SRI (49 dígitos): validación y generación. RN-01: identifica de forma única al comprobante.

Estructura: fecha ddmmaaaa (8) · tipo de comprobante (2) · RUC del emisor (13) · ambiente (1) · serie estab+pto (6)
· secuencial (9) · código numérico (8) · tipo de emisión (1) · dígito verificador módulo 11 (1).
"""
import re
from dataclasses import dataclass
from datetime import date

CODIGOS_TIPO = {"01": "factura", "04": "nota_credito", "07": "retencion"}
TIPO_A_CODIGO = {v: k for k, v in CODIGOS_TIPO.items()}
_SOLO_DIGITOS = re.compile(r"\d{49}")


class ClaveInvalida(ValueError):
    pass


def digito_verificador(cuarenta_y_ocho: str) -> int:
    """Módulo 11 con pesos 2..7 de derecha a izquierda (11 → 0, 10 → 1)."""
    suma = sum(int(d) * (2 + i % 6) for i, d in enumerate(reversed(cuarenta_y_ocho)))
    dv = 11 - suma % 11
    return {11: 0, 10: 1}.get(dv, dv)


@dataclass(frozen=True)
class PartesClave:
    fecha: date
    codigo_tipo: str
    ruc: str
    ambiente: str
    serie: str          # establecimiento + punto de emisión
    secuencial: str

    @property
    def numero(self) -> str:
        return f"{self.serie[:3]}-{self.serie[3:]}-{self.secuencial}"


def validar(clave: str) -> PartesClave:
    """Comprueba largo, dígitos, fecha y dígito verificador. Devuelve sus partes o lanza ClaveInvalida."""
    clave = (clave or "").strip()
    if not _SOLO_DIGITOS.fullmatch(clave) or not clave.isascii():
        raise ClaveInvalida("La clave de acceso debe tener exactamente 49 dígitos numéricos.")
    if digito_verificador(clave[:48]) != int(clave[48]):
        raise ClaveInvalida("La clave de acceso no es válida (el dígito verificador no coincide).")
    try:
        fecha = date(int(clave[4:8]), int(clave[2:4]), int(clave[0:2]))
    except ValueError:
        raise ClaveInvalida("La clave de acceso contiene una fecha imposible.") from None
    return PartesClave(fecha=fecha, codigo_tipo=clave[8:10], ruc=clave[10:23], ambiente=clave[23],
                       serie=clave[24:30], secuencial=clave[30:39])


def generar(fecha: date, tipo: str, ruc: str, serie: str, secuencial: int | str, *, ambiente: str = "2",
            codigo_numerico: str = "12345678", tipo_emision: str = "1") -> str:
    """Genera una clave válida (se usa para los XML de ejemplo y las pruebas)."""
    base = (f"{fecha:%d%m%Y}{TIPO_A_CODIGO[tipo]}{ruc}{ambiente}{serie}{int(secuencial):09d}"
            f"{codigo_numerico}{tipo_emision}")
    assert len(base) == 48, base
    return base + str(digito_verificador(base))
