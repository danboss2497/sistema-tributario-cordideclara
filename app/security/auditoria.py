"""RF-SEG-01: registrar en la bitácora. No guarde aquí contraseñas, tokens ni claves."""
from fastapi import Request
from sqlalchemy.orm import Session

from app.models.auditoria import Auditoria


def registrar(db: Session, request: Request | None, usuario, accion: str, entidad: str,
              entidad_id=None, detalle: str = "", usuario_id: int | None = None) -> None:
    """Agrega la entrada a la sesión; la confirma el commit de quien llama (misma transacción)."""
    uid = usuario.id if usuario is not None else usuario_id
    ip = request.client.host if request is not None and request.client else None
    db.add(Auditoria(usuario_id=uid, accion=accion, entidad=entidad,
                     entidad_id=None if entidad_id is None else str(entidad_id),
                     detalle=(detalle or "")[:500], ip=ip))
