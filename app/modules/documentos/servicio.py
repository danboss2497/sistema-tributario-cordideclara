"""Documentos: importación de comprobantes desde XML del SRI (RF-SRI-04/05/06/10, RN-01/03) y consultas (RF-DOC).

La importación es la misma para la carga manual de XML y para la sincronización con el portal: un solo camino,
una sola regla de duplicados.
"""
import hashlib
import re
from dataclasses import dataclass
from datetime import date

from fastapi import Request
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models.contribuyente import Contribuyente
from app.models.documento import (ESTADOS, ORIGENES, TIPOS_DOCUMENTO, Documento, DocumentoItem,
                                  ImportacionExcel)
from app.models.usuario import Usuario, ahora
from app.modules.documentos import totales
from app.modules.ia import servicio as ia
from app.modules.registro.validaciones import identificaciones_equivalentes
from app.modules.sri import parser
from app.modules.usuarios import contribuyentes as svc_contrib
from app.security import archivos, auditoria

POR_PAGINA = 50


# ------------------------------------------------------------------ pertenencia al contribuyente
def _misma_identificacion(a: str | None, b: str | None) -> bool:
    """Cédula y RUC de persona natural comparten los 10 primeros dígitos (el RUC añade 001)."""
    if not a or not b or not a.isdigit() or not b.isdigit():
        return False
    return a == b or (len(a) != len(b) and a[:10] == b[:10])


def operacion_para(c: Contribuyente, d: parser.DatosComprobante) -> str | None:
    """'compra' o 'venta' desde el punto de vista del contribuyente; None si el comprobante no es suyo."""
    soy_emisor = _misma_identificacion(d.emisor_ruc, c.identificacion)
    soy_receptor = _misma_identificacion(d.receptor_identificacion, c.identificacion)
    if d.tipo == "retencion":
        # Retención RECIBIDA (el contribuyente es el sujeto retenido) = retención de ventas.
        return "venta" if soy_receptor else ("compra" if soy_emisor else None)
    return "compra" if soy_receptor else ("venta" if soy_emisor else None)


class OperacionNoPermitida(ValueError):
    """La acción rompería una regla de negocio. El mensaje se muestra al usuario."""


# ------------------------------------------------------------------ importación
@dataclass
class Resultado:
    estado: str                    # nuevo | duplicado | error
    documento: Documento | None = None
    mensaje: str = ""


def _copiar_datos(doc: Documento, d: parser.DatosComprobante, operacion: str) -> None:
    doc.tipo, doc.operacion, doc.numero = d.tipo, operacion, d.numero
    doc.clave_acceso, doc.fecha_emision = d.clave_acceso, d.fecha_emision
    doc.emisor_ruc, doc.emisor_razon_social = d.emisor_ruc, d.emisor_razon_social
    doc.receptor_identificacion, doc.receptor_nombre = d.receptor_identificacion, d.receptor_nombre
    doc.base_imponible, doc.iva, doc.total = d.base_imponible, d.iva, d.total
    doc.ice, doc.propina = d.ice, d.propina
    doc.emisor_actividad = d.emisor_actividad or doc.emisor_actividad     # no se pierde la escrita a mano
    doc.periodo_fiscal, doc.numero_autorizacion, doc.fecha_autorizacion = (
        d.periodo_fiscal, d.numero_autorizacion, d.fecha_autorizacion)
    doc.motivo, doc.cod_doc_modificado = d.motivo, d.cod_doc_modificado
    doc.numero_modificado, doc.fecha_modificado = d.numero_modificado, d.fecha_modificado
    doc.items = [DocumentoItem(orden=i, **vars(it)) for i, it in enumerate(d.items, 1)]


