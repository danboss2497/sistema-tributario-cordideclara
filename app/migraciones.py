"""Aplica las migraciones de Alembic (equivale a `alembic upgrade head`)."""
from alembic import command
from alembic.config import Config

from app.config import BASE_DIR, settings


def configuracion_alembic(url: str | None = None) -> Config:
    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", (url or settings.DATABASE_URL).replace("%", "%%"))
    return cfg


def aplicar_migraciones(url: str | None = None) -> None:
    command.upgrade(configuracion_alembic(url), "head")
