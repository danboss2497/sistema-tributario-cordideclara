"""RF-USR-01: registro, inicio y cierre de sesión con correo y contraseña."""
from datetime import timedelta

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.usuario import Usuario, ahora
from app.security import auditoria, limite_ip, passwords, roles, sesion
from app.security.csrf import validar_csrf
from app.templating import templates
from app.validacion import normalizar_correo, validar_registro

router = APIRouter()
MSG_CREDENCIALES = "Correo o contraseña incorrectos."


def _ya_autenticado(request: Request) -> bool:
    return bool(request.session.get("usuario_id"))


def _iniciar_sesion(request: Request, usuario: Usuario) -> None:
    sesion.iniciar(request, usuario)


@router.get("/")
def raiz(request: Request):
    return RedirectResponse("/panel" if _ya_autenticado(request) else "/login", status_code=303)


@router.get("/login")
def login_form(request: Request):
    if _ya_autenticado(request):
        return RedirectResponse("/panel", status_code=303)
    return templates.TemplateResponse(request, "auth/login.html", {"errores": {}, "valores": {}})


VENTANA_LOGIN, VENTANA_REGISTRO = 600, 3600      # segundos


@router.post("/login")
def login(request: Request, correo: str = Form(""), contrasena: str = Form(""),
          csrf: str = Form(""), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    if limite_ip.excedido(request, "login", settings.LOGIN_MAX_FALLOS_IP, VENTANA_LOGIN):
        return _error_login(request, correo, "Demasiados intentos desde este equipo. Espere unos minutos.",
                            status=429)
    errores: dict[str, str] = {}
    correo_n, err = normalizar_correo(correo)
    if err:
        errores["correo"] = err
    if not contrasena:
        errores["contrasena"] = "Ingrese su contraseña."
    if errores:
        return templates.TemplateResponse(request, "auth/login.html",
                                          {"errores": errores, "valores": {"correo": correo}}, status_code=400)

    usuario = db.scalar(select(Usuario).where(Usuario.correo == correo_n))
    if usuario is None:
        passwords.verificar(passwords.HASH_FALSO, contrasena)  # igualar tiempos
        limite_ip.anotar(request, "login", VENTANA_LOGIN)
        auditoria.registrar(db, request, None, "login.fallido", "usuario", None, "Correo no registrado")
        db.commit()
        return _error_login(request, correo, MSG_CREDENCIALES)

    if usuario.bloqueado_hasta and usuario.bloqueado_hasta > ahora():
        minutos = int((usuario.bloqueado_hasta - ahora()).total_seconds() // 60) + 1
        auditoria.registrar(db, request, usuario, "login.bloqueado", "usuario", usuario.id, "Intento con cuenta bloqueada")
        db.commit()
        return _error_login(request, correo,
                            f"Cuenta bloqueada por demasiados intentos fallidos. Intente de nuevo en {minutos} min.",
                            status=429)

    if not passwords.verificar(usuario.hash_contrasena, contrasena):
        limite_ip.anotar(request, "login", VENTANA_LOGIN)
        usuario.intentos_fallidos += 1
        if usuario.intentos_fallidos >= settings.MAX_FAILED_ATTEMPTS:
            usuario.bloqueado_hasta = ahora() + timedelta(minutes=settings.LOCK_MINUTES)
            usuario.intentos_fallidos = 0
            auditoria.registrar(db, request, usuario, "login.bloqueo_cuenta", "usuario", usuario.id,
                                f"Cuenta bloqueada {settings.LOCK_MINUTES} min por intentos fallidos")
            db.commit()
            return _error_login(request, correo,
                                f"Demasiados intentos fallidos. La cuenta se bloqueó por {settings.LOCK_MINUTES} minutos.",
                                status=429)
        auditoria.registrar(db, request, usuario, "login.fallido", "usuario", usuario.id, "Contraseña incorrecta")
        db.commit()
        return _error_login(request, correo, MSG_CREDENCIALES)

    usuario.intentos_fallidos = 0
    usuario.bloqueado_hasta = None
    auditoria.registrar(db, request, usuario, "login.ok", "usuario", usuario.id)
    db.commit()
    _iniciar_sesion(request, usuario)
    return RedirectResponse("/panel", status_code=303)


def _error_login(request, correo, mensaje, status=401):
    return templates.TemplateResponse(request, "auth/login.html",
                                      {"errores": {"general": mensaje}, "valores": {"correo": correo}},
                                      status_code=status)


@router.get("/registro")
def registro_form(request: Request):
    if _ya_autenticado(request):
        return RedirectResponse("/panel", status_code=303)
    return templates.TemplateResponse(request, "auth/registro.html", {"errores": {}, "valores": {}})


@router.post("/registro")
def registro(request: Request, nombre: str = Form(""), correo: str = Form(""),
             contrasena: str = Form(""), confirmar: str = Form(""),
             csrf: str = Form(""), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    if limite_ip.excedido(request, "registro", settings.REGISTRO_MAX_POR_IP, VENTANA_REGISTRO):
        return templates.TemplateResponse(request, "auth/registro.html", {
            "errores": {"correo": "Se crearon demasiadas cuentas desde este equipo. Intente más tarde."},
            "valores": {"nombre": nombre, "correo": correo}}, status_code=429)
    correo_n, errores = validar_registro(nombre, correo, contrasena, confirmar)
    if not errores and db.scalar(select(Usuario).where(Usuario.correo == correo_n)):
        errores["correo"] = "Ya existe una cuenta con este correo."
    if not errores:
        # El primer usuario del sistema es el administrador; los demás son contadores/operadores.
        hay_usuarios = db.scalar(select(func.count()).select_from(Usuario)) > 0
        usuario = Usuario(nombre=nombre.strip(), correo=correo_n,
                          hash_contrasena=passwords.hashear(contrasena),
                          rol=roles.CONTADOR if hay_usuarios else roles.ADMIN)
        db.add(usuario)
        try:
            db.flush()
            auditoria.registrar(db, request, usuario, "usuario.registro", "usuario", usuario.id, f"Rol inicial: {usuario.rol}")
            db.commit()
        except IntegrityError:
            db.rollback()
            errores["correo"] = "Ya existe una cuenta con este correo."
        else:
            limite_ip.anotar(request, "registro", VENTANA_REGISTRO)
            _iniciar_sesion(request, usuario)
            return RedirectResponse("/panel", status_code=303)
    return templates.TemplateResponse(request, "auth/registro.html",
                                      {"errores": errores, "valores": {"nombre": nombre, "correo": correo}},
                                      status_code=400)


@router.post("/logout")
def logout(request: Request, csrf: str = Form(""), db: Session = Depends(get_db)):
    validar_csrf(request, csrf)
    uid = request.session.get("usuario_id")
    if uid:
        auditoria.registrar(db, request, None, "logout", "usuario", uid, usuario_id=uid)
        db.commit()
    request.session.clear()
    return RedirectResponse("/login?salio=1", status_code=303)
