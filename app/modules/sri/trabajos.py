"""Trabajos en segundo plano: la web responde de inmediato y las sincronizaciones/cargas corren en hilos aparte.

- Un pequeño grupo de hilos ejecuta las sincronizaciones y las cargas de XML (los lotes de 500+ no bloquean la app).
- Un planificador revisa cada 30 s si hay sincronizaciones programadas (diaria, semanal, mensual) por ejecutar.
- Si el servidor se reinicia, lo que estaba en cola se retoma y lo que estaba en curso queda marcado como interrumpido.

SRI_TRABAJOS=inmediato (usado en las pruebas) ejecuta todo en el mismo hilo para que sea determinista.
"""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models.documento import Sincronizacion
from app.models.usuario import ahora
from app.modules.sri import programacion, sincronizacion

log = logging.getLogger("sri.trabajos")

_pool: ThreadPoolExecutor | None = None
_lote_pendiente: dict[int, tuple[list, list]] = {}      # id de sincronización → (archivos, avisos) de una carga manual
_planificador: "Planificador | None" = None
_lock = threading.Lock()


def _ejecutor() -> ThreadPoolExecutor:
    global _pool
    with _lock:
        if _pool is None:
            _pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="sri-trabajo")
        return _pool


def _seguro(funcion, *args):
    try:
        funcion(*args)
    except Exception:
        log.exception("Trabajo en segundo plano falló")


def _lanzar(funcion, *args):
    if settings.SRI_TRABAJOS == "inmediato":
        funcion(*args)
    else:
        _ejecutor().submit(_seguro, funcion, *args)


def encolar_portal(sync_id: int) -> None:
    _lanzar(sincronizacion.ejecutar, sync_id)


def encolar_importacion(sync_id: int, items: list, avisos: list[str]) -> None:
    _lote_pendiente[sync_id] = (items, avisos)
    _lanzar(_importar, sync_id)


def _importar(sync_id: int) -> None:
    items, avisos = _lote_pendiente.pop(sync_id, ([], []))
    sincronizacion.importar_lote(sync_id, items, avisos)


def encolar_claves(sync_id: int, claves: list[str]) -> None:
    _lanzar(sincronizacion.importar_claves, sync_id, claves)


# ------------------------------------------------------------------ planificador (RF-SRI-08)
def revisar_programaciones(ahora_local: datetime | None = None) -> list[int]:
    """Una pasada del planificador (también se llama desde las pruebas con una hora simulada)."""
    with SessionLocal() as db:
        ids = programacion.ejecutar_vencidas(db, ahora_local)
    for i in ids:
        encolar_portal(i)
    return ids


class Planificador(threading.Thread):
    def __init__(self, cada_segundos: float = 30):
        super().__init__(daemon=True, name="sri-planificador")
        self._parar = threading.Event()
        self.cada = cada_segundos

    def run(self):
        while not self._parar.wait(self.cada):
            try:
                revisar_programaciones()
            except Exception:
                log.exception("El planificador de sincronizaciones falló en esta pasada")

    def detener(self):
        self._parar.set()


def recuperar_pendientes() -> None:
    """Tras un reinicio: re-encola lo que no alcanzó a empezar y marca como interrumpido lo que estaba corriendo."""
    reencolar = []
    with SessionLocal() as db:
        for s in db.scalars(select(Sincronizacion).where(Sincronizacion.estado.in_(("en_cola", "en_curso")))):
            if s.estado == "en_cola" and s.canal == "portal" and s.disparador != "asistido":
                reencolar.append(s.id)
            else:
                s.estado, s.codigo_error, s.finalizado_en = "fallida", "interrumpida", ahora()
                s.mensaje = "Se interrumpió porque el servidor se reinició. Vuelva a ejecutarla (no se duplicará nada)."
        db.commit()
    for i in reencolar:
        encolar_portal(i)


def iniciar() -> None:
    """Se llama al arrancar la aplicación."""
    global _planificador
    if not settings.SRI_PLANIFICADOR:       # SRI_PLANIFICADOR=false (pruebas): ni planificador ni recuperación
        return
    recuperar_pendientes()
    if _planificador is None:
        _planificador = Planificador()
        _planificador.start()


def detener() -> None:
    global _planificador, _pool
    if _planificador is not None:
        _planificador.detener()
        _planificador = None
    if _pool is not None:
        _pool.shutdown(wait=False, cancel_futures=True)
        _pool = None
