"""Conexión a la base de datos con SQLAlchemy. Cambiar DATABASE_URL basta para usar PostgreSQL."""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings

_sqlite = settings.DATABASE_URL.startswith("sqlite")
# timeout: espera hasta 30 s si otra conexión (p. ej. una sincronización en segundo plano) está escribiendo.
_args = {"check_same_thread": False, "timeout": 30} if _sqlite else {}
engine = create_engine(settings.DATABASE_URL, connect_args=_args, future=True)

if _sqlite:
    @event.listens_for(engine, "connect")
    def _modo_wal(conexion, _registro):
        """WAL: las lecturas de la web no se bloquean mientras un trabajo en segundo plano escribe."""
        cur = conexion.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
