"""Pantalla «Registro manual» (RF-REG): alta, edición, anulación, eliminación, adjuntos y Excel.

Mismos controles que el resto: sesión, rol (el contribuyente solo consulta), CSRF en cada POST y alcance sobre el
contribuyente (lo ajeno responde 404).
"""
from decimal import Decimal

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.datastructures import FormData, UploadFile

from app.config import settings
from app.database import get_db
from app.menu import contexto
from app.models.contribuyente import Contribuyente
from app.models.documento import Documento
from app.models.usuario import Usuario
from app.modules.documentos import servicio as docs
from app.modules.registro import adjuntos, excel, importacion, servicio
from app.modules.registro import validaciones as v
from app.modules.registro.formularios import (CAMPOS_CABECERA, CAMPOS_LINEA, IMPUESTOS, MAX_LINEAS, OPERACIONES,
                                              TIPOS_REGISTRO, DatosInvalidos, ErrorCampo, lineas_con_datos)
from app.modules.usuarios import contribuyentes as svc_contrib
from app.modules.usuarios import parametros
from app.security.cifrado import CifradoNoConfigurado
from app.security.csrf import validar_csrf
from app.security.sesion import editor
from app.templating import flash, templates

router = APIRouter(prefix="/registro-manual")
RUTA = "/registro-manual"
MIME_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FILAS_EN_BLANCO = {"factura": 5, "nota_credito": 3, "retencion": 3}
SIN_CLAVE = ("No se pueden guardar archivos porque falta la clave de cifrado (ENCRYPTION_KEY). "
             "Pida al administrador que la configure en el archivo .env.")


# ------------------------------------------------------------------ utilidades
def _entero(valor: object) -> int | None:
    t = str(valor or "").strip()
    return int(t) if t.isascii() and t.isdigit() and len(t) < 10 else None


def _tipo(valor: str) -> str:
    if valor not in TIPOS_REGISTRO:
        raise HTTPException(status_code=404, detail="Tipo de registro no válido.")
    return valor


def _contribuyente_o404(db: Session, usuario: Usuario, cid: object) -> Contribuyente:
    numero = _entero(cid)
    c = svc_contrib.obtener(db, usuario, numero) if numero else None
    if c is None:
        raise HTTPException(status_code=404, detail="Contribuyente no encontrado.")
    return c


def _documento_o404(db: Session, usuario: Usuario, doc_id: int) -> Documento:
    d = docs.obtener(db, usuario, doc_id)
    if d is None:
        raise HTTPException(status_code=404, detail="Documento no encontrado.")
    return d


def _ir(destino: str) -> RedirectResponse:
    return RedirectResponse(destino, status_code=303)


def _detalle(doc_id: int) -> RedirectResponse:
    return _ir(f"/documentos/{doc_id}")


def _leer_formulario(tipo: str, form: FormData) -> tuple[dict, list[dict]]:
    """(datos de cabecera, líneas) con los mismos nombres de campo que usan la validación y Excel."""
    datos = {campo: str(form.get(campo, "")) for campo in CAMPOS_CABECERA[tipo]}
    datos["factura_id"] = str(form.get("factura_id", ""))
    columnas = {campo: [str(x) for x in form.getlist(f"linea_{campo}")][:MAX_LINEAS + 1]
                for campo in CAMPOS_LINEA[tipo]}
    filas = max((len(x) for x in columnas.values()), default=0)
    lineas = [{campo: (valores[i] if i < len(valores) else "") for campo, valores in columnas.items()}
              for i in range(filas)]
    return datos, lineas_con_datos(lineas)


async def _leer_adjunto(form: FormData) -> tuple[str, bytes] | None:
    archivo = form.get("adjunto")
    if not isinstance(archivo, UploadFile) or not archivo.filename:
        return None
    return archivo.filename, await archivo.read(adjuntos.maximo_bytes() + 1)


def _sin_ceros(valor: Decimal | None) -> str:
    return "" if valor is None else f"{valor.normalize():f}"


