"""Pantalla «Facturas escaneadas» (RF-OCR): carga, revisión junto a la imagen, validación y reproceso.

Mismos controles que el resto: sesión, rol (el contribuyente de solo consulta no entra), CSRF en cada POST y alcance
sobre el contribuyente (lo ajeno responde 404). La imagen original solo se entrega desde aquí, descifrada al vuelo.
"""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.datastructures import FormData, UploadFile

from app.config import settings
from app.database import get_db
from app.menu import contexto
from app.models.documento import ESTADOS, ORIGENES
from app.models.escaneo import EDITABLES, ESTADOS_ESCANEO, MOTORES, Escaneo
from app.models.parametros import Categoria
from app.models.usuario import Usuario
from app.modules.ia import cola as cola_ia
from app.modules.documentos import servicio as docs
from app.modules.ia import servicio as ia
from app.modules.ocr import cola, datos, extraccion, lectura, limites, revision, servicio, tesseract
from app.modules.registro import adjuntos
from app.modules.registro.formularios import OPERACIONES, DatosInvalidos, ErrorCampo
from app.modules.usuarios import contribuyentes as svc_contrib
from app.security import archivos
from app.security.cifrado import CifradoNoConfigurado
from app.security.csrf import validar_csrf
from app.security.sesion import editor
from app.templating import flash, templates

router = APIRouter(prefix="/facturas-escaneadas")
RUTA = "/facturas-escaneadas"
LADO_VISTA = 1600
FILAS_EN_BLANCO = 2
CABECERAS_ARCHIVO = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
                     "Content-Security-Policy": "default-src 'none'; sandbox"}


def _entero(valor: object) -> int | None:
    t = str(valor or "").strip()
    return int(t) if t.isascii() and t.isdigit() and len(t) < 10 else None


def _ir(destino: str) -> RedirectResponse:
    return RedirectResponse(destino, status_code=303)


def _o404(db: Session, usuario: Usuario, escaneo_id: int) -> Escaneo:
    e = servicio.obtener(db, usuario, escaneo_id)
    if e is None:
        raise HTTPException(status_code=404, detail="Escaneo no encontrado.")
    return e


def _opciones_de_lectura() -> dict:
    return {"motor": settings.OCR_MOTOR, "puede_vision": settings.OCR_MOTOR != "local",
            "hay_tesseract": tesseract.ejecutable() is not None, "detalle_por_defecto": settings.OCR_DETALLE}


# ------------------------------------------------------------------ listado y carga (RF-OCR-01)
@router.get("")
def pantalla(request: Request, estado: str = "", contribuyente: str = "", usuario: Usuario = Depends(editor),
             db: Session = Depends(get_db)):
    cid = _entero(contribuyente)
    escaneos = servicio.listar(db, usuario, estado=estado, contribuyente_id=cid)
    dia_llamadas, dia_costo = limites.consumo_del_dia(db)
    ctx = contexto(request, usuario, RUTA, "Facturas escaneadas", escaneos=escaneos,
                   lecturas={e.id: servicio.datos_de(e) for e in escaneos},
                   contribuyentes=[c for c in svc_contrib.listar(db, usuario) if c.activo], estado=estado,
                   contribuyente_id=cid, estados=ESTADOS_ESCANEO, motores=MOTORES,
                   en_marcha=servicio.en_marcha(escaneos), max_mb=settings.OCR_MAX_MB,
                   max_archivos=settings.OCR_MAX_ARCHIVOS_LOTE, max_paginas=settings.OCR_MAX_PAGINAS,
                   dia_llamadas=dia_llamadas, dia_costo=dia_costo, max_llamadas_dia=settings.OCR_MAX_LLAMADAS_DIA,
                   limite_dia=settings.OCR_LIMITE_DIARIO_USD, **_opciones_de_lectura())
    return templates.TemplateResponse(request, "pantallas/escaneadas.html", ctx)


def _demasiado_grande(request: Request) -> bool:
    """Corta antes de recibir un cuerpo desmedido (cada archivo se vuelve a medir después)."""
    declarado = request.headers.get("content-length")
    if declarado is None:                     # envío por partes: cada archivo se mide al leerlo
        return False
    largo = _entero(declarado)
    return largo is None or largo > (settings.OCR_MAX_MB * settings.OCR_MAX_ARCHIVOS_LOTE + 1) * 1024 * 1024


