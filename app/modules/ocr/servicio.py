"""Ciclo de un escaneo: cargar, guardar la lectura, corregir, validar, descartar y reprocesar.

en cola → procesando → por revisar | rechazado | error → validado | duplicado | descartado
Nada se borra de la base (RN-07). Cada lectura y corrección queda en `escaneo_versiones` y en la bitácora (sin
nombres ni identificaciones de terceros). Ninguna función hace commit.
"""
import hashlib
import json
import secrets
from dataclasses import dataclass
from decimal import Decimal

from fastapi import Request
from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.models.contribuyente import Contribuyente
from app.models.documento import Documento, DocumentoItem
from app.models.escaneo import EDITABLES, EN_MARCHA, ESTADOS_ESCANEO, Escaneo, EscaneoVersion
from app.models.usuario import Usuario, ahora
from app.modules.documentos import servicio as docs
from app.modules.ia import cola as cola_ia
from app.modules.ia import servicio as ia
from app.modules.ocr import datos as d
from app.modules.ocr import lectura, revision
from app.modules.ocr.extraccion import Extraccion
from app.modules.registro import adjuntos
from app.modules.registro import servicio as registro
from app.modules.registro.formularios import OPERACIONES, DatosInvalidos, invalido
from app.modules.usuarios import contribuyentes as svc_contrib
from app.security import archivos, auditoria

# Un mismo archivo en uno de estos estados no se vuelve a leer (no se paga dos veces).
_YA_CARGADO = ("en_cola", "procesando", "por_revisar", "validado")
DESCARTABLES = ("en_cola", "por_revisar", "error", "rechazado", "duplicado")
REPROCESABLES = ("por_revisar", "error", "rechazado")
_SENSIBLES = ("emisor_razon_social", "emisor_ruc", "receptor_identificacion", "receptor_nombre", "items")


class AccionNoPermitida(ValueError):
    """La acción no corresponde al estado del escaneo. El mensaje se muestra al usuario."""


class Duplicado(ValueError):
    def __init__(self, mensaje: str, documento: Documento | None):
        super().__init__(mensaje)
        self.documento = documento


# ------------------------------------------------------------------ consultas (solo lo del propio usuario)
def _visibles(db: Session, usuario: Usuario):
    ids = svc_contrib.visibles(db, usuario).with_only_columns(Contribuyente.id)
    return select(Escaneo).where(Escaneo.contribuyente_id.in_(ids)).options(selectinload(Escaneo.contribuyente))


def obtener(db: Session, usuario: Usuario, escaneo_id: int) -> Escaneo | None:
    return db.scalar(_visibles(db, usuario).where(Escaneo.id == escaneo_id)
                     .execution_options(populate_existing=True))


def listar(db: Session, usuario: Usuario, *, estado: str = "", contribuyente_id: int | None = None,
           limite: int = 200) -> list[Escaneo]:
    q = _visibles(db, usuario)
    if estado in ESTADOS_ESCANEO:
        q = q.where(Escaneo.estado == estado)
    if contribuyente_id:
        q = q.where(Escaneo.contribuyente_id == contribuyente_id)
    return list(db.scalars(q.order_by(Escaneo.id.desc()).limit(limite)))


def datos_de(e: Escaneo) -> dict:
    return d.normalizar(json.loads(e.datos)) if e.datos else d.vacio()


def confianzas_de(e: Escaneo) -> dict:
    return json.loads(e.confianzas) if e.confianzas else {}


def avisos_de(e: Escaneo) -> list[str]:
    return json.loads(e.avisos) if e.avisos else []


def versiones(db: Session, escaneo_id: int) -> list[EscaneoVersion]:
    return list(db.scalars(select(EscaneoVersion).where(EscaneoVersion.escaneo_id == escaneo_id)
                           .order_by(EscaneoVersion.id)))


# ------------------------------------------------------------------ auxiliares
def _auditar(db: Session, request: Request | None, usuario_id: int, accion: str, e: Escaneo, detalle: str) -> None:
    auditoria.registrar(db, request, None, f"escaneo.{accion}", "escaneo", e.id, detalle, usuario_id=usuario_id)


def _version(db: Session, e: Escaneo, tipo: str, datos: dict, usuario_id: int | None, motor: str | None = None) -> None:
    db.add(EscaneoVersion(escaneo_id=e.id, tipo=tipo, usuario_id=usuario_id, motor=motor,
                          datos=json.dumps(datos, ensure_ascii=False)))


