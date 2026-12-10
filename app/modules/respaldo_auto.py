"""RF-SEG-05: respaldo periódico mientras el servidor está encendido (usa scripts/respaldo.py).

Se revisa al iniciar y cada hora: si el último respaldo_*.zip tiene más de RESPALDO_CADA_HORAS, se crea otro y se
conservan los RESPALDO_CONSERVAR más recientes. RESPALDO_CADA_HORAS=0 lo desactiva.
"""
import logging
import threading
import time
from pathlib import Path

from app.config import settings
from scripts.respaldo import crear_respaldo

log = logging.getLogger("respaldo")
REVISAR_CADA_SEGUNDOS = 3600

_parar = threading.Event()
_hilo: threading.Thread | None = None


def respaldar_si_toca() -> Path | None:
    if not settings.RESPALDO_CADA_HORAS:
        return None
    previos = [p.stat().st_mtime for p in settings.BACKUP_DIR.glob("respaldo_*.zip")]
    if previos and time.time() - max(previos) < settings.RESPALDO_CADA_HORAS * 3600:
        return None
    return crear_respaldo(conservar=settings.RESPALDO_CONSERVAR)


def _bucle() -> None:
    while not _parar.is_set():
        try:
            respaldar_si_toca()
        except Exception as e:      # solo el tipo: el mensaje podría traer datos de conexión
            log.error("No se pudo crear el respaldo automático (%s)", type(e).__name__)
        _parar.wait(REVISAR_CADA_SEGUNDOS)


def iniciar() -> None:
    global _hilo
    if not settings.RESPALDO_CADA_HORAS or (_hilo is not None and _hilo.is_alive()):
        return
    _parar.clear()
    _hilo = threading.Thread(target=_bucle, name="respaldo-auto", daemon=True)
    _hilo.start()


def detener() -> None:
    global _hilo
    _parar.set()
    if _hilo is not None:
        _hilo.join(timeout=10)
        _hilo = None