async def _leer_subidos(form: FormData) -> list[tuple[str, bytes]]:
    maximo = int(settings.OCR_MAX_MB * 1024 * 1024)
    elegidos = [f for f in form.getlist("archivos") if isinstance(f, UploadFile) and f.filename]
    if len(elegidos) > settings.OCR_MAX_ARCHIVOS_LOTE:
        return [(f.filename, b"") for f in elegidos]      # se rechaza por cantidad, sin leerlos
    return [(f.filename, await f.read(maximo + 1)) for f in elegidos]


@router.post("")
async def cargar(request: Request, usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    if _demasiado_grande(request):
        flash(request, "error", f"La carga es demasiado grande: máximo {settings.OCR_MAX_ARCHIVOS_LOTE} archivos de "
                                f"{settings.OCR_MAX_MB:g} MB cada uno.")
        return _ir(RUTA)
    form = await request.form(max_files=settings.OCR_MAX_ARCHIVOS_LOTE * 3, max_fields=20)
    validar_csrf(request, form.get("csrf"))
    cid = _entero(form.get("contribuyente_id"))
    c = svc_contrib.obtener(db, usuario, cid) if cid else None
    if c is None:
        raise HTTPException(status_code=404, detail="Contribuyente no encontrado.")
    subidos = await _leer_subidos(form)
    creados = []
    try:
        creados = servicio.cargar(db, usuario, c, subidos, autorizo_ia=form.get("autorizo_ia") == "on",
                                  request=request)
        db.commit()
    except (servicio.AccionNoPermitida, CifradoNoConfigurado) as e:
        db.rollback()
        flash(request, "error", str(e) if isinstance(e, servicio.AccionNoPermitida) else
              "No se pueden guardar archivos porque falta la clave de cifrado (ENCRYPTION_KEY).")
        return _ir(RUTA)
    except Exception:
        servicio.borrar_archivos(creados)
        raise
    en_cola = [e.id for e in creados if e.estado == "en_cola"]
    otros = len(creados) - len(en_cola)
    flash(request, "ok" if en_cola else "error",
          f"{len(en_cola)} archivo(s) en lectura." + (f" {otros} no se procesaron: vea el motivo." if otros else ""))
    cola.lanzar(en_cola, usuario.id)
    return _ir(f"{RUTA}/{creados[0].id}" if len(creados) == 1 else RUTA)


# ------------------------------------------------------------------ revisión (RF-OCR-03)
def _clasificacion(db: Session, e: Escaneo) -> dict:
    """RF-OCR-07: qué pasó con el documento ya validado."""
    doc = e.documento
    if doc is None:
        return {"doc": None}
    clas, entrada = ia.clasificacion_de(db, doc.id), ia.en_cola(db, doc.id)
    categoria = db.get(Categoria, doc.categoria_id) if doc.categoria_id else None
    return {"doc": doc, "clas": clas, "entrada_ia": entrada, "categoria": categoria, "estados_documento": ESTADOS, "origenes": ORIGENES,
            "clasificando": entrada is not None and (entrada.estado == "en_proceso" or (
                entrada.estado == "pendiente" and not entrada.codigo_error)),
            "clasificable": ia.clase_de_documento(doc) is not None}


def _pagina(request: Request, db: Session, usuario: Usuario, e: Escaneo, *, errores: list[ErrorCampo] | None = None,
            status: int = 200):
    lectura_actual = servicio.datos_de(e)
    editable = e.estado in EDITABLES
    alertas, avisos_campo, previo, explicacion = list(errores or []), [], None, ""
    if editable:
        resultado = revision.revisar(db, e.contribuyente, lectura_actual, e.operacion)
        alertas = alertas or resultado.errores
        avisos_campo = resultado.avisos
        previo, explicacion = revision.duplicado(db, e.contribuyente_id, lectura_actual)
    elif e.estado == "duplicado":
        previo = e.duplicado_de
    items = lectura_actual["items"]
    filas = items + [{} for _ in range(FILAS_EN_BLANCO if len(items) else 3)] if editable else items
    confianzas = servicio.confianzas_de(e)
    clasificacion = _clasificacion(db, e)
    ctx = contexto(
        request, usuario, RUTA, f"Escaneo N.º {e.id}", e=e, d=lectura_actual, filas=filas, editable=editable,
        campos=datos.CAMPOS, operaciones=OPERACIONES, estados=ESTADOS_ESCANEO, motores=MOTORES,
        confianzas=confianzas, umbral=settings.IA_UMBRAL_CONFIANZA, avisos=servicio.avisos_de(e),
        errores=alertas, errores_por_campo={x.campo: x.mensaje for x in alertas if x.linea is None},
        avisos_por_campo={x.campo: x.mensaje for x in avisos_campo if x.linea is None},
        avisos_de_lineas=[x for x in avisos_campo if x.linea is not None], previo=previo, explicacion=explicacion,
        puede_reprocesar=e.estado in servicio.REPROCESABLES and bool(e.archivo),
        puede_descartar=e.estado in servicio.DESCARTABLES, puede_anular=servicio.puede_anularse(e),
        en_marcha=servicio.en_marcha([e]) or clasificacion.get("clasificando", False),
        versiones=servicio.versiones(db, e.id), **clasificacion, **_opciones_de_lectura())
    return templates.TemplateResponse(request, "pantallas/escaneada_revision.html", ctx, status_code=status)


@router.get("/{escaneo_id:int}")
def revisar(escaneo_id: int, request: Request, usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    return _pagina(request, db, usuario, _o404(db, usuario, escaneo_id))


def _datos_del_formulario(form: FormData) -> dict:
    leidos = {campo: str(form.get(campo, "")) for campo in datos.CAMPOS}
    columnas = {c: [str(x) for x in form.getlist(f"linea_{c}")][:datos.MAX_ITEMS + 10] for c in datos.CAMPOS_ITEM}
    filas = max((len(x) for x in columnas.values()), default=0)
    leidos["items"] = [{c: (valores[i] if i < len(valores) else "") for c, valores in columnas.items()}
                       for i in range(filas)]
    return datos.normalizar(leidos)


@router.post("/{escaneo_id:int}/guardar")
async def guardar(escaneo_id: int, request: Request, usuario: Usuario = Depends(editor),
                  db: Session = Depends(get_db)):
    """«Guardar» conserva las correcciones; «Validar y registrar» además crea el documento y lo envía a clasificar."""
    form = await request.form()
    validar_csrf(request, form.get("csrf"))
    e = _o404(db, usuario, escaneo_id)
    volver = _ir(f"{RUTA}/{e.id}")
    try:
        cambio = servicio.guardar(db, usuario, e, _datos_del_formulario(form), str(form.get("operacion", "")),
                                  request)
        db.commit()
    except servicio.AccionNoPermitida as error:
        db.rollback()
        flash(request, "error", str(error))
        return volver
    if form.get("accion") != "validar":
        flash(request, "ok", "Correcciones guardadas." if cambio else "No había cambios.")
        return volver
    try:
        validado = servicio.validar(db, usuario, e, request)
        db.commit()
    except (DatosInvalidos, servicio.Duplicado, servicio.AccionNoPermitida, IntegrityError) as error:
        db.rollback()
        db.refresh(usuario)
        e = _o404(db, usuario, escaneo_id)
        if isinstance(error, DatosInvalidos):
            errores = error.errores
        elif isinstance(error, IntegrityError):
            errores = [ErrorCampo("clave_acceso", "Ese comprobante ya está registrado.")]
        else:
            errores = [ErrorCampo("registro", str(error))]
        return _pagina(request, db, usuario, e, errores=errores, status=400)
    flash(request, "ok", f"Factura {validado.documento.numero} validada y registrada con origen «Escaneado».")
    if validado.en_cola_ia:
        cola_ia.lanzar([validado.en_cola_ia])                       # RF-OCR-07
    return volver


def _accion(request: Request, db: Session, escaneo_id: int, funcion, mensaje: str) -> RedirectResponse:
    try:
        funcion()
        db.commit()
    except servicio.AccionNoPermitida as e:
        db.rollback()
        flash(request, "error", str(e))
    else:
        flash(request, "ok", mensaje)
    return _ir(f"{RUTA}/{escaneo_id}")


@router.post("/{escaneo_id:int}/descartar")
def descartar(escaneo_id: int, request: Request, csrf: str = Form(""), usuario: Usuario = Depends(editor),
              db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    e = _o404(db, usuario, escaneo_id)
    return _accion(request, db, e.id, lambda: servicio.descartar(db, usuario, e, request),
                   "Escaneo descartado (se conserva para auditoría).")


@router.post("/{escaneo_id:int}/duplicado")
def duplicado(escaneo_id: int, request: Request, csrf: str = Form(""), usuario: Usuario = Depends(editor),
              db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    e = _o404(db, usuario, escaneo_id)
    return _accion(request, db, e.id, lambda: servicio.marcar_duplicado(db, usuario, e, request),
                   "Marcado como duplicado: no se creó ningún documento.")


@router.post("/{escaneo_id:int}/reprocesar")
def reprocesar(escaneo_id: int, request: Request, csrf: str = Form(""), autorizo_ia: str = Form(""),
               usar_vision: str = Form(""), detalle: str = Form(""), omitir_calidad: str = Form(""),
               usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    e = _o404(db, usuario, escaneo_id)
    try:
        servicio.preparar_reproceso(db, usuario, e, autorizo_ia=autorizo_ia == "on", request=request)
        db.commit()
    except servicio.AccionNoPermitida as error:
        db.rollback()
        flash(request, "error", str(error))
        return _ir(f"{RUTA}/{e.id}")
    flash(request, "ok", "Se está leyendo de nuevo. La lectura anterior se conserva en el historial.")
    cola.lanzar([e.id], usuario.id, extraccion.Opciones(
        forzar_vision=usar_vision == "on", detalle=detalle if detalle in ("low", "high") else "",
        omitir_calidad=omitir_calidad == "on"))
    return _ir(f"{RUTA}/{e.id}")


@router.post("/{escaneo_id:int}/anular")
def anular(escaneo_id: int, request: Request, csrf: str = Form(""), motivo: str = Form(""), volver: str = Form(""),
           usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    e = _o404(db, usuario, escaneo_id)
    destino = f"/documentos/{e.documento_id}" if volver == "documento" and e.documento_id else f"{RUTA}/{e.id}"
    try:
        servicio.anular(db, usuario, e, motivo, request)
        db.commit()
    except (servicio.AccionNoPermitida, docs.OperacionNoPermitida, DatosInvalidos) as error:
        db.rollback()
        flash(request, "error", " ".join(x.mensaje for x in error.errores)
              if isinstance(error, DatosInvalidos) else str(error))
    else:
        flash(request, "ok", "Documento anulado: se conserva, pero ya no cuenta. Para registrar bien la factura, "
                             "vuelva a subir el archivo.")
    return _ir(destino)


# ------------------------------------------------------------------ archivo original (solo con permiso)
def _contenido(e: Escaneo) -> bytes:
    if not e.archivo:
        raise HTTPException(status_code=404, detail="Este escaneo no tiene archivo.")
    try:
        return archivos.leer_descifrado(e.archivo)
    except (CifradoNoConfigurado, OSError, ValueError):
        raise HTTPException(status_code=500, detail="No se pudo leer el archivo (clave de cifrado incorrecta o "
                                                    "archivo ausente).") from None


@router.get("/{escaneo_id:int}/pagina/{numero:int}")
def pagina(escaneo_id: int, numero: int, usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    """Vista de una página como imagen generada aquí: el navegador nunca interpreta el archivo subido."""
    e = _o404(db, usuario, escaneo_id)
    contenido = _contenido(e)
    try:
        if not 1 <= numero <= max(1, e.paginas):
            raise lectura.ArchivoIlegible("Esa página no existe.")
        imagen = lectura.imagenes(e.tipo, contenido, LADO_VISTA, solo=numero - 1)[0]
    except lectura.ArchivoIlegible as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    return Response(lectura.a_jpeg(imagen), media_type="image/jpeg", headers=CABECERAS_ARCHIVO)


@router.get("/{escaneo_id:int}/original")
def original(escaneo_id: int, usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    e = _o404(db, usuario, escaneo_id)
    return Response(_contenido(e), media_type=adjuntos.MIME.get(e.tipo, "application/octet-stream"), headers={
        **CABECERAS_ARCHIVO, "Content-Disposition": f'attachment; filename="escaneo_{e.id}.{e.tipo}"'})
