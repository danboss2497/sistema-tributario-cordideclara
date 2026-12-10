"""RF-USR-02, RF-USR-03, RF-SEG-03 y RF-SEG-06: contribuyentes, credenciales del SRI y derechos del titular."""
import json

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.menu import contexto
from app.models.contribuyente import Contribuyente
from app.models.usuario import Usuario, ahora
from app.modules.usuarios import consentimiento as texto_consent
from app.modules.usuarios import contribuyentes as svc
from app.modules.usuarios import titular
from app.security import auditoria
from app.security.cifrado import cifrado_disponible
from app.security.csrf import validar_csrf
from app.security.sesion import editor, usuario_actual
from app.templating import flash, templates

router = APIRouter(prefix="/contribuyentes")
RUTA = "/contribuyentes"
SIN_CLAVE = ("No se puede guardar información secreta porque falta la clave de cifrado "
             "(ENCRYPTION_KEY). Pida al administrador que la configure en el archivo .env.")


def _o404(db: Session, usuario: Usuario, cid: int) -> Contribuyente:
    c = svc.obtener(db, usuario, cid)  # filtra por dueño/rol: otro usuario recibe 404, no 403
    if c is None:
        raise HTTPException(status_code=404, detail="Contribuyente no encontrado.")
    return c


def _volver(cid: int) -> RedirectResponse:
    return RedirectResponse(f"{RUTA}/{cid}/editar", status_code=303)


def _form(request, usuario, *, c=None, valores=None, errores=None, status=200):
    ctx = contexto(request, usuario, RUTA, "Editar contribuyente" if c else "Nuevo contribuyente",
                   c=c, errores=errores or {}, valores=valores or {}, tipos=svc.TIPOS,
                   estado=svc.estado_credenciales(c) if c else None,
                   consentimiento=texto_consent.TEXTO, version=texto_consent.VERSION,
                   cons_activo=svc.consentimiento_activo(c) if c else None,
                   cifrado_ok=cifrado_disponible())
    return templates.TemplateResponse(request, "pantallas/contribuyente_form.html", ctx, status_code=status)


