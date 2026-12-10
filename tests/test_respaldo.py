"""RF-SEG-05: respaldo de la base de datos y de los archivos."""
import sqlite3
import zipfile

from app.security import archivos
from scripts.respaldo import crear_respaldo
from tests.ayudas import crear_contribuyente, entrar


def test_respaldo_incluye_base_archivos_y_manifiesto_sin_claves(tmp_path):
    c = entrar("contador")
    crear_contribuyente(c, nombre="Respaldada SA")
    nombre = archivos.guardar_cifrado(b"contenido de una factura")

    zip_path = crear_respaldo(tmp_path)

    assert zip_path.exists() and zip_path.suffix == ".zip"
    with zipfile.ZipFile(zip_path) as z:
        nombres = z.namelist()
        assert "base_de_datos.sqlite" in nombres and f"archivos/{nombre}" in nombres and "MANIFIESTO.txt" in nombres
        assert not any(n.endswith(".env") for n in nombres)
        z.extract("base_de_datos.sqlite", tmp_path / "salida")
        assert b"contenido de una factura" not in z.read(f"archivos/{nombre}")  # el archivo sigue cifrado
        assert "ENCRYPTION_KEY" in z.read("MANIFIESTO.txt").decode()
    con = sqlite3.connect(tmp_path / "salida" / "base_de_datos.sqlite")
    try:
        assert con.execute("SELECT COUNT(*) FROM contribuyentes WHERE nombre='Respaldada SA'").fetchone()[0] == 1
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        con.close()


def test_conservar_borra_los_respaldos_mas_antiguos(tmp_path):
    nombres = [crear_respaldo(tmp_path).name for _ in range(4)]
    assert len(set(nombres)) == 4  # nombres únicos aunque sean del mismo segundo
    crear_respaldo(tmp_path, conservar=2)
    assert len(list(tmp_path.glob("respaldo_*.zip"))) == 2
