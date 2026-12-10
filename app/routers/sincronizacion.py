"""Pantalla «Sincronización SRI» (RF-SRI-01 a 10): sincronizar ahora, programar, cargar XML y ver la bitácora."""
from datetime import date, datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from starlette.datastructures import UploadFile as ArchivoSubido
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.database import get_db
from app.menu import contexto
from app.models.contribuyente import Contribuyente
from app.models.documento import ESTADOS_SYNC, FRECUENCIAS, TIPOS_SYNC, ProgramacionSync, Sincronizacion
from app.models.usuario import Usuario
from app.modules.sri import programacion, servicio_web, sincronizacion, trabajos
from app.modules.usuarios import contribuyentes as svc_contrib
from app.security import auditoria
from app.security.cifrado import cifrado_disponible
from app.security.csrf import validar_csrf
from app.security.sesion import editor
from app.templating import flash, templates

router = APIRouter(prefix="/sincronizacion-sri")
RUTA = "/sincronizacion-sri"
MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre",
         "Noviembre", "Diciembre"]
MAX_TOTAL_SUBIDA = 200 * 1024 * 1024
MAX_ARCHIVOS_SUBIDA = 5000
MAX_REPORTE = 2 * 1024 * 1024
SIN_CLAVE = ("No se puede sincronizar porque falta la clave de cifrado (ENCRYPTION_KEY). "
             "Pida al administrador que la configure en el archivo .env.")


def _entero(v: str | None) -> int | None:
    v = (v or "").strip()
    return int(v) if v.isdigit() and len(v) < 10 else None


def _fecha(v: str | None) -> date | None:
    try:
        return date.fromisoformat(v.strip()) if v and v.strip() else None
    except ValueError:
        return None


def _volver() -> RedirectResponse:
    return RedirectResponse(RUTA, status_code=303)


def _contribuyente_o404(db: Session, usuario: Usuario, cid: int | None) -> Contribuyente:
    c = svc_contrib.obtener(db, usuario, cid) if cid else None
    if c is None:
        raise HTTPException(status_code=404, detail="Contribuyente no encontrado.")
    return c


def _ids_visibles(db: Session, usuario: Usuario):
    return svc_contrib.visibles(db, usuario).with_only_columns(Contribuyente.id)


def _sync_o404(db: Session, usuario: Usuario, sid: int) -> Sincronizacion:
    s = db.scalar(select(Sincronizacion).where(Sincronizacion.id == sid,
                                               Sincronizacion.contribuyente_id.in_(_ids_visibles(db, usuario))))
    if s is None:
        raise HTTPException(status_code=404, detail="Sincronización no encontrada.")
    return s


