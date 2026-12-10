from datetime import datetime, timezone

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def ahora() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # UTC sin zona (compatible SQLite/PostgreSQL)


class Usuario(Base):
    __tablename__ = "usuarios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nombre: Mapped[str] = mapped_column(String(120))
    correo: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    hash_contrasena: Mapped[str] = mapped_column(String(255))
    # RF-USR-05: administrador | contador | contribuyente (solo consulta). Ver app/security/roles.py
    rol: Mapped[str] = mapped_column(String(20), default="contador")
    intentos_fallidos: Mapped[int] = mapped_column(Integer, default=0)
    bloqueado_hasta: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora)
    # RF-USR-04 / RF-SEG-02: token de OpenAI SIEMPRE cifrado (Fernet). Nunca se muestra ni se registra.
    openai_token_cifrado: Mapped[str | None] = mapped_column(Text, nullable=True)
    openai_token_actualizado: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # RF-USR-04: cuándo «Probar conexión» aceptó este token. Vacío = no se usa todavía.
    openai_token_validado: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
