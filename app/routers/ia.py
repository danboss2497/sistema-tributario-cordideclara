"""RF-IA: clasificar, ver, corregir y validar; reglas por proveedor y consumo.

Mismos controles que el resto del sistema: sesión, CSRF en cada POST, rol y alcance sobre el contribuyente
(un comprobante ajeno responde 404).
"""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.database import get_db
from app.menu import contexto
from app.models.ia import ESTADOS_CLASIFICACION, ESTADOS_COLA, ORIGENES_CLASIFICACION, ReglaProveedor
from app.models.parametros import Categoria
from app.models.usuario import Usuario
from app.modules.documentos import servicio as docs
from app.modules.ia import cola, consumo, servicio
from app.modules.usuarios import contribuyentes as svc_contrib
from app.security import auditoria, roles
from app.security.csrf import validar_csrf
from app.security.sesion import editor, usuario_actual
from app.templating import flash, templates

router = APIRouter()
RUTA = "/documentos"
MAX_MASIVO = 200


def _o404(db: Session, usuario: Usuario, doc_id: int):
    d = docs.obtener(db, usuario, doc_id)
    if d is None:
        raise HTTPException(status_code=404, detail="Documento no encontrado.")
    return d


def _entero(v: str | None) -> int | None:
    v = (v or "").strip()
    return int(v) if v.isascii() and v.isdigit() and len(v) < 10 else None


def _ir(destino: str) -> RedirectResponse:
    return RedirectResponse(destino, status_code=303)


