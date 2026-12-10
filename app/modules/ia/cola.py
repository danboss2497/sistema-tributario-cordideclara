"""RF-IA-09: cola persistida y procesamiento en segundo plano (un solo hilo: así el límite de consumo no se salta).

Estados de la cola: pendiente → en_proceso → clasificado | error. Nada se pierde: lo que no se pudo hacer queda
«pendiente» o «error» y el botón «Clasificar pendientes» lo vuelve a intentar. Tras un reinicio del servidor NO se
reanuda solo (gastaría crédito sin que nadie lo pida).

IA_TRABAJOS=inmediato (pruebas) procesa en el mismo hilo.
"""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models.contribuyente import Contribuyente
from app.models.documento import Documento, DocumentoItem
from app.models.ia import Clasificacion, ColaIA
from app.models.usuario import Usuario, ahora
from app.modules.documentos import servicio as docs
from app.modules.ia import cliente, servicio
from app.modules.usuarios import contribuyentes as svc_contrib
from app.security import roles

log = logging.getLogger("ia.cola")

# Errores en los que ni siquiera se intentó o no tiene sentido llamarlos «fallo»: el documento sigue en cola.
_SIGUEN_PENDIENTES = {"sin_clave", "sin_saldo", "sin_categorias"}

_pool: ThreadPoolExecutor | None = None
_lock = threading.Lock()


def encolar(db: Session, usuario: Usuario, doc: Documento, *, forzar: bool = False,
            sobrescribir_manual: bool = False) -> int | None:
    """Deja el documento en cola. Devuelve el id de la entrada, o None si ya se está procesando. No hace commit."""
    e = servicio.en_cola(db, doc.id)
    if e is None:
        try:
            with db.begin_nested():
                e = ColaIA(documento_id=doc.id, solicitado_por=usuario.id)
                db.add(e)
        except IntegrityError:       # otra petición simultánea la acaba de crear: esa se encarga
            return None
    elif e.estado == "en_proceso":
        return None
    e.solicitado_por, e.estado, e.codigo_error, e.mensaje, e.intentos = usuario.id, "pendiente", None, "", 0
    e.forzar, e.sobrescribir_manual, e.actualizado_en = forzar, sobrescribir_manual, ahora()
    db.flush()
    return e.id


def lanzar(ids: list[int]) -> None:
    """Llamar DESPUÉS del commit de las entradas."""
    global _pool
    if not ids:
        return
    if settings.IA_TRABAJOS == "inmediato":
        procesar(ids)
        return
    with _lock:
        if _pool is None:
            _pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ia-cola")
        _pool.submit(_seguro, ids)


def _seguro(ids: list[int]) -> None:
    try:
        procesar(ids)
    except Exception as e:  # solo el tipo: nunca datos de la petición en los registros
        log.error("El procesamiento de la cola de IA falló (%s)", type(e).__name__)


def _marcar(entrada_id: int, estado: str, codigo: str | None, mensaje: str, intentos: int) -> None:
    with SessionLocal() as db:
        db.execute(update(ColaIA).where(ColaIA.id == entrada_id).values(
            estado=estado, codigo_error=codigo, mensaje=mensaje[:500], intentos=intentos, actualizado_en=ahora()))
        db.commit()


def procesar(ids: list[int]) -> None:
    detenido: cliente.ErrorIA | None = None   # tras un 429/caída no se insiste con el resto del lote
    for entrada_id in ids:
        with SessionLocal() as db:
            # Reclamo atómico: dos clics seguidos no producen dos llamadas.
            tomada = db.execute(update(ColaIA).where(ColaIA.id == entrada_id, ColaIA.estado == "pendiente")
                                .values(estado="en_proceso", actualizado_en=ahora())).rowcount
            db.commit()
            if tomada != 1:
                continue
            entrada = db.get(ColaIA, entrada_id)
            intentos = [0]

            def contar():
                intentos[0] += 1

            try:
                usuario = db.get(Usuario, entrada.solicitado_por)
                doc = None
                if usuario is not None and roles.puede_modificar(usuario.rol):
                    doc = docs.obtener(db, usuario, entrada.documento_id)  # permisos vigentes al procesar
                if doc is None:
                    _marcar(entrada_id, "error", "no_disponible", "El documento ya no está disponible.", 0)
                    continue
                r = servicio.clasificar(db, usuario, doc, forzar=entrada.forzar,
                                        sobrescribir_manual=entrada.sobrescribir_manual,
                                        ia_disponible=detenido is None, al_intentar=contar)
            except servicio.IAPospuesta:
                db.rollback()
                _marcar(entrada_id, "pendiente", detenido.codigo, f"En espera. {detenido.mensaje}", 0)
            except servicio.LimiteAlcanzado as e:
                db.rollback()
                _marcar(entrada_id, "pendiente", "limite", str(e), intentos[0])
            except cliente.ErrorIA as e:
                db.rollback()
                estado = "pendiente" if e.codigo in _SIGUEN_PENDIENTES else "error"
                _marcar(entrada_id, estado, e.codigo, e.mensaje, intentos[0])
                if e.detener_lote:
                    detenido = e
            except Exception as e:
                db.rollback()
                log.error("Fallo interno al clasificar el documento %s (%s)", entrada.documento_id, type(e).__name__)
                _marcar(entrada_id, "error", "interno", "Error interno al clasificar. Intente de nuevo.", intentos[0])
            else:
                if r.codigo == "revision_manual":
                    _marcar(entrada_id, "error", "respuesta_invalida", r.mensaje, intentos[0])
                elif r.codigo == "sin_factura":
                    _marcar(entrada_id, "pendiente", "sin_factura", r.mensaje, 0)
                else:
                    _marcar(entrada_id, "clasificado", None, r.mensaje, intentos[0])