@router.get("")
def lista(request: Request, usuario: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    filas = [(c, svc.estado_credenciales(c)) for c in svc.listar(db, usuario)]
    return templates.TemplateResponse(request, "pantallas/contribuyentes.html",
                                      contexto(request, usuario, RUTA, "Contribuyentes", filas=filas, tipos=svc.TIPOS))


@router.get("/nuevo")
def nuevo(request: Request, usuario: Usuario = Depends(editor)):
    return _form(request, usuario, valores={"tipo": "natural", "activo": True})


def _leer(identificacion, nombre, tipo, correo_titular, activo):
    d = svc.validar(identificacion, nombre, tipo, correo_titular, activo == "on")
    valores = {"identificacion": identificacion, "nombre": nombre, "tipo": tipo,
               "correo_titular": correo_titular, "activo": activo == "on"}
    return d, valores


@router.post("")
def crear(request: Request, identificacion: str = Form(""), nombre: str = Form(""), tipo: str = Form(""),
          correo_titular: str = Form(""), activo: str = Form(""), csrf: str = Form(""),
          usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    d, valores = _leer(identificacion, nombre, tipo, correo_titular, activo)
    if not d.errores and svc.identificacion_repetida(db, usuario.id, d.identificacion):
        d.errores["identificacion"] = "Ya registró un contribuyente con esta cédula o RUC."
    if d.errores:
        return _form(request, usuario, valores=valores, errores=d.errores, status=400)
    c = Contribuyente(usuario_id=usuario.id, identificacion=d.identificacion, nombre=d.nombre, tipo=d.tipo,
                      correo_titular=d.correo_titular, activo=d.activo)
    db.add(c)
    db.flush()
    auditoria.registrar(db, request, usuario, "contribuyente.crear", "contribuyente", c.id, f"Tipo: {c.tipo}")
    db.commit()
    flash(request, "ok", "Contribuyente registrado. Ahora puede registrar el consentimiento y las credenciales del SRI.")
    return _volver(c.id)


@router.get("/{cid}/editar")
def editar_form(cid: int, request: Request, usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    c = _o404(db, usuario, cid)
    return _form(request, usuario, c=c, valores={"identificacion": c.identificacion, "nombre": c.nombre, "tipo": c.tipo,
                                                 "correo_titular": c.correo_titular or "", "activo": c.activo})


@router.post("/{cid}")
def actualizar(cid: int, request: Request, identificacion: str = Form(""), nombre: str = Form(""),
               tipo: str = Form(""), correo_titular: str = Form(""), activo: str = Form(""), csrf: str = Form(""),
               usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    c = _o404(db, usuario, cid)
    d, valores = _leer(identificacion, nombre, tipo, correo_titular, activo)
    if not d.errores and svc.identificacion_repetida(db, c.usuario_id, d.identificacion, excluir_id=c.id):
        d.errores["identificacion"] = "Ya registró un contribuyente con esta cédula o RUC."
    if d.errores:
        return _form(request, usuario, c=c, valores=valores, errores=d.errores, status=400)
    c.identificacion, c.nombre, c.tipo = d.identificacion, d.nombre, d.tipo
    c.correo_titular, c.activo = d.correo_titular, d.activo
    auditoria.registrar(db, request, usuario, "contribuyente.modificar", "contribuyente", c.id)
    db.commit()
    flash(request, "ok", "Cambios guardados.")
    return _volver(c.id)


@router.post("/{cid}/eliminar")
def eliminar(cid: int, request: Request, csrf: str = Form(""), usuario: Usuario = Depends(editor),
             db: Session = Depends(get_db)):
    """Borrado lógico (RN-07): el registro se conserva marcado; las credenciales sí se borran."""
    validar_csrf(request, csrf)
    c = _o404(db, usuario, cid)
    svc.revocar_consentimiento(db, c)
    svc.eliminar_credenciales(db, c)
    c.eliminado_en, c.eliminado_por = ahora(), usuario.id
    auditoria.registrar(db, request, usuario, "contribuyente.eliminar", "contribuyente", c.id, "Borrado lógico")
    db.commit()
    flash(request, "ok", "Contribuyente eliminado (se conserva en la bitácora; sus credenciales fueron borradas).")
    return RedirectResponse(RUTA, status_code=303)


# --------------------------------------------------------------- RF-USR-03 / RF-SEG-03
@router.post("/{cid}/credenciales")
def guardar_credenciales(cid: int, request: Request, acepta_consentimiento: str = Form(""),
                         usuario_sri: str = Form(""), clave_sri: str = Form(""), csrf: str = Form(""),
                         usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    c = _o404(db, usuario, cid)
    if not cifrado_disponible():
        flash(request, "error", SIN_CLAVE)
        return _volver(c.id)
    usuario_sri, clave_sri = usuario_sri.strip(), clave_sri  # la clave no se recorta: puede llevar espacios
    quiere_cred = bool(usuario_sri or clave_sri)
    activo = svc.consentimiento_activo(c)
    tiene_consent = activo is not None
    renueva = tiene_consent and activo.version_texto != texto_consent.VERSION     # el texto cambió
    marca = acepta_consentimiento == "on"

    if quiere_cred:
        errores = svc.validar_credenciales(usuario_sri, clave_sri)
        if errores:
            flash(request, "error", " ".join(errores.values()))
            return _volver(c.id)
        if not (tiene_consent or marca):
            flash(request, "error", "Para guardar credenciales del SRI debe marcar el consentimiento explícito del titular.")
            return _volver(c.id)
    elif not marca:
        flash(request, "error", "No hay nada que guardar: marque el consentimiento o escriba las credenciales.")
        return _volver(c.id)

    if (not tiene_consent or renueva) and marca:
        cons = svc.registrar_consentimiento(db, c, usuario)
        auditoria.registrar(db, request, usuario, "consentimiento.registrar", "contribuyente", c.id,
                            f"Texto versión {cons.version_texto}")
    if quiere_cred:
        svc.guardar_credenciales(db, c, usuario_sri, clave_sri)
        auditoria.registrar(db, request, usuario, "credenciales_sri.guardar", "contribuyente", c.id,
                            "Credenciales del SRI guardadas cifradas")
    db.commit()
    flash(request, "ok", "Credenciales del SRI guardadas de forma cifrada." if quiere_cred
          else "Consentimiento registrado.")
    return _volver(c.id)


@router.post("/{cid}/credenciales/eliminar")
def borrar_credenciales(cid: int, request: Request, csrf: str = Form(""), usuario: Usuario = Depends(editor),
                        db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    c = _o404(db, usuario, cid)
    if svc.eliminar_credenciales(db, c):
        auditoria.registrar(db, request, usuario, "credenciales_sri.eliminar", "contribuyente", c.id)
        flash(request, "ok", "Credenciales del SRI eliminadas.")
    else:
        flash(request, "info", "Este contribuyente no tenía credenciales guardadas.")
    db.commit()
    return _volver(c.id)


@router.post("/{cid}/consentimiento/revocar")
def revocar(cid: int, request: Request, csrf: str = Form(""), usuario: Usuario = Depends(editor),
            db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    c = _o404(db, usuario, cid)
    if svc.revocar_consentimiento(db, c):
        auditoria.registrar(db, request, usuario, "consentimiento.revocar", "contribuyente", c.id,
                            "Consentimiento revocado y credenciales eliminadas")
        flash(request, "ok", "Consentimiento revocado y credenciales del SRI eliminadas.")
    else:
        flash(request, "info", "No había un consentimiento vigente.")
    db.commit()
    return _volver(c.id)


# --------------------------------------------------------------- RF-SEG-06: derechos del titular
@router.get("/{cid}/exportar")
def exportar(cid: int, request: Request, usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    c = _o404(db, usuario, cid)
    auditoria.registrar(db, request, usuario, "titular.exportar", "contribuyente", c.id, "Exportación de datos")
    db.commit()
    cuerpo = json.dumps(titular.exportar(c, db), ensure_ascii=False, indent=2)
    return Response(cuerpo, media_type="application/json; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="titular_{c.id}.json"'})


@router.post("/{cid}/eliminar-datos")
def eliminar_datos(cid: int, request: Request, confirmar: str = Form(""), csrf: str = Form(""),
                   usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    c = _o404(db, usuario, cid)
    if confirmar.strip() != "ELIMINAR":
        flash(request, "error", "Para eliminar los datos del titular escriba la palabra ELIMINAR en el cuadro de confirmación.")
        return _volver(c.id)
    titular.eliminar_datos(db, c, usuario.id)
    auditoria.registrar(db, request, usuario, "titular.eliminar_datos", "contribuyente", c.id,
                        "Datos y credenciales eliminados a solicitud del titular")
    db.commit()
    flash(request, "ok", "Se eliminaron los datos y credenciales del titular.")
    return RedirectResponse(RUTA, status_code=303)
