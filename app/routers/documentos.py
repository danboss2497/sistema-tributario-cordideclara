"""Pantalla «Documentos» (RF-DOC): listado con filtros y búsqueda, detalle y descarga del archivo original y del
respaldo de un registro manual."""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.menu import contexto
from app.models.documento import ESTADOS, ORIGENES, TIPOS_DOCUMENTO, DocumentoItem
from app.models.escaneo import Escaneo
from app.models.ia import (ESTADOS_CLASIFICACION, ESTADOS_COLA, ORIGENES_CLASIFICACION, Clasificacion, ColaIA)
from app.models.parametros import Categoria
from app.models.usuario import Usuario
from app.modules.documentos import servicio, totales
from app.modules.ia import servicio as ia
from app.modules.registro import adjuntos
from app.modules.usuarios import contribuyentes as svc_contrib
from app.security import archivos, roles
from app.security.cifrado import CifradoNoConfigurado
from app.security.csrf import validar_csrf
from app.security.sesion import editor, usuario_actual
from app.templating import flash, templates

router = APIRouter(prefix="/documentos")
RUTA = "/documentos"
CLASES_ESTADO = {"pendiente_clasificacion": "", "clasificado": "info", "requiere_revision": "av", "validado": "ok"}


def _o404(db: Session, usuario: Usuario, doc_id: int):
    d = servicio.obtener(db, usuario, doc_id)
    if d is None:
        raise HTTPException(status_code=404, detail="Documento no encontrado.")
    return d


def _ia_listado(db: Session, ids: list[int]) -> dict:
    """Datos de clasificación de los documentos de la página."""
    mixtas = db.execute(select(DocumentoItem.documento_id).where(
        DocumentoItem.documento_id.in_(ids), DocumentoItem.categoria_id.is_not(None))
        .group_by(DocumentoItem.documento_id).having(func.count(func.distinct(DocumentoItem.categoria_id)) > 1))
    return {"clasificaciones": {c.documento_id: c for c in db.scalars(
                select(Clasificacion).where(Clasificacion.documento_id.in_(ids)))},
            "colas": {c.documento_id: c for c in db.scalars(select(ColaIA).where(ColaIA.documento_id.in_(ids)))},
            "mixtas": {f[0] for f in mixtas}, "origenes_ia": ORIGENES_CLASIFICACION,
            "categorias_activas": ia.categorias_activas(db), "estados_cola": ESTADOS_COLA}


def _ia_detalle(db: Session, d) -> dict:
    clas = ia.clasificacion_de(db, d.id)
    entrada = ia.en_cola(db, d.id)
    nombres = {c.id: c.nombre for c in db.scalars(select(Categoria))}
    clasificable = ia.clase_de_documento(d) is not None
    return {"clasificable": clasificable, "clas": clas, "filas_ia": ia.items_clasificados(db, d.id),
            "cola": entrada, "nombres_categoria": nombres, "categorias_activas": ia.categorias_activas(db),
            "historial": ia.historial(db, d.id) if clasificable else [],
            "reparto": ia.distribucion(d) if clas is not None else [],
            "protegida": ia.protegida(d, clas),
            # Solo se refresca sola mientras el trabajo está realmente en marcha.
            "en_marcha": entrada is not None and (entrada.estado == "en_proceso"
                                                  or (entrada.estado == "pendiente" and not entrada.codigo_error)),
            "origenes_ia": ORIGENES_CLASIFICACION, "estados_clasificacion": ESTADOS_CLASIFICACION,
            "estados_cola": ESTADOS_COLA}