@dataclass
class Lote:
    ids: list[int] = field(default_factory=list)
    demasiado_grandes: int = 0     # más ítems que el límite por lote: se clasifican de uno en uno
    sin_factura: int = 0           # notas de crédito cuya factura aún no tiene categoría
    restantes: int = 0             # quedan para el siguiente lote


def preparar_pendientes(db: Session, usuario: Usuario, contribuyente_id: int | None = None) -> Lote:
    """Encola un lote de comprobantes «pendientes de clasificación» respetando los límites. No hace commit."""
    visibles = svc_contrib.visibles(db, usuario).with_only_columns(Contribuyente.id)
    q = select(Documento).where(
        *Documento.vigentes(), Documento.contribuyente_id.in_(visibles), Documento.operacion == "compra",
        Documento.tipo.in_(("factura", "nota_credito")), Documento.estado == "pendiente_clasificacion",
        Documento.id.not_in(select(ColaIA.documento_id).where(ColaIA.estado == "en_proceso")))
    if contribuyente_id:
        q = q.where(Documento.contribuyente_id == contribuyente_id)
    q = q.order_by(Documento.tipo, Documento.fecha_emision, Documento.id)   # facturas antes que sus notas
    pendientes = list(db.scalars(q.limit(2000)))
    cuenta = dict(db.execute(select(DocumentoItem.documento_id, func.count()).where(
        DocumentoItem.documento_id.in_([d.id for d in pendientes])).group_by(DocumentoItem.documento_id)).all())
    clasificadas = set(db.scalars(select(Clasificacion.documento_id).where(
        Clasificacion.categoria_id.is_not(None),
        Clasificacion.documento_id.in_([d.factura_relacionada_id for d in pendientes if d.factura_relacionada_id]))))

    lote, items, elegidos = Lote(), 0, set()
    for d in pendientes:
        n = cuenta.get(d.id, 0)
        if d.tipo == "nota_credito":
            if d.factura_relacionada_id not in clasificadas and d.factura_relacionada_id not in elegidos:
                lote.sin_factura += 1
                continue
            n = 0   # hereda: no consume IA
        if n > settings.IA_MAX_ITEMS_LOTE:
            lote.demasiado_grandes += 1
            continue
        if len(lote.ids) >= settings.IA_MAX_DOCUMENTOS_LOTE or items + n > settings.IA_MAX_ITEMS_LOTE:
            lote.restantes += 1
            continue
        entrada_id = encolar(db, usuario, d)
        if entrada_id:
            lote.ids.append(entrada_id)
            elegidos.add(d.id)
            items += n
    return lote


def recuperar_interrumpidos() -> None:
    """Al arrancar: lo que estaba «en proceso» vuelve a la cola (no se pierde ni se llama solo a la IA)."""
    with SessionLocal() as db:
        db.execute(update(ColaIA).where(ColaIA.estado == "en_proceso").values(
            estado="pendiente", codigo_error="interrumpida", actualizado_en=ahora(),
            mensaje="Se interrumpió porque el servidor se reinició. Pulse «Clasificar pendientes»."))
        db.commit()


def detener() -> None:
    global _pool
    with _lock:
        if _pool is not None:
            _pool.shutdown(wait=False, cancel_futures=True)
            _pool = None
