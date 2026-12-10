"""RF-SEG-05: respaldo de la base de datos y de los archivos subidos en un solo .zip.

Uso (desde la carpeta del proyecto):
    python -m scripts.respaldo                  # crea respaldos/respaldo_AAAAmmdd_HHMMSS.zip
    python -m scripts.respaldo --conservar 10   # y deja solo los 10 más recientes

El .zip contiene la base (SQLite: copia consistente; PostgreSQL: pg_dump), los archivos cifrados y un
manifiesto. NO incluye el archivo .env ni la clave de cifrado: guárdela aparte, sin ella no se pueden
leer las credenciales ni los archivos del respaldo.
"""
import argparse
import os
import shutil
import sqlite3
import subprocess
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from sqlalchemy.engine import make_url

from app.config import settings


def _respaldar_sqlite(url, destino: Path) -> str:
    ruta = Path(url.database)
    if not ruta.is_absolute():
        ruta = (Path.cwd() / ruta).resolve()
    if not ruta.exists():
        raise FileNotFoundError(f"No existe la base de datos: {ruta}")
    origen = sqlite3.connect(f"file:{ruta.as_posix()}?mode=ro", uri=True)
    salida = sqlite3.connect(destino)
    try:
        origen.backup(salida)  # copia consistente aunque la app esté en uso
    finally:
        salida.close()
        origen.close()
    return "sqlite"


def _respaldar_postgres(url, destino: Path) -> str:
    if shutil.which("pg_dump") is None:
        raise RuntimeError("No se encontró 'pg_dump'. Instale las herramientas cliente de PostgreSQL.")
    entorno = dict(os.environ)
    if url.password:
        entorno["PGPASSWORD"] = url.password  # por variable de entorno, no por línea de comandos
    cmd = ["pg_dump", "-Fc", "-f", str(destino), "-h", url.host or "localhost", "-p", str(url.port or 5432),
           "-U", url.username or "postgres", url.database]
    subprocess.run(cmd, check=True, env=entorno, capture_output=True)
    return "postgresql"


def crear_respaldo(destino_dir: Path | None = None, conservar: int | None = None) -> Path:
    destino_dir = Path(destino_dir or settings.BACKUP_DIR)
    destino_dir.mkdir(parents=True, exist_ok=True)
    url = make_url(settings.DATABASE_URL)
    sello = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = destino_dir / f"respaldo_{sello}.zip"
    n = 1
    while zip_path.exists():  # dos respaldos en el mismo segundo
        zip_path = destino_dir / f"respaldo_{sello}_{n}.zip"
        n += 1

    with tempfile.TemporaryDirectory() as tmp:
        if url.get_backend_name() == "sqlite":
            bd = Path(tmp) / "base_de_datos.sqlite"
            motor = _respaldar_sqlite(url, bd)
        elif url.get_backend_name() == "postgresql":
            bd = Path(tmp) / "base_de_datos.dump"
            motor = _respaldar_postgres(url, bd)
        else:
            raise RuntimeError(f"Motor no soportado para respaldo: {url.get_backend_name()}")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(bd, bd.name)
            archivos = 0
            if settings.FILES_DIR.exists():
                for f in sorted(settings.FILES_DIR.rglob("*")):
                    if f.is_file():
                        z.write(f, "archivos/" + f.relative_to(settings.FILES_DIR).as_posix())
                        archivos += 1
            z.writestr("MANIFIESTO.txt", f"Respaldo creado: {datetime.now().isoformat(timespec='seconds')}\n"
                                         f"Motor: {motor}\nArchivos cifrados incluidos: {archivos}\n"
                                         "La clave de cifrado (ENCRYPTION_KEY) NO está incluida.\n")
    if conservar:
        antiguos = sorted(destino_dir.glob("respaldo_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)[conservar:]
        for a in antiguos:
            a.unlink()
    return zip_path


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Respaldo de base de datos y archivos.")
    ap.add_argument("--destino", help=f"Carpeta de destino (por defecto {settings.BACKUP_DIR})")
    ap.add_argument("--conservar", type=int, help="Cuántos respaldos mantener (borra los más antiguos)")
    a = ap.parse_args()
    print("Respaldo creado:", crear_respaldo(a.destino, a.conservar))