@router.get("")
def pantalla(request: Request, usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    ids = _ids_visibles(db, usuario)
    contribuyentes = [c for c in svc_contrib.listar(db, usuario) if c.activo]
    filas = list(db.scalars(select(Sincronizacion).where(Sincronizacion.contribuyente_id.in_(ids))
                            .options(selectinload(Sincronizacion.usuario), selectinload(Sincronizacion.contribuyente))
                            .order_by(Sincronizacion.id.desc()).limit(30)))
    programaciones = list(db.scalars(select(ProgramacionSync).where(ProgramacionSync.contribuyente_id.in_(ids))
                                     .options(selectinload(ProgramacionSync.contribuyente))
                                     .order_by(ProgramacionSync.id.desc())))
    avisos = [s for s in db.scalars(select(Sincronizacion).where(
        Sincronizacion.contribuyente_id.in_(ids), Sincronizacion.estado == "requiere_intervencion",
        Sincronizacion.atendida.is_(False)).options(selectinload(Sincronizacion.contribuyente))
        .order_by(Sincronizacion.id.desc()))]
    hoy = date.today()
    ctx = contexto(request, usuario, RUTA, "Sincronización SRI", contribuyentes=contribuyentes, filas=filas,
                   programaciones=programaciones, avisos=avisos, tipos=TIPOS_SYNC, frecuencias=FRECUENCIAS,
                   estados=ESTADOS_SYNC, meses=MESES, anios=list(range(hoy.year, hoy.year - 7, -1)), hoy=hoy,
                   hay_activas=any(f.estado in ("en_cola", "en_curso") for f in filas),
                   simulado=settings.SRI_PORTAL == "simulado", cifrado_ok=cifrado_disponible(),
                   cred_ok={c.id: svc_contrib.estado_credenciales(c)[0] == "Configuradas" for c in contribuyentes})
    return templates.TemplateResponse(request, "pantallas/sincronizacion.html", ctx)


@router.post("/ejecutar")
def ejecutar(request: Request, contribuyente_id: str = Form(""), tipo: str = Form(""), anio: str = Form(""),
             mes: str = Form(""), desde: str = Form(""), hasta: str = Form(""), frecuencia: str = Form("manual"),
             hora: str = Form("02:00"), asistido: str = Form(""), csrf: str = Form(""), usuario: Usuario = Depends(editor),
             db: Session = Depends(get_db)):
    """RF-SRI-02/03/08: «Sincronizar ahora» con tipo, año, mes y rango; opcionalmente deja la programación periódica."""
    validar_csrf(request, csrf)
    c = _contribuyente_o404(db, usuario, _entero(contribuyente_id))
    if not cifrado_disponible():
        flash(request, "error", SIN_CLAVE)
        return _volver()
    if asistido and _entero(mes) is None:
        flash(request, "error", "Con el navegador visible elija un mes (no todo el año), para no recargar el portal.")
        return _volver()
    if not asistido and svc_contrib.estado_credenciales(c)[0] != "Configuradas":
        flash(request, "error", "Este contribuyente no tiene credenciales del SRI guardadas con consentimiento. "
                                "Regístrelas en Contribuyentes → Editar.")
        return _volver()
    if frecuencia not in FRECUENCIAS:
        frecuencia = "manual"
    try:
        s = sincronizacion.crear_sincronizacion(db, c, usuario.id, tipo, _entero(anio), _entero(mes),
                                                _fecha(desde), _fecha(hasta),
                                                disparador="asistido" if asistido else "manual")
        prog = None
        if frecuencia != "manual":
            prog = programacion.crear(db, c, usuario.id, tipo, frecuencia, hora)
    except (sincronizacion.FiltrosInvalidos, programacion.ProgramacionInvalida) as e:
        db.rollback()
        flash(request, "error", str(e))
        return _volver()
    db.commit()
    trabajos.encolar_portal(s.id)
    flash(request, "ok", ("Se abrirá una ventana del navegador: complete allí lo que se le pida."
                          if asistido else
                          "Sincronización iniciada: se ejecuta en segundo plano y puede seguir usando el sistema.")
          + (f" Programación {FRECUENCIAS[frecuencia].lower()} creada (próxima: {prog.proxima_ejecucion:%d/%m/%Y %H:%M})."
             if prog else ""))
    return _volver()


@router.post("/xml")
async def cargar_xml(request: Request, usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    """Carga manual de XML (uno, varios o un .zip) con sus PDF (RIDE) opcionales. Sirve para probar sin el portal."""
    # El formulario se lee aquí porque el tope por defecto (1000 archivos) es menor que el nuestro.
    form = await request.form(max_files=MAX_ARCHIVOS_SUBIDA + 1)
    validar_csrf(request, str(form.get("csrf", "")))
    c = _contribuyente_o404(db, usuario, _entero(str(form.get("contribuyente_id", ""))))
    if not cifrado_disponible():
        flash(request, "error", SIN_CLAVE)
        return _volver()
    entradas, total = [], 0
    for f in form.getlist("archivos"):
        if not isinstance(f, ArchivoSubido) or not f.filename:
            continue
        datos = await f.read()
        total += len(datos)
        if total > MAX_TOTAL_SUBIDA or len(entradas) >= MAX_ARCHIVOS_SUBIDA:
            flash(request, "error", "Demasiados archivos o tamaño total excedido (máximo 200 MB y 5000 archivos por carga).")
            return _volver()
        entradas.append((f.filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1], datos))
    items, avisos = sincronizacion.expandir_archivos(entradas)
    if not items:
        flash(request, "error", "Seleccione al menos un archivo .xml (o un .zip con XML). "
                                + " ".join(avisos))
        return _volver()
    s = sincronizacion.crear_carga_xml(db, c, usuario.id, len(items))
    db.commit()
    trabajos.encolar_importacion(s.id, items, avisos)
    flash(request, "ok", f"Se recibieron {len(items)} comprobante(s). Se importan en segundo plano: "
                         "el resultado aparece en la bitácora.")
    return _volver()


@router.post("/claves")
async def descargar_por_claves(request: Request, contribuyente_id: str = Form(""), csrf: str = Form(""),
                               claves: str = Form(""), reporte: UploadFile | None = File(default=None),
                               usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    """Descarga del servicio oficial los XML de las claves del reporte TXT del portal (o pegadas). Sin credenciales."""
    validar_csrf(request, csrf)
    c = _contribuyente_o404(db, usuario, _entero(contribuyente_id))
    if not cifrado_disponible():
        flash(request, "error", SIN_CLAVE)
        return _volver()
    datos = await reporte.read(MAX_REPORTE + 1) if reporte is not None and reporte.filename else b""
    if len(datos) > MAX_REPORTE or len(claves) > MAX_REPORTE:
        flash(request, "error", "El reporte es demasiado grande (máximo 2 MB).")
        return _volver()
    lista = servicio_web.extraer_claves(datos + b"\n" + claves.encode("utf-8", errors="ignore"))
    if not lista:
        flash(request, "error", "No se encontró ninguna clave de acceso válida (49 dígitos). Suba el archivo que "
                                "baja «Descargar reporte» en el portal del SRI o pegue las claves.")
        return _volver()
    if len(lista) > sincronizacion.MAX_CLAVES:
        flash(request, "error", f"Demasiadas claves (máximo {sincronizacion.MAX_CLAVES} por carga): divida el periodo.")
        return _volver()
    s = sincronizacion.crear_descarga_claves(db, c, usuario.id, len(lista))
    db.commit()
    trabajos.encolar_claves(s.id, lista)
    flash(request, "ok", f"Se encontraron {len(lista)} clave(s). Los XML se descargan en segundo plano: "
                         "el resultado aparece en la bitácora.")
    return _volver()


@router.post("/{sid}/atender")
def atender(sid: int, request: Request, csrf: str = Form(""), usuario: Usuario = Depends(editor),
            db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    s = _sync_o404(db, usuario, sid)
    s.atendida = True
    db.commit()
    return _volver()


@router.post("/{sid}/reintentar")
def reintentar(sid: int, request: Request, csrf: str = Form(""), usuario: Usuario = Depends(editor),
               db: Session = Depends(get_db)):
    """Repite una sincronización del portal con los mismos filtros (tras resolver captcha, credenciales, etc.)."""
    validar_csrf(request, csrf)
    s = _sync_o404(db, usuario, sid)
    if s.canal != "portal" or s.estado in ("en_cola", "en_curso"):
        flash(request, "info", "Esa sincronización no se puede reintentar.")
        return _volver()
    c = _contribuyente_o404(db, usuario, s.contribuyente_id)
    nueva = sincronizacion.crear_sincronizacion(db, c, usuario.id, s.tipo_documento, None, None, None, None,
                                                disparador="asistido" if s.disparador == "asistido" else "manual",
                                                explicito=(s.fecha_desde, s.fecha_hasta))
    s.atendida = True
    db.commit()
    trabajos.encolar_portal(nueva.id)
    flash(request, "ok", "Se reintenta la sincronización con los mismos filtros.")
    return _volver()


@router.post("/programaciones/{pid}/{accion}")
def cambiar_programacion(pid: int, accion: str, request: Request, csrf: str = Form(""),
                         usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    p = db.scalar(select(ProgramacionSync).where(ProgramacionSync.id == pid,
                                                 ProgramacionSync.contribuyente_id.in_(_ids_visibles(db, usuario))))
    if p is None or accion not in ("pausar", "reanudar"):
        raise HTTPException(status_code=404, detail="Programación no encontrada.")
    if accion == "pausar":
        p.activa, p.pausada_motivo = False, "Pausada por el usuario."
    else:
        otra = db.scalar(select(ProgramacionSync.id).where(
            ProgramacionSync.contribuyente_id == p.contribuyente_id, ProgramacionSync.tipo_documento == p.tipo_documento,
            ProgramacionSync.activa.is_(True), ProgramacionSync.id != p.id))
        if otra:
            flash(request, "error", "Ya hay otra programación activa para este contribuyente y tipo de documento.")
            return _volver()
        p.activa, p.pausada_motivo = True, None
        p.proxima_ejecucion = programacion.calcular_proxima(p.frecuencia, p.hora, p.dia_semana, p.dia_mes,
                                                            datetime.now())
    auditoria.registrar(db, request, usuario, f"programacion_sri.{accion}", "programacion_sri", p.id)
    db.commit()
    flash(request, "ok", "Programación pausada." if accion == "pausar" else "Programación reanudada.")
    return _volver()
