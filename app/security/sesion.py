"""Dependencias de sesión: usuario actual, cierre por inactividad (RF-SEG-04) y control de roles (RF-USR-05)."""
import time

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.usuario import Usuario
from app.security import roles


class RedirigirALogin(Exception):
    def __init__(self, destino: str = "/login"):
        self.destino = destino


class AccesoDenegado(Exception):
    """El usuario tiene sesión pero su rol no permite esta acción (HTTP 403)."""


def _ahora_ts() -> float:
    return time.time()


def iniciar(request: Request, usuario: Usuario) -> None:
    request.session.clear()  # evita fijación de sesión
    request.session["usuario_id"] = usuario.id
    request.session["actividad"] = _ahora_ts()


def usuario_actual(request: Request, db: Session = Depends(get_db)) -> Usuario:
    """Exige sesión iniciada. Cierra la sesión si pasó más de SESSION_MAX_AGE sin actividad."""
    uid = request.session.get("usuario_id")
    usuario = db.get(Usuario, uid) if uid else None
    if usuario is None:
        request.session.clear()
        raise RedirigirALogin()
    ahora = _ahora_ts()
    ultima = request.session.get("actividad")
    if ultima is None or ahora - float(ultima) > settings.SESSION_MAX_AGE:
        from app.security import auditoria  # import tardío: evita ciclos
        auditoria.registrar(db, request, usuario, "sesion.expirada", "usuario", usuario.id, "Cierre por inactividad")
        db.commit()
        request.session.clear()
        raise RedirigirALogin("/login?expirada=1")
    request.session["actividad"] = ahora
    request.state.usuario = usuario
    return usuario


def _exigir(*permitidos: str):
    def dependencia(usuario: Usuario = Depends(usuario_actual)) -> Usuario:
        if usuario.rol not in permitidos:
            raise AccesoDenegado()
        return usuario
    return dependencia


# Para usar con Depends(...) en las rutas:
solo_admin = _exigir(roles.ADMIN)
editor = _exigir(roles.ADMIN, roles.CONTADOR)  # puede crear/modificar (el contribuyente solo consulta)
