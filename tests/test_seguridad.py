"""Auditoría de seguridad: clave de sesión, tamaño de las peticiones, cabeceras, intentos por IP y entradas hostiles."""
import io
import re
import zipfile
from datetime import date

import pytest

from app import config
from app.config import settings
from app.modules.sri import parser, sincronizacion
from tests.ayudas import entrar, nuevo_cliente, token
from tests.ayudas_ia import escenario
from tests.ayudas_sri import factura

MB = 1024 * 1024


# ------------------------------------------------------------------ clave que firma la sesión
@pytest.mark.parametrize("valor", ["", "clave-solo-para-desarrollo-cambiar-en-produccion",
                                   "cambie-esta-clave-por-una-larga-y-aleatoria"])
def test_una_clave_de_sesion_publica_nunca_se_usa(valor):
    primera, segunda = config.clave_de_sesion(valor), config.clave_de_sesion(valor)
    assert primera != valor and len(primera) >= 32 and primera != segunda


def test_una_clave_de_sesion_propia_se_respeta():
    assert config.clave_de_sesion("a" * 64) == "a" * 64


# ------------------------------------------------------------------ tamaño de las peticiones
def _en_partes(total: int):
    for _ in range(total // MB):
        yield b"a" * MB


def test_un_anonimo_no_puede_enviar_un_cuerpo_enorme():
    c = nuevo_cliente()
    r = c.post("/login", content=b"a" * (3 * MB), headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 413
    r = c.post("/sincronizacion-sri/xml", content=b"a" * (3 * MB),
               headers={"content-type": "multipart/form-data; boundary=x"})
    assert r.status_code == 413


def test_el_envio_por_partes_tambien_tiene_tope():
    c = nuevo_cliente()
    r = c.post("/login", content=_en_partes(4 * MB), headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 413


def test_el_registro_manual_no_admite_mas_que_su_adjunto():
    c, cid, _ = escenario()
    r = c.post("/registro-manual", data={"csrf": token(c), "tipo": "factura", "contribuyente_id": str(cid)},
               files={"adjunto": ("grande.pdf", b"%PDF" + b"0" * (20 * MB))})
    assert r.status_code == 413


def test_con_sesion_se_puede_subir_un_archivo_normal_de_varios_mb():
    c, cid, _ = escenario()
    r = c.post("/sincronizacion-sri/xml", data={"csrf": token(c), "contribuyente_id": str(cid)},
               files=[("archivos", ("nota.txt", b"a" * (4 * MB)))])
    assert r.status_code == 303


# ------------------------------------------------------------------ cabeceras
def test_las_paginas_llevan_cabeceras_de_seguridad():
    for r in (nuevo_cliente().get("/login"), entrar().get("/panel")):
        h = r.headers
        assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
        assert h["referrer-policy"] == "same-origin" and h["cache-control"] == "no-store"
        politica = h["content-security-policy"]
        assert "default-src 'self'" in politica and "frame-ancestors 'none'" in politica
        assert "script-src 'self';" in politica and "form-action 'self'" in politica
        assert "strict-transport-security" not in h             # solo con HTTPS (COOKIE_SECURE)


def test_con_https_se_exige_siempre_https(monkeypatch):
    monkeypatch.setattr(settings, "COOKIE_SECURE", True)
    assert "max-age=" in nuevo_cliente().get("/login").headers["strict-transport-security"]


def test_los_estaticos_se_pueden_guardar_en_cache():
    r = nuevo_cliente().get("/static/css/estilos.css")
    assert r.headers.get("cache-control") != "no-store" and r.headers["x-content-type-options"] == "nosniff"


def test_la_descripcion_de_la_api_no_es_publica():
    assert nuevo_cliente().get("/openapi.json").status_code == 404


# ------------------------------------------------------------------ intentos por IP
def _csrf(c, ruta: str) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', c.get(ruta).text).group(1)


def _intentar(c, correo: str, clave: str):
    return c.post("/login", data={"correo": correo, "contrasena": clave, "csrf": _csrf(c, "/login")})


def test_demasiados_intentos_fallidos_desde_una_ip_se_frenan(monkeypatch):
    from app.security import limite_ip
    limite_ip.reiniciar()
    monkeypatch.setattr(settings, "LOGIN_MAX_FALLOS_IP", 3)
    c = nuevo_cliente()
    for i in range(3):
        assert _intentar(c, f"nadie{i}@ejemplo.com", "Equivocada#1").status_code == 401
    assert _intentar(c, "otro@ejemplo.com", "Equivocada#1").status_code == 429
    limite_ip.reiniciar()


def test_los_registros_desde_una_ip_tienen_tope(monkeypatch):
    from app.security import limite_ip
    limite_ip.reiniciar()
    monkeypatch.setattr(settings, "REGISTRO_MAX_POR_IP", 2)
    estados = []
    for i in range(3):
        c = nuevo_cliente()
        estados.append(c.post("/registro", data={
            "nombre": "Persona de prueba", "correo": f"tope{i}@ejemplo.com", "contrasena": "Clave#Segura2026",
            "confirmar": "Clave#Segura2026", "csrf": _csrf(c, "/registro")}).status_code)
    assert estados == [303, 303, 429]
    limite_ip.reiniciar()


# ------------------------------------------------------------------ archivos y XML hostiles
def test_un_numero_desmesurado_en_el_xml_se_rechaza_sin_romper_el_lote():
    _, xml = factura("1790012345001", con_sobre=False, fecha=date(2026, 11, 3))
    hostil = xml.replace(b"<propina>0.00</propina>", b"<propina>1E+999999</propina>")
    with pytest.raises(parser.XMLInvalido):
        parser.parsear(hostil)


def _zip_con_contrasena() -> bytes:
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w") as z:
        z.writestr("a.xml", "<factura/>")
    crudo = bytearray(salida.getvalue())
    for firma, desplazamiento in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):     # marca «cifrado»
        crudo[crudo.index(firma) + desplazamiento] |= 1
    return bytes(crudo)


def test_un_zip_con_contrasena_se_informa_y_no_rompe_la_carga():
    items, avisos = sincronizacion.expandir_archivos([("protegido.zip", _zip_con_contrasena())])
    assert items == [] and "protegido.zip" in " ".join(avisos)