def _cambiar_estado(db: Session, e: Escaneo, desde: tuple[str, ...], nuevo: str) -> None:
    """Cambio atómico: dos clics (o la cola y un usuario) no pueden hacer lo mismo dos veces."""
    tomado = db.execute(update(Escaneo).where(Escaneo.id == e.id, Escaneo.estado.in_(desde))
                        .values(estado=nuevo, actualizado_en=ahora())).rowcount
    if tomado != 1:
        actual = db.scalar(select(Escaneo.estado).where(Escaneo.id == e.id))
        raise AccionNoPermitida(f"No se puede: el escaneo está «{ESTADOS_ESCANEO.get(actual, actual)}».")
    db.refresh(e)


# ------------------------------------------------------------------ carga (RF-OCR-01)
def _nuevo(db: Session, usuario: Usuario, c: Contribuyente, lote: str, nombre: str, contenido: bytes,
           autorizo_ia: bool) -> Escaneo:
    e = Escaneo(contribuyente_id=c.id, usuario_id=usuario.id, lote=lote, nombre_original=lectura.nombre_seguro(nombre),
                tamano=len(contenido), envio_ia_autorizado=autorizo_ia, estado="rechazado")
    try:
        e.tipo = adjuntos.validar(nombre, contenido, maximo_mb=settings.OCR_MAX_MB)
    except adjuntos.AdjuntoInvalido as error:      # extensión, firma real o tamaño: no se guarda el archivo
        e.motivo = str(error).replace("El respaldo", "El archivo").replace("de respaldo ", "")
        return e
    e.sha256 = hashlib.sha256(contenido).hexdigest()
    previo = db.scalar(select(Escaneo.id).where(Escaneo.contribuyente_id == c.id, Escaneo.sha256 == e.sha256,
                                                Escaneo.estado.in_(_YA_CARGADO)).limit(1))
    if previo:
        e.estado, e.motivo = "duplicado", f"Es exactamente el mismo archivo que el escaneo N.º {previo}."
        return e
    e.archivo, e.estado = archivos.guardar_cifrado(contenido), "en_cola"
    return e


def cargar(db: Session, usuario: Usuario, c: Contribuyente, subidos: list[tuple[str, bytes]], *, autorizo_ia: bool,
           request: Request | None = None) -> list[Escaneo]:
    """Un escaneo por archivo (los inválidos quedan «rechazado» con su motivo). Si algo falla, no quedan archivos."""
    if not c.activo or c.eliminado_en is not None:
        raise AccionNoPermitida("El contribuyente está inactivo.")
    if not 1 <= len(subidos) <= settings.OCR_MAX_ARCHIVOS_LOTE:
        raise AccionNoPermitida(f"Seleccione entre 1 y {settings.OCR_MAX_ARCHIVOS_LOTE} archivos por lote.")
    lote, creados = secrets.token_hex(8), []
    try:
        for nombre, contenido in subidos:
            e = _nuevo(db, usuario, c, lote, nombre, contenido, autorizo_ia)
            db.add(e)
            db.flush()
            creados.append(e)
            _auditar(db, request, usuario.id, "cargar", e,
                     f"{e.tipo or 'no válido'}, {e.tamano} bytes · {ESTADOS_ESCANEO[e.estado]} · envío a OpenAI "
                     f"{'autorizado' if autorizo_ia else 'no autorizado'}")
    except Exception:
        borrar_archivos(creados)
        raise
    return creados


def borrar_archivos(creados: list[Escaneo]) -> None:
    for e in creados:
        adjuntos.borrar(e.archivo)


# ------------------------------------------------------------------ resultado de la lectura
def _operacion_probable(c: Contribuyente, datos: dict) -> str:
    return "venta" if registro.es_el_propio(c, datos["emisor_ruc"]) else "compra"


def aplicar_extraccion(db: Session, e: Escaneo, r: Extraccion, usuario_id: int) -> None:
    """Guarda lo leído. Una lectura vacía (rechazo o error) no borra datos que ya hubiera."""
    e.estado, e.motivo, e.paginas = r.estado, r.motivo[:500], r.paginas
    e.avisos = json.dumps(r.avisos, ensure_ascii=False)
    e.procesado_en = ahora()
    if not d.esta_vacio(r.datos) or not e.datos:
        e.motor, e.datos = r.motor, json.dumps(r.datos, ensure_ascii=False)
        e.confianzas = json.dumps(r.confianzas)
        e.confianza = None if r.confianza is None else Decimal(str(round(r.confianza, 3)))
        e.operacion = _operacion_probable(e.contribuyente, r.datos)
    _version(db, e, "extraccion", r.datos, usuario_id, r.motor)
    _auditar(db, None, usuario_id, "rechazar" if r.estado == "rechazado" else "extraer", e,
             f"motor {r.motor} · {ESTADOS_ESCANEO[r.estado]}" + (f" · {r.motivo}" if r.motivo else ""))


