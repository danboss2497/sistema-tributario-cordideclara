"""Lectura en segundo plano, sin Celery ni Redis: la web responde de inmediato y un solo hilo procesa los archivos
(así los topes de gasto no se saltan con llamadas simultáneas).

Tras un reinicio NO se reanuda sola (gastaría crédito sin que nadie lo pida): queda «Error» y se pulsa «Reprocesar».
OCR_TRABAJOS=inmediato (pruebas) procesa en el mismo hilo.
"""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select, update

from app.config import settings
from app.database import SessionLocal
from app.models.escaneo import EN_MARCHA, Escaneo
from app.models.usuario import Usuario, ahora
from app.modules.ia import servicio as ia
from app.modules.ocr import extraccion, limites, servicio
from app.security import archivos, roles
from app.security.cifrado import CifradoNoConfigurado

log = logging.getLogger("ocr.cola")
_pool: ThreadPoolExecutor | None = None
_lock = threading.Lock()


def lanzar(ids: list[int], usuario_id: int, opciones: extraccion.Opciones = extraccion.Opciones()) -> None:
    """Llamar DESPUÉS del commit. `usuario_id`: quien lo pide (a su cuenta va el consumo de IA)."""
    global _pool
    if not ids:
        return
    if settings.OCR_TRABAJOS == "inmediato":
        procesar(ids, usuario_id, opciones)
        return
    with _lock:
        if _pool is None:
            _pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ocr-cola")
        _pool.submit(_seguro, ids, usuario_id, opciones)


def _seguro(ids: list[int], usuario_id: int, opciones: extraccion.Opciones) -> None:
    try:
        procesar(ids, usuario_id, opciones)
    except Exception as e:  # solo el tipo: nunca datos de la petición en los registros
        log.error("El procesamiento de escaneos falló (%s)", type(e).__name__)


def _fallar(escaneo_id: int, motivo: str) -> None:
    with SessionLocal() as db:
        db.execute(update(Escaneo).where(Escaneo.id == escaneo_id, Escaneo.estado == "procesando")
                   .values(estado="error", motivo=motivo, actualizado_en=ahora()))
        db.commit()


def _leer_uno(escaneo_id: int, usuario_id: int, opciones: extraccion.Opciones) -> None:
    with SessionLocal() as db:
        tomado = db.execute(update(Escaneo).where(Escaneo.id == escaneo_id, Escaneo.estado == "en_cola")
                            .values(estado="procesando", actualizado_en=ahora())).rowcount
        db.commit()
        if tomado != 1:                       # descartado, o ya lo tomó otra pasada
            return
        usuario = db.get(Usuario, usuario_id)
        e = None
        if usuario is not None and roles.puede_modificar(usuario.rol):
            e = servicio.obtener(db, usuario, escaneo_id)        # permisos vigentes al procesar
        if e is None or not e.archivo:
            _fallar(escaneo_id, "El escaneo ya no está disponible.")
            return
        r = extraccion.extraer(e.tipo, archivos.leer_descifrado(e.archivo), autorizo_ia=e.envio_ia_autorizado,
                               clave=lambda: ia.clave_para(usuario), gasto=limites.Gasto(db, usuario.id, e),
                               opciones=opciones)
        db.commit()
        if db.scalar(select(Escaneo.estado).where(Escaneo.id == escaneo_id)) != "procesando":
            return
        servicio.aplicar_extraccion(db, e, r, usuario.id)
        db.commit()


def procesar(ids: list[int], usuario_id: int, opciones: extraccion.Opciones = extraccion.Opciones()) -> None:
    for escaneo_id in ids:
        try:
            _leer_uno(escaneo_id, usuario_id, opciones)
        except (CifradoNoConfigurado, FileNotFoundError):
            _fallar(escaneo_id, "No se pudo leer el archivo guardado (clave de cifrado incorrecta o archivo ausente).")
        except Exception as e:
            log.error("Fallo interno al leer el escaneo %s (%s)", escaneo_id, type(e).__name__)
            _fallar(escaneo_id, "Error interno al leer el archivo. Pulse «Reprocesar».")


def recuperar_interrumpidos() -> None:
    with SessionLocal() as db:
        db.execute(update(Escaneo).where(Escaneo.estado.in_(EN_MARCHA)).values(
            estado="error", actualizado_en=ahora(),
            motivo="Se interrumpió porque el servidor se reinició. Pulse «Reprocesar»."))
        db.commit()


def detener() -> None:
    global _pool
    with _lock:
        if _pool is not None:
            _pool.shutdown(wait=False, cancel_futures=True)
            _pool = None