@router.get("")
def listado(request: Request, q: str = "", tipo: str = "", categoria: str = "", estado: str = "", origen: str = "",
            desde: str = "", hasta: str = "", contribuyente: str = "", pagina: str = "1",
            usuario: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    f = servicio.leer_filtros(q, tipo, categoria, estado, origen, desde, hasta, contribuyente, pagina)
    docs, total, paginas = servicio.consultar(db, usuario, f)
    categorias = list(db.scalars(select(Categoria).order_by(Categoria.orden)))
    # Enlaces de paginación que conservan los filtros.
    base = {k: v for k, v in {"q": f.q, "tipo": f.tipo, "categoria": f.categoria_id or "", "estado": f.estado,
                              "origen": f.origen, "desde": f.desde or "", "hasta": f.hasta or "",
                              "contribuyente": f.contribuyente_id or ""}.items() if v != ""}
    ctx = contexto(request, usuario, RUTA, "Documentos", docs=docs, total=total, paginas=paginas, f=f,
                   tipos=TIPOS_DOCUMENTO, estados=ESTADOS, origenes=ORIGENES, categorias=categorias,
                   contribuyentes=svc_contrib.listar(db, usuario), clases_estado=CLASES_ESTADO,
                   filtros_url=base, **_ia_listado(db, [d.id for d in docs]))
    return templates.TemplateResponse(request, "pantallas/documentos.html", ctx)


@router.get("/{doc_id}")
def detalle(doc_id: int, request: Request, usuario: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    d = _o404(db, usuario, doc_id)
    ctx = contexto(request, usuario, RUTA, f"{TIPOS_DOCUMENTO.get(d.tipo, d.tipo)} {d.numero}", d=d,
                   tipos=TIPOS_DOCUMENTO, estados=ESTADOS, origenes=ORIGENES, clases_estado=CLASES_ESTADO,
                   notas=servicio.notas_de_credito(db, d) if d.tipo == "factura" else [],
                   neto=totales.total_neto(db, d) if d.tipo == "factura" else None,
                   escaneo_id=db.scalar(select(Escaneo.id).where(Escaneo.documento_id == d.id)
                                        .order_by(Escaneo.id.desc()).limit(1))
                   if roles.puede_modificar(usuario.rol) else None, **_ia_detalle(db, d))
    return templates.TemplateResponse(request, "pantallas/documento_detalle.html", ctx)


@router.get("/{doc_id}/archivo/{cual}")
def archivo_original(doc_id: int, cual: str, usuario: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    """Entrega el XML o el RIDE (PDF) originales descifrados, siempre como descarga (nunca se muestran en la página)."""
    d = _o404(db, usuario, doc_id)
    nombre = {"xml": d.xml_archivo, "ride": d.ride_archivo}.get(cual)
    if cual not in ("xml", "ride") or not nombre:
        raise HTTPException(status_code=404, detail="Este documento no tiene ese archivo.")
    tipo, ext = ("application/xml", "xml") if cual == "xml" else ("application/pdf", "pdf")
    return _descarga(nombre, tipo, f"{d.clave_acceso or d.numero}.{ext}")


def _descarga(nombre_en_disco: str, mime: str, nombre_visible: str) -> Response:
    try:
        contenido = archivos.leer_descifrado(nombre_en_disco)
    except (CifradoNoConfigurado, OSError, ValueError):
        raise HTTPException(status_code=500, detail="No se pudo leer el archivo (clave de cifrado incorrecta o archivo ausente).") from None
    return Response(contenido, media_type=mime, headers={
        "Content-Disposition": f'attachment; filename="{nombre_visible}"', "X-Content-Type-Options": "nosniff"})


@router.get("/{doc_id}/adjunto")
def respaldo(doc_id: int, usuario: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    """RF-REG-06: respaldo del registro manual. El nombre en disco sale de la base, nunca de la petición."""
    d = _o404(db, usuario, doc_id)
    if not d.adjunto_archivo or d.adjunto_tipo not in adjuntos.MIME:
        raise HTTPException(status_code=404, detail="Este documento no tiene archivo de respaldo.")
    return _descarga(d.adjunto_archivo, adjuntos.MIME[d.adjunto_tipo], f"respaldo_{d.numero}.{d.adjunto_tipo}")


@router.post("/{doc_id}/eliminar")
def eliminar(doc_id: int, request: Request, csrf: str = Form(""), usuario: Usuario = Depends(editor),
             db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    d = _o404(db, usuario, doc_id)
    try:
        servicio.eliminar(db, usuario, d, request)
    except servicio.OperacionNoPermitida as e:
        flash(request, "error", str(e))
        return RedirectResponse(f"{RUTA}/{d.id}", status_code=303)
    db.commit()
    flash(request, "ok", "Documento eliminado (se conserva su registro y archivos para auditoría).")
    return RedirectResponse(RUTA, status_code=303)
