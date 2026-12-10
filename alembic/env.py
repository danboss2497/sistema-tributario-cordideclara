"""Entorno de Alembic. Usa DATABASE_URL (SQLite hoy, PostgreSQL mañana) sin tocar el código."""
from alembic import context
from sqlalchemy import create_engine

from app import models  # noqa: F401  (registra los modelos)
from app.config import settings
from app.database import Base

config = context.config
URL = config.get_main_option("sqlalchemy.url") or settings.DATABASE_URL
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(url=URL, target_metadata=target_metadata, literal_binds=True,
                      render_as_batch=URL.startswith("sqlite"))
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    args = {"check_same_thread": False} if URL.startswith("sqlite") else {}
    engine = create_engine(URL, connect_args=args)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          render_as_batch=connection.dialect.name == "sqlite")
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