# ------------------------------------------------------------------ clasificar
@router.post("/documentos/{doc_id}/clasificar")
def clasificar(doc_id: int, request: Request, forzar: str = Form(""), sobrescribir: str = Form(""),
               csrf: str = Form(""), usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    d = _o404(db, usuario, doc_id)
    volver = _ir(f"{RUTA}/{d.id}")
    clas = servicio.clasificacion_de(db, d.id)
    if servicio.clase_de_documento(d) is None:
        flash(request, "info", "Solo se clasifican las facturas y notas de crédito de compra.")
        return volver
    if clas is not None and forzar != "on":
        flash(request, "info", "Este documento ya está clasificado. Para volver a consultar use «Reclasificar».")
        return volver
    if servicio.protegida(d, clas) and sobrescribir != "on":
        flash(request, "error", "Este documento tiene una decisión de un usuario. Marque la confirmación para "
                                "reemplazarla.")
        return volver
    entrada = cola.encolar(db, usuario, d, forzar=forzar == "on", sobrescribir_manual=sobrescribir == "on")
    if entrada is None:
        flash(request, "info", "Ese documento ya se está clasificando.")
        return volver
    db.commit()
    cola.lanzar([entrada])
    e = servicio.en_cola(db, d.id)
    if e.estado == "clasificado":
        flash(request, "ok", e.mensaje)
    elif e.mensaje:
        flash(request, "error", e.mensaje)
    else:
        flash(request, "info", "Se está clasificando en segundo plano; la página se actualiza sola.")
    return volver


@router.post("/ia/clasificar-pendientes")
def clasificar_pendientes(request: Request, contribuyente_id: str = Form(""), desde_panel: str = Form(""),
                          csrf: str = Form(""), usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    cid = _entero(contribuyente_id)
    if cid and svc_contrib.obtener(db, usuario, cid) is None:
        raise HTTPException(status_code=404, detail="Contribuyente no encontrado.")
    lote = cola.preparar_pendientes(db, usuario, cid)
    if lote.ids:
        auditoria.registrar(db, request, usuario, "ia.clasificar_lote", "usuario", usuario.id,
                            f"{len(lote.ids)} documento(s) enviados a clasificar")
    db.commit()
    cola.lanzar(lote.ids)
    partes = [f"{len(lote.ids)} documento(s) enviados a clasificar." if lote.ids
              else "No hay documentos pendientes que se puedan clasificar ahora."]
    if lote.restantes:
        partes.append(f"{lote.restantes} quedan para el siguiente lote (máximo {settings.IA_MAX_DOCUMENTOS_LOTE} "
                      f"documentos y {settings.IA_MAX_ITEMS_LOTE} ítems por lote).")
    if lote.demasiado_grandes:
        partes.append(f"{lote.demasiado_grandes} superan el límite de ítems por lote: clasifíquelos uno por uno.")
    if lote.sin_factura:
        partes.append(f"{lote.sin_factura} nota(s) de crédito esperan la categoría de su factura.")
    flash(request, "ok" if lote.ids else "info", " ".join(partes))
    return _ir("/panel" if desde_panel else RUTA)


# ------------------------------------------------------------------ resultado
@router.get("/documentos/{doc_id}/clasificacion")
def ver_resultado(doc_id: int, usuario: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    d = _o404(db, usuario, doc_id)
    nombres = {c.id: c.nombre for c in db.scalars(select(Categoria))}
    clas = servicio.clasificacion_de(db, d.id)
    filas = servicio.items_clasificados(db, d.id)
    entrada = servicio.en_cola(db, d.id)
    numero = lambda v: None if v is None else float(v)  # noqa: E731
    return {
        "documento_id": d.id,
        "estado_documento": d.estado,
        "clasificacion": None if clas is None else {
            "categoria": nombres.get(clas.categoria_id), "confianza": numero(clas.confianza),
            "justificacion": clas.justificacion, "origen": clas.origen, "estado": clas.estado,
            "modelo": clas.modelo, "usuario_id": clas.usuario_id, "fecha": clas.creado_en.isoformat() + "Z"},
        "items": [{"id": i.id, "descripcion": i.descripcion, "categoria": nombres.get(i.categoria_id),
                   "confianza": numero(filas[i.id].confianza) if i.id in filas else None,
                   "origen": filas[i.id].origen if i.id in filas else None,
                   "requiere_revision": filas[i.id].requiere_revision if i.id in filas else None}
                  for i in d.items],
        "distribucion": [{"categoria": nombres.get(c), "base_imponible": str(b), "iva": str(v)}
                         for c, b, v in servicio.distribucion(d)] if clas is not None else [],
        "cola": None if entrada is None else {"estado": entrada.estado, "mensaje": entrada.mensaje},
    }


# ------------------------------------------------------------------ revisión y corrección
def _accion(request: Request, db: Session, doc_id: int, funcion, mensaje_ok: str) -> RedirectResponse:
    try:
        funcion()
    except servicio.ErrorClasificacion as e:
        db.rollback()
        flash(request, "error", str(e))
    else:
        db.commit()
        flash(request, "ok", mensaje_ok)
    return _ir(f"{RUTA}/{doc_id}")


@router.post("/documentos/{doc_id}/categoria")
def corregir(doc_id: int, request: Request, categoria_id: str = Form(""), recordar: str = Form(""),
             csrf: str = Form(""), usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    d = _o404(db, usuario, doc_id)
    return _accion(request, db, doc_id, lambda: servicio.corregir_documento(
        db, usuario, d, _entero(categoria_id), recordar=recordar == "on", request=request),
        "Categoría guardada." + (" Se recordará para este proveedor." if recordar == "on" and d.tipo == "factura" else ""))


@router.post("/documentos/{doc_id}/items/{item_id}/categoria")
def corregir_item(doc_id: int, item_id: int, request: Request, categoria_id: str = Form(""), csrf: str = Form(""),
                  usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    d = _o404(db, usuario, doc_id)
    return _accion(request, db, doc_id, lambda: servicio.corregir_item(
        db, usuario, d, item_id, _entero(categoria_id), request), "Categoría del ítem guardada.")


@router.post("/documentos/{doc_id}/beneficiario")
def beneficiario(doc_id: int, request: Request, beneficiario: str = Form(""), csrf: str = Form(""),
                 usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    d = _o404(db, usuario, doc_id)
    return _accion(request, db, doc_id, lambda: servicio.guardar_beneficiario(db, usuario, d, beneficiario, request),
                   "Persona beneficiaria guardada.")


@router.post("/documentos/{doc_id}/confirmar")
def confirmar(doc_id: int, request: Request, csrf: str = Form(""), usuario: Usuario = Depends(editor),
              db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    d = _o404(db, usuario, doc_id)
    return _accion(request, db, doc_id, lambda: servicio.confirmar(db, usuario, d, request),
                   "Clasificación revisada y confirmada.")


@router.post("/documentos/{doc_id}/validar")
def validar(doc_id: int, request: Request, csrf: str = Form(""), usuario: Usuario = Depends(editor),
            db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    d = _o404(db, usuario, doc_id)
    return _accion(request, db, doc_id, lambda: servicio.validar(db, usuario, d, request), "Documento validado.")


@router.post("/ia/reclasificar-masivo")
def reclasificar_masivo(request: Request, documento_ids: list[str] = Form(default=[]), categoria_id: str = Form(""),
                        csrf: str = Form(""), usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    """RF-DOC-06: asigna la misma categoría a varios documentos a la vez (corrección manual, sin crear reglas)."""
    validar_csrf(request, csrf)
    ids = list(dict.fromkeys(i for i in map(_entero, documento_ids) if i))
    if not ids or len(ids) > MAX_MASIVO:
        flash(request, "error", f"Seleccione entre 1 y {MAX_MASIVO} documentos.")
        return _ir(RUTA)
    elegidos = [_o404(db, usuario, i) for i in ids]  # si alguno es ajeno, no se cambia ninguno
    aplicables = [d for d in elegidos if servicio.clase_de_documento(d) is not None]
    try:
        for d in aplicables:
            servicio.corregir_documento(db, usuario, d, _entero(categoria_id), request=request)
            db.flush()
    except servicio.ErrorClasificacion as e:
        db.rollback()
        flash(request, "error", str(e))
        return _ir(RUTA)
    db.commit()
    omitidos = len(elegidos) - len(aplicables)
    flash(request, "ok", f"Categoría asignada a {len(aplicables)} documento(s)."
          + (f" Se omitieron {omitidos} que no son gastos (ventas, retenciones o anulados)." if omitidos else ""))
    return _ir(RUTA)


# ------------------------------------------------------------------ reglas por proveedor (RF-IA-07)
@router.get("/ia/reglas")
def reglas(request: Request, usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    filas = list(db.scalars(servicio.reglas_visibles(db, usuario).options(
        selectinload(ReglaProveedor.categoria), selectinload(ReglaProveedor.contribuyente))
        .order_by(ReglaProveedor.id.desc())))
    return templates.TemplateResponse(request, "pantallas/ia_reglas.html",
                                      contexto(request, usuario, RUTA, "Reglas por proveedor", filas=filas))


@router.post("/ia/reglas/{regla_id}/{accion}")
def cambiar_regla(regla_id: int, accion: str, request: Request, csrf: str = Form(""),
                  usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    r = servicio.obtener_regla(db, usuario, regla_id)
    if r is None or accion not in ("activar", "desactivar", "eliminar"):
        raise HTTPException(status_code=404, detail="Regla no encontrada.")
    servicio.cambiar_regla(db, usuario, r, accion, request)
    db.commit()
    flash(request, "ok", {"activar": "Regla activada.", "desactivar": "Regla desactivada.",
                          "eliminar": "Regla eliminada."}[accion])
    return _ir("/ia/reglas")


# ------------------------------------------------------------------ consumo (RF-IA-08)
@router.get("/ia/consumo")
def ver_consumo(request: Request, usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    es_admin = usuario.rol == roles.ADMIN
    filas = consumo.resumen(db, None if es_admin else usuario)
    correos = {u.id: u.correo for u in db.scalars(select(Usuario).where(Usuario.id.in_({f[1] for f in filas})))}
    precio_entrada, precio_salida, configurado = consumo.precios(settings.OPENAI_MODEL)
    ctx = contexto(request, usuario, RUTA, "Consumo de IA", filas=filas, correos=correos,
                   periodo=consumo.periodo_actual(), mio=consumo.gastado(db, usuario.id),
                   todos=consumo.gastado(db) if es_admin else None, limite=settings.IA_LIMITE_MENSUAL_USD,
                   limite_global=settings.IA_LIMITE_GLOBAL_MENSUAL_USD, modelo=settings.OPENAI_MODEL,
                   precio_entrada=precio_entrada, precio_salida=precio_salida, precio_configurado=configurado)
    return templates.TemplateResponse(request, "pantallas/ia_consumo.html", ctx)