# ------------------------------------------------------------------ edición (RF-OCR-03)
def _cambios(antes: dict, despues: dict) -> str:
    """Para la bitácora: de los datos personales y las líneas solo se anota que cambiaron."""
    partes = [f"{k} modificado" if k in _SENSIBLES else f"{k}: {antes[k] or '—'} → {despues[k] or '—'}"
              for k in antes if antes[k] != despues[k]]
    return "; ".join(partes)


def guardar(db: Session, usuario: Usuario, e: Escaneo, datos: dict, operacion: str,
            request: Request | None = None) -> bool:
    """Guarda las correcciones del usuario. El valor extraído se conserva en las versiones. ¿Hubo cambios?"""
    _cambiar_estado(db, e, EDITABLES, "por_revisar")
    operacion = operacion if operacion in OPERACIONES else e.operacion
    antes, despues = datos_de(e), d.normalizar(datos)
    detalle = _cambios({**antes, "operacion": e.operacion}, {**despues, "operacion": operacion})
    e.motivo = ""
    if not detalle:
        return False
    e.datos, e.operacion = json.dumps(despues, ensure_ascii=False), operacion
    _version(db, e, "correccion", despues, usuario.id)
    _auditar(db, request, usuario.id, "editar", e, detalle)
    return True


# ------------------------------------------------------------------ validación (RF-OCR-04, 05 y 07)
@dataclass
class Validado:
    documento: Documento
    en_cola_ia: int | None        # entrada de la cola de clasificación (lanzar DESPUÉS del commit)


def _volcar(doc: Documento, e: Escaneo, f: revision.Factura) -> None:
    doc.tipo, doc.operacion, doc.numero, doc.fecha_emision = "factura", f.operacion, f.numero, f.fecha
    doc.clave_acceso, doc.numero_autorizacion, doc.forma_pago = f.clave, f.autorizacion, f.forma_pago
    doc.emisor_ruc, doc.emisor_razon_social = f.emisor_ruc, f.emisor_nombre
    doc.receptor_identificacion, doc.receptor_nombre = f.receptor_identificacion, f.receptor_nombre
    doc.contraparte_tipo_id = f.tipo_id
    doc.base_imponible, doc.iva, doc.total = f.base, f.iva, f.total
    doc.ice, doc.propina, doc.emisor_actividad = f.ice, f.propina, f.actividad
    doc.origen, doc.via, doc.estado = "escaneado", "ocr", "pendiente_clasificacion"
    doc.adjunto_archivo, doc.adjunto_tipo = e.archivo, e.tipo
    doc.items = [DocumentoItem(**it) for it in f.items]


def validar(db: Session, usuario: Usuario, e: Escaneo, request: Request | None = None) -> Validado:
    """El usuario verificó los datos: se crea el documento (origen «Escaneado») y se envía a clasificar."""
    _cambiar_estado(db, e, EDITABLES, "validado")
    c, datos = e.contribuyente, datos_de(e)
    if not c.activo or c.eliminado_en is not None:
        raise invalido("contribuyente", "El contribuyente está inactivo.")
    previo, explicacion = revision.duplicado(db, c.id, datos)
    if previo is not None:
        raise Duplicado(explicacion, previo)
    resultado = revision.revisar(db, c, datos, e.operacion)
    if resultado.errores:
        raise DatosInvalidos(resultado.errores)
    f = resultado.factura
    doc = registro.reutilizable_con_clave(db, c, f.clave, None)
    if doc is None:
        doc = Documento(contribuyente_id=c.id)
    else:
        ia.reiniciar_documento(db, doc)
        doc.eliminado_en = doc.eliminado_por = doc.anulado_en = doc.anulado_por = doc.anulacion_motivo = None
    _volcar(doc, e, f)
    doc.creado_por = usuario.id
    db.add(doc)
    db.flush()
    docs.vincular_nota_credito(db, doc)
    e.documento_id, e.validado_en, e.validado_por, e.motivo = doc.id, ahora(), usuario.id, ""
    _version(db, e, "validacion", datos, usuario.id)
    _auditar(db, request, usuario.id, "validar", e, f"documento {doc.id} · total {doc.total:.2f} · IVA {doc.iva:.2f}")
    auditoria.registrar(db, request, usuario, "documento.crear", "documento", doc.id,
                        f"Factura {doc.numero} · origen escaneado (escaneo {e.id}) · total {doc.total:.2f}")
    entrada = cola_ia.encolar(db, usuario, doc) if ia.clase_de_documento(doc) else None      # RF-OCR-07
    return Validado(doc, entrada)


# ------------------------------------------------------------------ anular un escaneo ya registrado (RN-07)
def puede_anularse(e: Escaneo) -> bool:
    """Solo mientras el documento siga siendo el del escaneo (si llegó el XML del SRI, ya es del SRI)."""
    return (e.estado == "validado" and e.documento is not None and e.documento.origen == "escaneado"
            and e.documento.vigente)