def _valores_de(doc: Documento) -> tuple[dict, list[dict]]:
    """Datos de un registro guardado, tal como los muestra el formulario."""
    identificacion, nombre = servicio.contraparte_de(doc)
    periodo = f"{doc.periodo_fiscal[5:]}/{doc.periodo_fiscal[:4]}" if doc.periodo_fiscal else ""
    datos = {"operacion": doc.operacion, "tipo_identificacion": doc.contraparte_tipo_id or "ruc",
             "identificacion": identificacion or "", "nombre": nombre or "", "fecha": doc.fecha_emision.isoformat(),
             "numero": doc.numero, "clave_acceso": doc.clave_acceso or "", "iva": f"{doc.iva:.2f}",
             "total": f"{doc.total:.2f}", "motivo": doc.motivo or "", "periodo_fiscal": periodo,
             "ice": f"{doc.ice:.2f}" if doc.ice else "", "propina": f"{doc.propina:.2f}" if doc.propina else "",
             "emisor_actividad": doc.emisor_actividad or "",
             "factura_id": str(doc.factura_relacionada_id or "")}
    if doc.tipo == "retencion":
        lineas = [{"impuesto": i.impuesto, "codigo": i.codigo_retencion, "porcentaje": _sin_ceros(i.porcentaje_retenido),
                   "base_imponible": f"{i.base_imponible:.2f}", "valor_retenido": f"{i.valor_retenido:.2f}",
                   "sustento_numero": i.doc_sustento_numero,
                   "sustento_fecha": i.doc_sustento_fecha.isoformat() if i.doc_sustento_fecha else ""}
                  for i in doc.items]
    else:
        lineas = [{"descripcion": i.descripcion, "cantidad": _sin_ceros(i.cantidad),
                   "base_imponible": f"{i.base_imponible:.2f}", "tarifa_iva": _sin_ceros(i.iva_porcentaje)}
                  for i in doc.items]
    return datos, lineas


def _pagina(request: Request, db: Session, usuario: Usuario, tipo: str, c: Contribuyente | None, *,
            doc: Documento | None = None, datos: dict | None = None, lineas: list[dict] | None = None,
            errores: list[ErrorCampo] | None = None, status: int = 200):
    lineas = list(lineas or [])
    lineas += [{} for _ in range(max(1 if lineas else 0, FILAS_EN_BLANCO[tipo] - len(lineas)))]
    iva = parametros.iva_predeterminado(db)
    ctx = contexto(
        request, usuario, RUTA, "Registro manual", tipo=tipo, c=c, doc=doc, datos=datos or {}, lineas=lineas,
        errores=errores or [], contribuyentes=[x for x in svc_contrib.listar(db, usuario) if x.activo],
        tipos_registro=TIPOS_REGISTRO, operaciones=OPERACIONES, impuestos=IMPUESTOS,
        tipos_id=v.TIPOS_IDENTIFICACION, permitir_compras=settings.REG_PERMITIR_COMPRAS,
        tarifas=[_sin_ceros(t) for t in sorted(servicio.tarifas_activas(db))],
        tarifa_predeterminada=_sin_ceros(iva.porcentaje) if iva else "",
        facturas=servicio.facturas_de_venta(db, c.id) if c and tipo == "nota_credito" else [],
        recientes=servicio.recientes(db, c.id, tipo) if c and doc is None else [],
        max_adjunto=settings.REG_ADJUNTO_MAX_MB, max_excel=settings.REG_EXCEL_MAX_MB,
        max_filas=settings.REG_EXCEL_MAX_FILAS)
    return templates.TemplateResponse(request, "pantallas/registro_manual.html", ctx, status_code=status)


