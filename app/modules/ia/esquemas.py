"""RF-IA-03: forma exigida a la respuesta de la IA (JSON Schema) y su validación con Pydantic."""
import json

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

MAX_JUSTIFICACION = 300


class RespuestaInvalida(ValueError):
    """La respuesta de la IA no sirve. El mensaje es fijo: no copia el texto recibido."""


class ItemIA(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    n: int = Field(ge=1)
    categoria: str
    confianza: float = Field(ge=0, le=1, allow_inf_nan=False)
    justificacion: str = Field(min_length=1)

    @field_validator("justificacion")
    @classmethod
    def _recortar(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("justificación vacía")
        return v[:MAX_JUSTIFICACION]


class RespuestaIA(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    items: list[ItemIA]


def esquema_json(categorias: list[str]) -> dict:
    """JSON Schema para la salida estructurada («strict»): la categoría solo puede ser una de la lista."""
    item = {
        "type": "object",
        "properties": {
            "n": {"type": "integer"},
            "categoria": {"type": "string", "enum": categorias},
            "confianza": {"type": "number", "minimum": 0, "maximum": 1},
            "justificacion": {"type": "string"},
        },
        "required": ["n", "categoria", "confianza", "justificacion"],
        "additionalProperties": False,
    }
    return {"type": "object", "properties": {"items": {"type": "array", "items": item}},
            "required": ["items"], "additionalProperties": False}


def validar(texto: str, categorias: list[str], esperados: int) -> list[ItemIA]:
    """Valida el texto recibido: JSON, tipos, rango, categoría permitida y exactamente un resultado por línea.
    No se confía en que la API haya respetado el esquema."""
    try:
        datos = RespuestaIA.model_validate(json.loads(texto))
    except (json.JSONDecodeError, TypeError, RecursionError):
        raise RespuestaInvalida("La IA no devolvió un JSON válido.") from None
    except ValidationError:
        raise RespuestaInvalida("La respuesta de la IA no tiene la forma esperada.") from None
    if any(i.categoria not in categorias for i in datos.items):
        raise RespuestaInvalida("La IA propuso una categoría que no está en la lista permitida.")
    if sorted(i.n for i in datos.items) != list(range(1, esperados + 1)):
        raise RespuestaInvalida("La IA no devolvió exactamente un resultado por cada ítem.")
    return sorted(datos.items, key=lambda i: i.n)
