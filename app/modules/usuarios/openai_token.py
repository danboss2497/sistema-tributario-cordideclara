"""RF-USR-04: validar el formato del token de OpenAI y probar su conectividad.

Reglas: el token nunca se devuelve, se muestra ni se registra. Los mensajes de error son fijos
(no se copia texto de excepciones, que podría incluir datos de la petición).
"""
import re
from dataclasses import dataclass

import httpx

URL_MODELOS = "https://api.openai.com/v1/models"
TRANSPORTE: httpx.BaseTransport | None = None  # las pruebas lo reemplazan por uno simulado
_FORMATO = re.compile(r"^sk-[A-Za-z0-9_\-]{16,300}$")


@dataclass
class Resultado:
    ok: bool
    mensaje: str


def validar_formato(token: str) -> tuple[str, str | None]:
    t = (token or "").strip()
    if not _FORMATO.match(t):
        return t, "El token no tiene un formato válido (debe empezar con «sk-» y no llevar espacios)."
    return t, None


def probar(token: str | None) -> Resultado:
    """Hace una consulta de solo lectura (listar modelos) para comprobar que el token funciona."""
    if not token:
        return Resultado(False, "Aún no hay un token guardado. Escriba su API key y pulse «Guardar» primero.")
    try:
        with httpx.Client(timeout=10.0, transport=TRANSPORTE) as cliente:
            r = cliente.get(URL_MODELOS, headers={"Authorization": f"Bearer {token}"})
    except httpx.TimeoutException:
        return Resultado(False, "No hubo respuesta de OpenAI a tiempo. Intente de nuevo en unos minutos.")
    except httpx.HTTPError:
        return Resultado(False, "No se pudo conectar con OpenAI. Revise su conexión a internet.")
    if r.status_code == 200:
        return Resultado(True, "Conexión correcta: OpenAI aceptó el token.")
    if r.status_code in (401, 403):
        return Resultado(False, "OpenAI rechazó el token (inválido, revocado o sin permisos). Guarde uno nuevo.")
    if r.status_code == 429:
        return Resultado(False, "OpenAI indica límite o saldo agotado (error 429). Revise su cuenta de OpenAI.")
    return Resultado(False, f"OpenAI respondió con un error inesperado (código {r.status_code}).")
