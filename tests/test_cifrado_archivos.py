"""RF-SEG-02: cifrado en reposo (texto y archivos subidos)."""
import pytest
from cryptography.fernet import Fernet

from app.config import settings
from app.security import archivos, cifrado


def test_cifrar_y_descifrar_texto():
    c = cifrado.cifrar_texto("clave-secreta")
    assert "clave-secreta" not in c and cifrado.descifrar_texto(c) == "clave-secreta"
    assert cifrado.cifrar_texto("clave-secreta") != c  # cada cifrado usa un valor aleatorio distinto


def test_sin_clave_o_con_clave_invalida_hay_mensaje_claro_sin_filtrar_la_clave(monkeypatch):
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", "")
    with pytest.raises(cifrado.CifradoNoConfigurado, match="ENCRYPTION_KEY"):
        cifrado.cifrar_texto("x")
    assert cifrado.cifrado_disponible() is False
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", "esto-no-es-una-clave")
    with pytest.raises(cifrado.CifradoNoConfigurado) as e:
        cifrado.cifrar_texto("x")
    assert "esto-no-es-una-clave" not in str(e.value)


def test_clave_equivocada_no_descifra(monkeypatch):
    c = cifrado.cifrar_texto("dato")
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", Fernet.generate_key().decode())
    with pytest.raises(cifrado.CifradoNoConfigurado):
        cifrado.descifrar_texto(c)


def test_rotacion_de_claves(monkeypatch):
    vieja = settings.ENCRYPTION_KEY
    c = cifrado.cifrar_texto("dato")
    nueva = Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", f"{nueva},{vieja}")  # la primera cifra, todas descifran
    assert cifrado.descifrar_texto(c) == "dato"
    assert cifrado.descifrar_texto(cifrado.cifrar_texto("otro")) == "otro"


def test_archivos_se_guardan_cifrados_en_disco():
    contenido = b"%PDF-1.4 factura 001-001-000000123 total 115.00"
    nombre = archivos.guardar_cifrado(contenido)
    en_disco = (settings.FILES_DIR / nombre).read_bytes()
    assert contenido not in en_disco and b"factura" not in en_disco
    assert archivos.leer_descifrado(nombre) == contenido
    archivos.eliminar(nombre)
    assert not (settings.FILES_DIR / nombre).exists()


def test_archivo_alterado_se_detecta():
    nombre = archivos.guardar_cifrado(b"contenido")
    ruta = settings.FILES_DIR / nombre
    datos = bytearray(ruta.read_bytes())
    datos[-5] ^= 0xFF
    ruta.write_bytes(bytes(datos))
    with pytest.raises(cifrado.CifradoNoConfigurado):
        archivos.leer_descifrado(nombre)


def test_no_se_permiten_rutas_fuera_de_la_carpeta_ni_archivos_enormes():
    with pytest.raises(ValueError):
        archivos.leer_descifrado("../../.env")
    with pytest.raises(ValueError):
        archivos.guardar_cifrado(b"0" * (archivos.MAX_BYTES + 1))