def anular(db: Session, usuario: Usuario, e: Escaneo, motivo: str, request: Request | None = None) -> Documento:
    """El documento se conserva como «Anulado» y deja de contar. Libera la clave de acceso y el número para poder
    registrar bien la misma factura (subiendo de nuevo el archivo o a mano)."""
    if not puede_anularse(e):
        raise AccionNoPermitida("Solo se puede anular un documento escaneado, ya validado y vigente.")
    doc = e.documento
    entrada = ia.en_cola(db, doc.id)
    if entrada is not None and entrada.estado == "en_proceso":
        raise AccionNoPermitida("El documento se está clasificando: espere un momento.")
    _cambiar_estado(db, e, ("validado",), "anulado")
    registro.marcar_anulado(db, usuario, doc, motivo)
    if doc.clave_acceso:          # la clave es única en la base: queda anotada como autorización del anulado
        if len(doc.numero_autorizacion or "") in (0, 49):
            doc.numero_autorizacion = doc.clave_acceso
        doc.clave_acceso = None
    _auditar(db, request, usuario.id, "anular", e, f"documento {doc.id} anulado")
    auditoria.registrar(db, request, usuario, "documento.anular", "documento", doc.id,
                        f"origen escaneado · estado: vigente → anulado · total {doc.total:.2f}")
    return doc


# ------------------------------------------------------------------ descartar, duplicado y reprocesar
def descartar(db: Session, usuario: Usuario, e: Escaneo, request: Request | None = None) -> None:
    """Borrado lógico (RN-07): la fila, el archivo y las versiones se conservan."""
    _cambiar_estado(db, e, DESCARTABLES, "descartado")
    e.eliminado_en, e.eliminado_por = ahora(), usuario.id
    _auditar(db, request, usuario.id, "descartar", e, "borrado lógico")


def marcar_duplicado(db: Session, usuario: Usuario, e: Escaneo, request: Request | None = None) -> None:
    previo, _ = revision.duplicado(db, e.contribuyente_id, datos_de(e))
    if previo is None:
        raise AccionNoPermitida("No hay ningún documento registrado que coincida con estos datos.")
    _cambiar_estado(db, e, EDITABLES, "duplicado")
    e.duplicado_de_id, e.motivo = previo.id, f"Duplicado del documento {previo.numero}."
    _auditar(db, request, usuario.id, "duplicado", e, f"duplicado del documento {previo.id}")


def preparar_reproceso(db: Session, usuario: Usuario, e: Escaneo, *, autorizo_ia: bool,
                       request: Request | None = None) -> None:
    if not e.archivo:
        raise AccionNoPermitida("El archivo no se guardó (se rechazó al cargarlo): súbalo de nuevo.")
    _cambiar_estado(db, e, REPROCESABLES, "en_cola")
    e.envio_ia_autorizado, e.motivo = autorizo_ia, ""
    _auditar(db, request, usuario.id, "reprocesar", e,
             f"envío a OpenAI {'autorizado' if autorizo_ia else 'no autorizado'}")


def en_marcha(escaneos: list[Escaneo]) -> bool:
    return any(e.estado in EN_MARCHA for e in escaneos)


# ------------------------------------------------------------------ derechos del titular (RF-SEG-06)
def resumen_para_exportar(db: Session, c: Contribuyente) -> list[dict]:
    filas = db.scalars(select(Escaneo).where(Escaneo.contribuyente_id == c.id, Escaneo.eliminado_en.is_(None))
                       .order_by(Escaneo.id))
    return [{"cargado_en": e.creado_en.isoformat(timespec="seconds") + "Z", "archivo": e.nombre_original,
             "estado": ESTADOS_ESCANEO.get(e.estado, e.estado), "enviado_a_openai": e.llamadas_ia > 0,
             "datos_leidos": datos_de(e)} for e in filas]


def borrar_de_titular(db: Session, c: Contribuyente, quien_id: int) -> None:
    """Fuera los archivos y todo lo leído (traen nombres e identificaciones); las filas quedan marcadas."""
    for e in db.scalars(select(Escaneo).where(Escaneo.contribuyente_id == c.id)):
        adjuntos.borrar(e.archivo)
        e.archivo = e.sha256 = None
        e.datos = e.confianzas = e.avisos = e.motivo = e.nombre_original = ""
        if e.estado not in ("validado", "anulado"):
            e.estado = "descartado"
        if e.eliminado_en is None:
            e.eliminado_en, e.eliminado_por = ahora(), quien_id
        db.execute(update(EscaneoVersion).where(EscaneoVersion.escaneo_id == e.id).values(datos=""))
