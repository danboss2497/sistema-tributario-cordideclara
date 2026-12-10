"""Pantalla Configuración: token de OpenAI (RF-USR-04), parámetros (RF-USR-06), usuarios y roles (RF-USR-05)
y bitácora de auditoría (RF-SEG-01)."""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.menu import contexto
from app.models.auditoria import Auditoria
from app.models.parametros import Categoria, PorcentajeIVA, ValorReferencia
from app.models.usuario import Usuario, ahora
from app.modules.ia import consumo
from app.modules.usuarios import openai_token, parametros
from app.security import auditoria, roles
from app.security.cifrado import CifradoNoConfigurado, cifrado_disponible, cifrar_texto, descifrar_texto
from app.security.csrf import validar_csrf
from app.security.sesion import editor, solo_admin
from app.templating import flash, templates

router = APIRouter(prefix="/configuracion")
RUTA = "/configuracion"
POR_PAGINA = 50


def _ir(destino: str = RUTA) -> RedirectResponse:
    return RedirectResponse(destino, status_code=303)


# ------------------------------------------------------------------ General + token de OpenAI
@router.get("")
def general(request: Request, usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    ctx = contexto(request, usuario, RUTA, "Configuración", pestana="general",
                   categorias=parametros.categorias(db), iva=parametros.iva_predeterminado(db),
                   tiene_token=usuario.openai_token_cifrado is not None, token_fecha=usuario.openai_token_actualizado,
                   token_verificado=usuario.openai_token_validado is not None, cifrado_ok=cifrado_disponible(), max_sesion_min=settings.SESSION_MAX_AGE // 60,
                   max_intentos=settings.MAX_FAILED_ATTEMPTS, minutos_bloqueo=settings.LOCK_MINUTES,
                   ia_modelo=settings.OPENAI_MODEL, ia_umbral=round(settings.IA_UMBRAL_CONFIANZA * 100),
                   ia_limite=settings.IA_LIMITE_MENSUAL_USD, ia_gasto=consumo.gastado(db, usuario.id),
                   ia_clave_servidor=bool(settings.OPENAI_API_KEY))   # solo si existe: el valor nunca sale
    return templates.TemplateResponse(request, "pantallas/configuracion.html", ctx)


@router.post("/openai")
def guardar_token(request: Request, token: str = Form(""), csrf: str = Form(""),
                  usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    t, err = openai_token.validar_formato(token)
    if err:
        flash(request, "error", err)
        return _ir()
    try:
        usuario.openai_token_cifrado = cifrar_texto(t)
    except CifradoNoConfigurado as e:
        flash(request, "error", str(e))
        return _ir()
    usuario.openai_token_actualizado = ahora()
    usuario.openai_token_validado = None      # un token nuevo se verifica antes de usarlo (RF-USR-04)
    auditoria.registrar(db, request, usuario, "openai.token_guardar", "usuario", usuario.id, "Token guardado cifrado")
    db.commit()
    flash(request, "ok", "Token guardado de forma cifrada. Pulse «Probar conexión» para verificarlo.")
    return _ir()


@router.post("/openai/probar")
def probar_token(request: Request, csrf: str = Form(""), usuario: Usuario = Depends(editor),
                 db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    token = None
    if usuario.openai_token_cifrado:
        try:
            token = descifrar_texto(usuario.openai_token_cifrado)
        except CifradoNoConfigurado as e:
            flash(request, "error", str(e))
            return _ir()
    pruebas = []                                   # (de quién es la clave, resultado)
    if settings.OPENAI_API_KEY:                    # la del .env es la que se usa si existe
        pruebas.append(("Clave del servidor (.env): ", openai_token.probar(settings.OPENAI_API_KEY)))
    if token or not pruebas:
        r = openai_token.probar(token)
        if token:
            usuario.openai_token_validado = ahora() if r.ok else None
        pruebas.append(("Su token guardado: " if pruebas else "", r))
    for de, r in pruebas:
        auditoria.registrar(db, request, usuario, "openai.token_probar", "usuario", usuario.id,
                            f"{de}{'Prueba correcta' if r.ok else 'Prueba fallida'}")
        flash(request, "ok" if r.ok else "error", de + r.mensaje)
    db.commit()
    return _ir()


@router.post("/openai/eliminar")
def eliminar_token(request: Request, csrf: str = Form(""), usuario: Usuario = Depends(editor),
                   db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    if usuario.openai_token_cifrado:
        usuario.openai_token_cifrado = None
        usuario.openai_token_actualizado = None
        usuario.openai_token_validado = None
        auditoria.registrar(db, request, usuario, "openai.token_eliminar", "usuario", usuario.id)
        db.commit()
        flash(request, "ok", "Token eliminado.")
    else:
        flash(request, "info", "No había un token guardado.")
    return _ir()


# ------------------------------------------------------------------ Parámetros (RF-USR-06)
PARAMS = RUTA + "/parametros"


@router.get("/parametros")
def ver_parametros(request: Request, usuario: Usuario = Depends(editor), db: Session = Depends(get_db)):
    ctx = contexto(request, usuario, RUTA, "Configuración", pestana="parametros",
                   categorias=parametros.categorias(db), porcentajes=parametros.porcentajes_iva(db),
                   referencias=parametros.valores_referencia(db), anio_actual=ahora().year)
    return templates.TemplateResponse(request, "pantallas/config_parametros.html", ctx)


@router.post("/parametros/categorias")
def crear_categoria(request: Request, nombre: str = Form(""), csrf: str = Form(""),
                    usuario: Usuario = Depends(solo_admin), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    n, err = parametros.validar_nombre_categoria(nombre)
    if not err and db.scalar(select(Categoria).where(func.lower(Categoria.nombre) == n.lower())):
        err = "Ya existe una categoría con ese nombre."
    if err:
        flash(request, "error", err)
        return _ir(PARAMS)
    orden = (db.scalar(select(func.max(Categoria.orden))) or 0) + 1
    cat = Categoria(nombre=n, activa=True, orden=orden)
    db.add(cat)
    db.flush()
    auditoria.registrar(db, request, usuario, "parametro.categoria_crear", "categoria", cat.id, n)
    db.commit()
    flash(request, "ok", "Categoría agregada.")
    return _ir(PARAMS)


@router.post("/parametros/categorias/{cid}")
def editar_categoria(cid: int, request: Request, nombre: str = Form(""), activa: str = Form(""), csrf: str = Form(""),
                     usuario: Usuario = Depends(solo_admin), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    cat = db.get(Categoria, cid)
    if cat is None:
        raise HTTPException(404, "Categoría no encontrada.")
    n, err = parametros.validar_nombre_categoria(nombre)
    if not err and db.scalar(select(Categoria).where(func.lower(Categoria.nombre) == n.lower(), Categoria.id != cid)):
        err = "Ya existe otra categoría con ese nombre."
    if err:
        flash(request, "error", err)
        return _ir(PARAMS)
    cat.nombre, cat.activa = n, activa == "on"  # las categorías no se borran: se desactivan
    auditoria.registrar(db, request, usuario, "parametro.categoria_editar", "categoria", cat.id,
                        f"{n} · {'activa' if cat.activa else 'inactiva'}")
    db.commit()
    flash(request, "ok", "Categoría actualizada.")
    return _ir(PARAMS)


@router.post("/parametros/iva")
def crear_iva(request: Request, porcentaje: str = Form(""), csrf: str = Form(""),
              usuario: Usuario = Depends(solo_admin), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    v, err = parametros.validar_porcentaje(porcentaje)
    if not err and db.scalar(select(PorcentajeIVA).where(PorcentajeIVA.porcentaje == v)):
        err = "Ese porcentaje de IVA ya existe."
    if err:
        flash(request, "error", err)
        return _ir(PARAMS)
    p = PorcentajeIVA(porcentaje=v, activo=True, predeterminado=False)
    db.add(p)
    db.flush()
    auditoria.registrar(db, request, usuario, "parametro.iva_crear", "iva", p.id, f"{v}%")
    db.commit()
    flash(request, "ok", "Porcentaje de IVA agregado.")
    return _ir(PARAMS)


@router.post("/parametros/iva/{pid}/predeterminado")
def iva_predeterminado(pid: int, request: Request, csrf: str = Form(""),
                       usuario: Usuario = Depends(solo_admin), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    p = db.get(PorcentajeIVA, pid)
    if p is None:
        raise HTTPException(404, "Porcentaje no encontrado.")
    for otro in parametros.porcentajes_iva(db):
        otro.predeterminado = otro.id == p.id
    p.activo = True
    auditoria.registrar(db, request, usuario, "parametro.iva_predeterminado", "iva", p.id, f"{p.porcentaje}%")
    db.commit()
    flash(request, "ok", f"IVA predeterminado: {p.porcentaje}%.")
    return _ir(PARAMS)


@router.post("/parametros/iva/{pid}/activo")
def iva_activo(pid: int, request: Request, csrf: str = Form(""),
               usuario: Usuario = Depends(solo_admin), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    p = db.get(PorcentajeIVA, pid)
    if p is None:
        raise HTTPException(404, "Porcentaje no encontrado.")
    if p.activo and p.predeterminado:
        flash(request, "error", "No se puede desactivar el IVA predeterminado: elija primero otro como predeterminado.")
        return _ir(PARAMS)
    p.activo = not p.activo
    auditoria.registrar(db, request, usuario, "parametro.iva_activo", "iva", p.id,
                        f"{p.porcentaje}% · {'activo' if p.activo else 'inactivo'}")
    db.commit()
    flash(request, "ok", "Porcentaje actualizado.")
    return _ir(PARAMS)


@router.post("/parametros/referencias")
def guardar_referencia(request: Request, anio: str = Form(""), categoria_id: str = Form(""), monto: str = Form(""),
                       csrf: str = Form(""), usuario: Usuario = Depends(solo_admin), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    a, e1 = parametros.validar_anio(anio)
    m, e2 = parametros.validar_monto(monto)
    cat = db.get(Categoria, int(categoria_id)) if categoria_id.isascii() and categoria_id.isdigit() else None
    err = e1 or e2 or (None if cat and cat.activa else "Seleccione una categoría activa.")
    if err:
        flash(request, "error", err)
        return _ir(PARAMS)
    ref = db.scalar(select(ValorReferencia).where(ValorReferencia.anio == a, ValorReferencia.categoria_id == cat.id))
    if ref is None:
        ref = ValorReferencia(anio=a, categoria_id=cat.id, monto=m)
        db.add(ref)
    else:
        ref.monto = m
    db.flush()
    auditoria.registrar(db, request, usuario, "parametro.referencia_guardar", "referencia", ref.id,
                        f"{a} · {cat.nombre} · {m}")
    db.commit()
    flash(request, "ok", "Valor de referencia guardado.")
    return _ir(PARAMS)


@router.post("/parametros/referencias/{rid}/eliminar")
def eliminar_referencia(rid: int, request: Request, csrf: str = Form(""),
                        usuario: Usuario = Depends(solo_admin), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    ref = db.get(ValorReferencia, rid)
    if ref is None:
        raise HTTPException(404, "Valor no encontrado.")
    auditoria.registrar(db, request, usuario, "parametro.referencia_eliminar", "referencia", ref.id,
                        f"{ref.anio} · categoría {ref.categoria_id}")
    db.delete(ref)
    db.commit()
    flash(request, "ok", "Valor de referencia eliminado.")
    return _ir(PARAMS)


# ------------------------------------------------------------------ Usuarios y roles (RF-USR-05)
@router.get("/usuarios")
def ver_usuarios(request: Request, usuario: Usuario = Depends(solo_admin), db: Session = Depends(get_db)):
    ctx = contexto(request, usuario, RUTA, "Configuración", pestana="usuarios",
                   usuarios=list(db.scalars(select(Usuario).order_by(Usuario.id))), roles_=roles.ROLES,
                   etiquetas=roles.ETIQUETAS)
    return templates.TemplateResponse(request, "pantallas/config_usuarios.html", ctx)


@router.post("/usuarios/{uid}/rol")
def cambiar_rol(uid: int, request: Request, rol: str = Form(""), csrf: str = Form(""),
                usuario: Usuario = Depends(solo_admin), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    destino = db.get(Usuario, uid)
    if destino is None:
        raise HTTPException(404, "Usuario no encontrado.")
    if rol not in roles.ROLES:
        flash(request, "error", "Rol no válido.")
        return _ir(RUTA + "/usuarios")
    if destino.rol == roles.ADMIN and rol != roles.ADMIN:
        admins = db.scalar(select(func.count()).select_from(Usuario).where(Usuario.rol == roles.ADMIN))
        if admins <= 1:
            flash(request, "error", "Debe quedar al menos un administrador en el sistema.")
            return _ir(RUTA + "/usuarios")
    anterior, destino.rol = destino.rol, rol
    auditoria.registrar(db, request, usuario, "usuario.cambiar_rol", "usuario", destino.id, f"{anterior} → {rol}")
    db.commit()
    flash(request, "ok", "Rol actualizado.")
    return _ir(RUTA + "/usuarios")


# ------------------------------------------------------------------ Bitácora (RF-SEG-01)
@router.get("/auditoria")
def ver_auditoria(request: Request, pagina: int = 1, accion: str = "", usuario: Usuario = Depends(solo_admin),
                  db: Session = Depends(get_db)):
    pagina = max(1, min(pagina, 100000))
    accion = accion.strip()[:60]
    q = select(Auditoria)
    if accion:
        q = q.where(Auditoria.accion.like(accion.replace("%", "").replace("_", r"\_") + "%", escape="\\"))
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    filas = list(db.scalars(q.order_by(Auditoria.id.desc()).offset((pagina - 1) * POR_PAGINA).limit(POR_PAGINA)))
    nombres = {u.id: u.correo for u in db.scalars(select(Usuario).where(Usuario.id.in_({f.usuario_id for f in filas if f.usuario_id})))}
    ctx = contexto(request, usuario, RUTA, "Configuración", pestana="auditoria", filas=filas, nombres=nombres,
                   pagina=pagina, total=total, hay_mas=pagina * POR_PAGINA < total, accion=accion)
    return templates.TemplateResponse(request, "pantallas/config_auditoria.html", ctx)