def vincular_nota_credito(db: Session, doc: Documento) -> None:
    """RF-SRI-10 / RN-03: relaciona cada nota de crédito con la factura que modifica (y viceversa al llegar la factura)."""
    if doc.tipo == "nota_credito":
        if doc.numero_modificado and doc.cod_doc_modificado in (None, "01"):
            factura = db.scalar(select(Documento).where(
                Documento.contribuyente_id == doc.contribuyente_id, Documento.tipo == "factura",
                Documento.emisor_ruc.in_(identificaciones_equivalentes(doc.emisor_ruc)),
                Documento.numero == doc.numero_modificado, *Documento.vigentes()).order_by(Documento.id).limit(1))
            doc.factura_relacionada_id = factura.id if factura else None
    elif doc.tipo == "factura":
        db.execute(update(Documento).where(
            Documento.contribuyente_id == doc.contribuyente_id, Documento.tipo == "nota_credito",
            Documento.factura_relacionada_id.is_(None),
            Documento.emisor_ruc.in_(identificaciones_equivalentes(doc.emisor_ruc)),
            Documento.numero_modificado == doc.numero, *Documento.vigentes())
            .values(factura_relacionada_id=doc.id))


def importar_xml(db: Session, c: Contribuyente, contenido: bytes, ride: bytes | None = None, *,
                 usuario_id: int | None, via: str, sincronizacion_id: int | None = None) -> Resultado:
    """Lee, valida y guarda UN comprobante. No hace commit (lo hace quien llama, por lotes).

    - Duplicado (misma clave de acceso en el contribuyente): se omite sin tocar nada (RN-01 / RF-SRI-06).
    - Si el duplicado estaba eliminado lógicamente, se restaura con los datos del XML.
    - XML y RIDE se guardan CIFRADOS (RF-SRI-04 / RF-SEG-02).
    """
    try:
        datos = parser.parsear(contenido)
    except parser.XMLInvalido as e:
        return Resultado("error", None, str(e))
    operacion = operacion_para(c, datos)
    if operacion is None:
        return Resultado("error", None, f"El comprobante {datos.numero} no pertenece a este contribuyente "
                                        "(ni el emisor ni el receptor coinciden con su RUC o cédula).")
    existente = db.scalar(select(Documento).where(Documento.contribuyente_id == c.id,
                                                  Documento.clave_acceso == datos.clave_acceso))
    if existente is None:   # un registro manual o escaneado puede no tener (o traer mal) la clave de acceso
        existente = db.scalar(select(Documento).where(
            Documento.contribuyente_id == c.id, Documento.origen != "sri", Documento.tipo == datos.tipo,
            Documento.emisor_ruc.in_(identificaciones_equivalentes(datos.emisor_ruc)),
            Documento.numero == datos.numero, Documento.eliminado_en.is_(None))
            .order_by(Documento.anulado_en.is_not(None), Documento.id).limit(1))
    # RN-02: lo que no vino del SRI se reemplaza con los datos del XML.
    reemplaza = existente is not None and existente.eliminado_en is None and existente.origen != "sri"
    if existente is not None and existente.eliminado_en is None and not reemplaza:
        return Resultado("duplicado", existente, f"El comprobante {datos.numero} ya estaba registrado.")
    previo = _resumen_previo(existente) if reemplaza else ""

    if ride is not None and not ride[:5] == b"%PDF-":
        ride = None  # el RIDE solo se conserva si es un PDF
    nuevos: list[str] = []
    viejos: list[str] = []
    try:
        xml_archivo = archivos.guardar_cifrado(contenido)
        nuevos.append(xml_archivo)
        ride_archivo = None
        if ride is not None:
            try:
                ride_archivo = archivos.guardar_cifrado(ride)
                nuevos.append(ride_archivo)
            except ValueError:
                ride_archivo = None  # RIDE demasiado grande: se conserva el XML igualmente
        with db.begin_nested():
            doc = existente or Documento(contribuyente_id=c.id, origen="sri")
            if existente is not None:
                viejos = [x for x in (existente.xml_archivo, existente.ride_archivo) if x]
                existente.eliminado_en = existente.eliminado_por = None
                existente.anulado_en = existente.anulado_por = existente.anulacion_motivo = None
                ia.reiniciar_documento(db, existente)   # las líneas son nuevas: se clasifica otra vez
            _copiar_datos(doc, datos, operacion)
            doc.origen, doc.via, doc.estado = "sri", via, "pendiente_clasificacion"
            doc.xml_archivo, doc.ride_archivo = xml_archivo, ride_archivo
            doc.xml_sha256 = hashlib.sha256(contenido).hexdigest()
            doc.sincronizacion_id, doc.creado_por = sincronizacion_id, usuario_id
            if existente is None:
                db.add(doc)
            db.flush()
            vincular_nota_credito(db, doc)
            accion = "crear" if existente is None else ("reemplazar_por_xml" if reemplaza else "restaurar")
            auditoria.registrar(db, None, None, f"documento.{accion}",
                                "documento", doc.id, f"{TIPOS_DOCUMENTO[doc.tipo]} {doc.numero} · vía {via}{previo}",
                                usuario_id=usuario_id)
    except IntegrityError:
        _borrar_archivos(nuevos)
        return Resultado("duplicado", None, f"El comprobante {datos.numero} ya estaba registrado.")
    except ValueError as e:      # archivo mayor al máximo permitido
        _borrar_archivos(nuevos)
        return Resultado("error", None, str(e))
    except Exception:
        _borrar_archivos(nuevos)
        raise
    _borrar_archivos(viejos)
    return Resultado("nuevo", doc, f"Comprobante {doc.numero} guardado.")


