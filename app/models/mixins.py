"""RN-07 / RF-SEG-01: borrado lógico. Lo eliminado se conserva (marcado) para auditoría."""
from datetime import datetime

from sqlalchemy import DateTime, Integer
from sqlalchemy.orm import Mapped, mapped_column


class BorradoLogico:
    """Mixin: añade eliminado_en / eliminado_por. Las consultas normales filtran eliminado_en IS NULL."""
    eliminado_en: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    eliminado_por: Mapped[int | None] = mapped_column(Integer, nullable=True)