# ------------------------------------------------------------------ pantalla
@router.get("")
def pantalla(request: Request, tipo: str = "factura", contribuyente: str = "",
             usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    if contribuyente:
        c = _contribuyente_o404(db, usuario, contribuyente)
    else:
        c = next((x for x in svc_contrib.listar(db, usuario) if x.activo), None)
    return _pagina(request, db, usuario, tipo if tipo in TIPOS_REGISTRO else "factura", c)


def _guardar(db: Session, usuario: Usuario, c: Contribuyente, tipo: str, datos: dict, lineas: list[dict],
             doc: Documento | None, adjunto: tuple[str, bytes] | None, request: Request) -> tuple[Documento, str | None]:
    """Crea o edita (con su adjunto) y confirma. Si algo falla no queda nada. Devuelve (documento, adjunto viejo)."""
    comprobante = servicio.leer_datos(db, tipo, datos, lineas)
    if adjunto:
        adjuntos.validar(*adjunto)          # antes de guardar nada
    factura = None
    if tipo == "nota_credito":
        factura = docs.obtener(db, usuario, _entero(datos.get("factura_id")) or 0)
    if doc is None:
        doc = servicio.crear(db, usuario, c, comprobante, via="formulario", factura=factura, request=request)
    else:
        servicio.editar(db, usuario, doc, comprobante, factura=factura, request=request)
    viejo = servicio.adjuntar(db, usuario, doc, *adjunto, request=request) if adjunto else None
    nuevo = doc.adjunto_archivo if adjunto else None
    try:
        db.commit()
    except Exception:
        adjuntos.borrar(nuevo)
        raise
    return doc, viejo


async def _procesar_formulario(request: Request, db: Session, usuario: Usuario, tipo: str, c: Contribuyente,
                               form: FormData, doc: Documento | None):
    datos, lineas = _leer_formulario(tipo, form)
    adjunto = await _leer_adjunto(form)
    try:
        guardado, viejo = _guardar(db, usuario, c, tipo, datos, lineas, doc, adjunto, request)
    except DatosInvalidos as e:
        errores = e.errores
    except (adjuntos.AdjuntoInvalido, servicio.NoEditable) as e:
        errores = [ErrorCampo("adjunto" if isinstance(e, adjuntos.AdjuntoInvalido) else "registro", str(e))]
    except CifradoNoConfigurado:
        errores = [ErrorCampo("adjunto", SIN_CLAVE)]
    except IntegrityError:
        errores = [ErrorCampo("clave_acceso", "Ese comprobante ya está registrado.")]
    else:
        adjuntos.borrar(viejo)
        flash(request, "ok", f"{TIPOS_REGISTRO[tipo]} {guardado.numero} guardada.")
        return _detalle(guardado.id)
    db.rollback()
    db.refresh(usuario)
    db.refresh(c)
    if doc is not None:
        db.refresh(doc)
    return _pagina(request, db, usuario, tipo, c, doc=doc, datos=datos, lineas=lineas, errores=errores, status=400)


@router.post("")
async def crear(request: Request, usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    form = await request.form()
    validar_csrf(request, form.get("csrf"))
    tipo = _tipo(str(form.get("tipo", "")))
    c = _contribuyente_o404(db, usuario, form.get("contribuyente_id"))
    return await _procesar_formulario(request, db, usuario, tipo, c, form, None)


# ------------------------------------------------------------------ editar, anular, eliminar y adjuntar
@router.get("/{doc_id:int}/editar")
def editar_formulario(doc_id: int, request: Request, usuario: Usuario = Depends(editor),
                      db: Session = Depends(get_db)):
    d = _documento_o404(db, usuario, doc_id)
    try:
        servicio.exigir_editable(db, d)
    except servicio.NoEditable as e:
        flash(request, "error", str(e))
        return _detalle(d.id)
    datos, lineas = _valores_de(d)
    return _pagina(request, db, usuario, d.tipo, d.contribuyente, doc=d, datos=datos, lineas=lineas)


@router.post("/{doc_id:int}/editar")
async def editar(doc_id: int, request: Request, usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    form = await request.form()
    validar_csrf(request, form.get("csrf"))
    d = _documento_o404(db, usuario, doc_id)
    try:
        servicio.exigir_editable(db, d)
    except servicio.NoEditable as e:
        flash(request, "error", str(e))
        return _detalle(d.id)
    return await _procesar_formulario(request, db, usuario, d.tipo, d.contribuyente, form, d)


def _accion(request: Request, db: Session, doc_id: int, funcion, mensaje_ok: str,
            destino: str) -> RedirectResponse:
    """Ejecuta una acción sobre un registro; si no está permitida, avisa y no cambia nada."""
    try:
        funcion()
        db.commit()
    except (servicio.NoEditable, docs.OperacionNoPermitida, DatosInvalidos) as e:
        db.rollback()
        mensaje = " ".join(x.mensaje for x in e.errores) if isinstance(e, DatosInvalidos) else str(e)
        flash(request, "error", mensaje)
    else:
        flash(request, "ok", mensaje_ok)
        return _ir(destino)
    return _detalle(doc_id)


@router.post("/{doc_id:int}/anular")
def anular(doc_id: int, request: Request, motivo: str = Form(""), csrf: str = Form(""),
           usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    d = _documento_o404(db, usuario, doc_id)
    return _accion(request, db, doc_id, lambda: servicio.anular(db, usuario, d, motivo, request),
                   "Registro anulado: se conserva, pero ya no cuenta en los totales.", f"/documentos/{d.id}")


@router.post("/{doc_id:int}/eliminar")
def eliminar(doc_id: int, request: Request, csrf: str = Form(""), usuario: Usuario = Depends(editor),
             db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    d = _documento_o404(db, usuario, doc_id)
    return _accion(request, db, doc_id, lambda: servicio.eliminar(db, usuario, d, request),
                   "Registro eliminado (se conserva en la base para auditoría).",
                   f"{RUTA}?tipo={d.tipo}&contribuyente={d.contribuyente_id}")


@router.post("/{doc_id:int}/adjunto")
async def adjuntar(doc_id: int, request: Request, usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    form = await request.form()
    validar_csrf(request, form.get("csrf"))
    d = _documento_o404(db, usuario, doc_id)
    adjunto = await _leer_adjunto(form)
    if adjunto is None:
        flash(request, "error", "Seleccione un archivo PDF o una imagen.")
        return _detalle(d.id)
    try:
        viejo = servicio.adjuntar(db, usuario, d, *adjunto, request=request)
        db.commit()
    except (adjuntos.AdjuntoInvalido, servicio.NoEditable) as e:
        db.rollback()
        flash(request, "error", str(e))
    except CifradoNoConfigurado:
        db.rollback()
        flash(request, "error", SIN_CLAVE)
    else:
        adjuntos.borrar(viejo)
        flash(request, "ok", "Archivo de respaldo guardado (cifrado).")
    return _detalle(doc_id)


# ------------------------------------------------------------------ Excel
@router.get("/plantilla/{tipo}")
def plantilla(tipo: str, usuario: Usuario = Depends(editor)):
    tipo = _tipo(tipo)
    return Response(excel.generar_plantilla(tipo), media_type=MIME_XLSX, headers={
        "Content-Disposition": f'attachment; filename="plantilla_{tipo}.xlsx"', "X-Content-Type-Options": "nosniff"})


def _informe(request: Request, usuario: Usuario, informe: importacion.Informe, c: Contribuyente, confirmado: bool):
    ctx = contexto(request, usuario, RUTA, "Resumen de la importación" if confirmado else "Revisar importación",
                   informe=informe, c=c, confirmado=confirmado, tipos_registro=TIPOS_REGISTRO)
    return templates.TemplateResponse(request, "pantallas/registro_importacion.html", ctx)


@router.post("/importar")
async def revisar_excel(request: Request, usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    """Paso 1: subir y ver qué filas son válidas. No se guarda ningún documento."""
    form = await request.form()
    validar_csrf(request, form.get("csrf"))
    tipo = _tipo(str(form.get("tipo", "")))
    c = _contribuyente_o404(db, usuario, form.get("contribuyente_id"))
    volver = _ir(f"{RUTA}?tipo={tipo}&contribuyente={c.id}")
    archivo = form.get("archivo")
    if not c.activo or not isinstance(archivo, UploadFile) or not archivo.filename:
        flash(request, "error", "El contribuyente está inactivo." if not c.activo else "Seleccione un archivo .xlsx.")
        return volver
    contenido = await archivo.read(excel.maximo_bytes() + 1)
    try:
        informe = importacion.revisar(db, usuario, c, tipo, archivo.filename, contenido)
    except (excel.ExcelInvalido, CifradoNoConfigurado) as e:
        db.rollback()
        flash(request, "error", SIN_CLAVE if isinstance(e, CifradoNoConfigurado) else str(e))
        return volver
    return _informe(request, usuario, informe, c, confirmado=False)


@router.post("/importar/confirmar")
def confirmar_excel(request: Request, token: str = Form(""), csrf: str = Form(""),
                    usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    """Paso 2: importar lo que se mostró como válido."""
    validar_csrf(request, csrf)
    try:
        pendiente = importacion.pendiente(db, usuario, token)
        c = _contribuyente_o404(db, usuario, pendiente.contribuyente_id)
        informe = importacion.confirmar(db, usuario, c, pendiente, request)
    except (importacion.ImportacionNoDisponible, excel.ExcelInvalido) as e:
        db.rollback()
        flash(request, "error", str(e))
        return _ir(RUTA)
    except (CifradoNoConfigurado, IntegrityError) as e:
        db.rollback()
        flash(request, "error", SIN_CLAVE if isinstance(e, CifradoNoConfigurado)
              else "Alguien registró a la vez uno de esos comprobantes: vuelva a confirmar.")
        return _ir(RUTA)
    return _informe(request, usuario, informe, c, confirmado=True)