def _resumen_previo(doc: Documento) -> str:
    """RN-02: lo que había antes de que el XML lo reemplace queda en la bitácora (sin datos personales).
    El adjunto y la fecha del registro manual se conservan en el propio documento."""
    texto = f" · antes {ORIGENES.get(doc.origen)}: fecha {doc.fecha_emision}, total {doc.total}, IVA {doc.iva}"
    return texto + (" (estaba anulado: el XML del SRI lo restablece)" if doc.anulado_en else "")


def _borrar_archivos(nombres: list[str]) -> None:
    for n in nombres:
        try:
            archivos.eliminar(n)
        except OSError:
            pass


# ------------------------------------------------------------------ duplicados (RN-01), comunes a manual y escaneado
def repetido(db: Session, contribuyente_id: int, *, tipo: str, emisor: str | None, numero: str | None,
             fecha: date | None, clave: str | None, excluir_id: int | None = None) -> tuple[Documento | None, str]:
    """(documento ya registrado, qué coincide: «numero» o «clave»). Se compara con TODOS los orígenes:
    mismo tipo + emisor + número + fecha, o la misma clave de acceso. Los eliminados no cuentan, ni los escaneados
    anulados (se anulan para registrarlos bien; un manual anulado sí sigue ocupando su número).
    Un dato ausente (None) simplemente no se compara."""
    otros = select(Documento).where(Documento.contribuyente_id == contribuyente_id, Documento.eliminado_en.is_(None),
                                    or_(Documento.origen != "escaneado", Documento.anulado_en.is_(None)))
    if excluir_id:
        otros = otros.where(Documento.id != excluir_id)
    # Si hay varios, primero el que vino del SRI (RN-02: es el que manda).
    preferido = (Documento.origen != "sri", Documento.id)
    if emisor and numero and fecha:
        previo = db.scalar(otros.where(
            Documento.tipo == tipo, Documento.numero == numero, Documento.fecha_emision == fecha,
            Documento.emisor_ruc.in_(identificaciones_equivalentes(emisor))).order_by(*preferido).limit(1))
        if previo is not None:
            return previo, "numero"
    return (db.scalar(otros.where(Documento.clave_acceso == clave).limit(1)) if clave else None), "clave"


def eliminado_con_clave(db: Session, contribuyente_id: int, clave: str | None) -> Documento | None:
    """La clave es única en la base, también entre los eliminados."""
    if not clave:
        return None
    return db.scalar(select(Documento).where(Documento.contribuyente_id == contribuyente_id,
                                             Documento.clave_acceso == clave, Documento.eliminado_en.is_not(None)))


def claves_existentes(db: Session, contribuyente_id: int, claves: list[str]) -> set[str]:
    """Claves de acceso ya registradas (y no eliminadas) entre las indicadas. Evita descargar lo que ya se tiene."""
    out: set[str] = set()
    for i in range(0, len(claves), 500):
        lote = claves[i:i + 500]
        out |= set(db.scalars(select(Documento.clave_acceso).where(
            Documento.contribuyente_id == contribuyente_id, Documento.eliminado_en.is_(None),
            Documento.origen == "sri",            # RN-02: lo ingresado a mano no impide descargar el XML
            Documento.clave_acceso.in_(lote))))
    return out


