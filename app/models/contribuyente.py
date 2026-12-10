from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.mixins import BorradoLogico
from app.models.usuario import ahora


class Contribuyente(BorradoLogico, Base):
    """RF-USR-02: contribuyente administrado por un usuario."""
    __tablename__ = "contribuyentes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), index=True)
    identificacion: Mapped[str] = mapped_column(String(13), index=True)  # cédula (10) o RUC (13)
    nombre: Mapped[str] = mapped_column(String(200))                      # nombres o razón social
    tipo: Mapped[str] = mapped_column(String(20))                         # natural | juridica
    # Correo del usuario con rol "contribuyente" que puede consultar este registro (opcional).
    correo_titular: Mapped[str | None] = mapped_column(String(254), nullable=True, index=True)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora, onupdate=ahora)

    credencial: Mapped["CredencialSRI | None"] = relationship(back_populates="contribuyente", uselist=False,
                                                              cascade="all, delete-orphan")
    consentimientos: Mapped[list["Consentimiento"]] = relationship(back_populates="contribuyente",
                                                                   order_by="Consentimiento.id")


class CredencialSRI(Base):
    """RF-USR-03: usuario y clave del portal del SRI, SOLO cifrados (Fernet)."""
    __tablename__ = "credenciales_sri"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contribuyente_id: Mapped[int] = mapped_column(ForeignKey("contribuyentes.id"), unique=True)
    usuario_cifrado: Mapped[str] = mapped_column(Text)
    clave_cifrada: Mapped[str] = mapped_column(Text)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora)

    contribuyente: Mapped[Contribuyente] = relationship(back_populates="credencial")


class Consentimiento(Base):
    """RF-SEG-03: consentimiento del titular (fecha, versión y huella del texto aceptado)."""
    __tablename__ = "consentimientos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contribuyente_id: Mapped[int] = mapped_column(ForeignKey("contribuyentes.id"), index=True)
    registrado_por: Mapped[int] = mapped_column(ForeignKey("usuarios.id"))
    version_texto: Mapped[str] = mapped_column(String(20))
    huella_texto: Mapped[str] = mapped_column(String(64))   # SHA-256 del texto exacto aceptado
    aceptado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora)
    revocado_en: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    contribuyente: Mapped[Contribuyente] = relationship(back_populates="consentimientos")
