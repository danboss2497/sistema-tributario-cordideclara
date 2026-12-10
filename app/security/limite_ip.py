"""Freno por dirección IP (en memoria) para el inicio de sesión y el registro. Complementa el bloqueo por cuenta, que
no impide probar muchas cuentas ni crear usuarios sin fin. Se reinicia al reiniciar el servidor."""
import threading
import time
from collections import deque

from fastapi import Request

_eventos: dict[tuple[str, str], deque] = {}
_candado = threading.Lock()
MAX_CLAVES = 10_000


def _ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def _vigentes(clave: tuple[str, str], ventana: float) -> deque:
    cola = _eventos.get(clave) or deque()
    while cola and time.monotonic() - cola[0] > ventana:
        cola.popleft()
    return cola


def excedido(request: Request, que: str, maximo: int, ventana: float) -> bool:
    with _candado:
        return len(_vigentes((que, _ip(request)), ventana)) >= maximo


def anotar(request: Request, que: str, ventana: float) -> None:
    clave = (que, _ip(request))
    with _candado:
        if len(_eventos) >= MAX_CLAVES:
            _eventos.clear()
        cola = _vigentes(clave, ventana)
        cola.append(time.monotonic())
        _eventos[clave] = cola


def reiniciar() -> None:
    with _candado:
        _eventos.clear()