# ------------------------------------------------------------------ consultas (RF-DOC)
@dataclass
class Filtros:
    q: str = ""
    tipo: str = ""
    categoria_id: int | None = None
    estado: str = ""
    origen: str = ""
    desde: date | None = None
    hasta: date | None = None
    contribuyente_id: int | None = None
    pagina: int = 1


def _entero(v: str | None) -> int | None:
    return int(v) if v and v.strip().isdigit() and len(v.strip()) < 10 else None


def _fecha(v: str | None) -> date | None:
    try:
        return date.fromisoformat(v.strip()) if v and v.strip() else None
    except ValueError:
        return None


def leer_filtros(q="", tipo="", categoria="", estado="", origen="", desde="", hasta="", contribuyente="",
                 pagina="1") -> Filtros:
    """Convierte lo que llega por la URL en filtros seguros (lo inválido se ignora)."""
    return Filtros(q=re.sub(r"\s+", " ", (q or "").strip())[:100],
                   tipo=tipo if tipo in TIPOS_DOCUMENTO else "", categoria_id=_entero(categoria),
                   estado=estado if estado in ESTADOS else "", origen=origen if origen in ORIGENES else "",
                   desde=_fecha(desde), hasta=_fecha(hasta), contribuyente_id=_entero(contribuyente),
                   pagina=max(1, _entero(pagina) or 1))


def _consulta_base(db: Session, usuario: Usuario):
    ids = svc_contrib.visibles(db, usuario).with_only_columns(Contribuyente.id)
    return select(Documento).where(Documento.eliminado_en.is_(None), Documento.contribuyente_id.in_(ids))


