"""RF-SEG-01: bitácora de auditoría. Solo se agrega; nunca se modifica ni se borra."""
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, event
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.usuario import ahora


class Auditoria(Base):
    __tablename__ = "auditoria"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fecha: Mapped[datetime] = mapped_column(DateTime, default=ahora, index=True)
    usuario_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # sin FK: se conserva siempre
    accion: Mapped[str] = mapped_column(String(60), index=True)       # p. ej. contribuyente.crear
    entidad: Mapped[str] = mapped_column(String(40))                   # p. ej. contribuyente
    entidad_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    detalle: Mapped[str] = mapped_column(Text, default="")             # NUNCA datos secretos
    ip: Mapped[str | None] = mapped_column(String(45), nullable=True)


@event.listens_for(Auditoria, "before_update")
@event.listens_for(Auditoria, "before_delete")
def _bitacora_inmutable(mapper, connection, target):
    raise PermissionError("La bitácora de auditoría no se puede modificar ni borrar.")