def _como(texto: str) -> str:
    return "%" + texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def consultar(db: Session, usuario: Usuario, f: Filtros, por_pagina: int = POR_PAGINA):
    """Devuelve (documentos de la página, total, número de páginas). Alcance según el rol del usuario."""
    q = _consulta_base(db, usuario)
    if f.q:  # RF-DOC: buscar por RUC, razón social, número o clave de acceso
        p = _como(f.q)
        q = q.where(or_(Documento.emisor_ruc.ilike(p, escape="\\"), Documento.emisor_razon_social.ilike(p, escape="\\"),
                        Documento.numero.ilike(p, escape="\\"), Documento.clave_acceso.ilike(p, escape="\\"),
                        Documento.receptor_nombre.ilike(p, escape="\\"),
                        Documento.receptor_identificacion.ilike(p, escape="\\")))
    if f.tipo:
        q = q.where(Documento.tipo == f.tipo)
    if f.categoria_id:
        # También las facturas mixtas que tengan algún ítem de esa categoría (RF-IA-04).
        q = q.where(or_(Documento.categoria_id == f.categoria_id,
                        Documento.items.any(DocumentoItem.categoria_id == f.categoria_id)))
    if f.estado:
        q = q.where(Documento.estado == f.estado)
    if f.origen:
        q = q.where(Documento.origen == f.origen)
    if f.desde:
        q = q.where(Documento.fecha_emision >= f.desde)
    if f.hasta:
        q = q.where(Documento.fecha_emision <= f.hasta)
    if f.contribuyente_id:
        q = q.where(Documento.contribuyente_id == f.contribuyente_id)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    paginas = max(1, -(-total // por_pagina))
    pagina = min(f.pagina, paginas)
    docs = list(db.scalars(q.options(selectinload(Documento.categoria))
                           .order_by(Documento.fecha_emision.desc(), Documento.id.desc())
                           .limit(por_pagina).offset((pagina - 1) * por_pagina)))
    f.pagina = pagina
    return docs, total, paginas


def obtener(db: Session, usuario: Usuario, doc_id: int) -> Documento | None:
    return db.scalar(_consulta_base(db, usuario).where(Documento.id == doc_id)
                     .options(selectinload(Documento.items), selectinload(Documento.categoria)))


def notas_de_credito(db: Session, doc: Documento) -> list[Documento]:
    """Notas de crédito ligadas a una factura (RF-SRI-10), incluidas las anuladas (se muestran como tales)."""
    return list(db.scalars(select(Documento).where(Documento.factura_relacionada_id == doc.id,
                                                   Documento.eliminado_en.is_(None)).order_by(Documento.fecha_emision)))


def eliminar(db: Session, usuario: Usuario, doc: Documento, request: Request | None = None) -> None:
    """Borrado lógico (RN-07): se conserva el registro y sus archivos originales para auditoría.
    Solo lo ingresado a mano: lo que vino del SRI (o de un escaneo ya validado) no se elimina desde aquí."""
    if doc.origen != "manual":
        raise OperacionNoPermitida("Solo se pueden eliminar los registros ingresados a mano. "
                                   f"Este documento es de origen {ORIGENES.get(doc.origen, doc.origen)} y se conserva.")
    exigir_sin_notas(db, doc)
    doc.eliminado_en, doc.eliminado_por = ahora(), usuario.id
    auditoria.registrar(db, request, usuario, "documento.eliminar", "documento", doc.id,
                        f"{TIPOS_DOCUMENTO.get(doc.tipo, doc.tipo)} {doc.numero} · borrado lógico · "
                        f"origen {ORIGENES.get(doc.origen, doc.origen)} · total {doc.total}")


def exigir_sin_notas(db: Session, doc: Documento) -> None:
    """RN-03: toda nota de crédito debe seguir ligada a una factura vigente."""
    if doc.tipo == "factura" and totales.notas_vigentes(db, doc.id):
        raise OperacionNoPermitida("La factura tiene notas de crédito vigentes: anúlelas o elimínelas primero.")


# ------------------------------------------------------------------ derechos del titular (RF-SEG-06)
def resumen_para_exportar(db: Session, c: Contribuyente) -> list[dict]:
    """Datos de los documentos del titular para su exportación (sin los archivos originales)."""
    filas = db.scalars(select(Documento).where(Documento.contribuyente_id == c.id, Documento.eliminado_en.is_(None))
                       .order_by(Documento.fecha_emision, Documento.id))
    return [{"tipo": TIPOS_DOCUMENTO.get(d.tipo, d.tipo), "numero": d.numero, "clave_acceso": d.clave_acceso,
             "fecha_emision": d.fecha_emision.isoformat(), "emisor_ruc": d.emisor_ruc,
             "emisor_razon_social": d.emisor_razon_social, "receptor": d.receptor_nombre,
             "base_imponible": str(d.base_imponible), "iva": str(d.iva), "total": str(d.total),
             "ice": str(d.ice), "propina": str(d.propina), "actividad_del_emisor": d.emisor_actividad,
             "beneficiario": d.beneficiario,
             "categoria": d.categoria.nombre if d.categoria else None, "anulado": d.anulado_en is not None,
             "estado": ESTADOS.get(d.estado, d.estado), "origen": ORIGENES.get(d.origen, d.origen)} for d in filas]


def eliminar_de_titular(db: Session, c: Contribuyente, quien_id: int, marca: str) -> int:
    """El titular pidió eliminar sus datos: los documentos pasan a borrado lógico, se borran sus archivos originales
    (XML/RIDE traen nombres y direcciones) y se anonimiza al titular dentro de cada registro. Devuelve cuántos."""
    n = 0
    ia.borrar_de_titular(db, c)
    db.execute(delete(ImportacionExcel).where(ImportacionExcel.contribuyente_id == c.id))
    for d in db.scalars(select(Documento).where(Documento.contribuyente_id == c.id)):
        _borrar_archivos([x for x in (d.xml_archivo, d.ride_archivo, d.adjunto_archivo) if x])
        d.xml_archivo = d.ride_archivo = d.adjunto_archivo = d.adjunto_tipo = d.anulacion_motivo = None
        d.beneficiario = None
        if d.origen == "manual":
            d.motivo = None                     # texto libre: podría nombrar al titular
        soy_emisor = (d.operacion == "venta") if d.tipo != "retencion" else (d.operacion == "compra")
        if soy_emisor:
            d.emisor_ruc, d.emisor_razon_social = "ELIMINADO", marca
        else:
            d.receptor_identificacion, d.receptor_nombre = "ELIMINADO", marca
        if d.eliminado_en is None:
            d.eliminado_en, d.eliminado_por = ahora(), quien_id
            n += 1
    return n
