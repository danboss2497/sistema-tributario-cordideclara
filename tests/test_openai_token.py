"""RF-USR-04: token de OpenAI cifrado y botón «Probar conexión»."""
import logging

import httpx
from sqlalchemy import select

from app.database import SessionLocal
from app.models.auditoria import Auditoria
from app.models.usuario import Usuario
from app.modules.usuarios import openai_token
from tests.ayudas import entrar, enviar

TOKEN = "sk-proj-AbCdEf0123456789_secreto-NoMostrar"


def _token_bd(correo):
    with SessionLocal() as db:
        return db.scalar(select(Usuario.openai_token_cifrado).where(Usuario.correo == correo))


def _simular(monkeypatch, manejador):
    monkeypatch.setattr(openai_token, "TRANSPORTE", httpx.MockTransport(manejador))


def _mensaje(c, r):
    return c.get(r.headers["location"]).text


def test_probar_sin_token_falla_con_mensaje_claro_y_sin_romper():
    c = entrar("contador")
    r = enviar(c, "/configuracion/openai/probar")
    assert r.status_code == 303
    assert "Aún no hay un token guardado" in _mensaje(c, r)


def test_token_con_formato_invalido_se_rechaza():
    c = entrar("contador")
    for malo in ["", "abc", "sk-corto", "sk-con espacios dentro 1234567890", "x" * 40]:
        r = enviar(c, "/configuracion/openai", token=malo)
        assert "formato válido" in _mensaje(c, r), malo
    assert _token_bd(c.correo) is None


def test_el_token_se_guarda_cifrado_y_nunca_se_muestra():
    c = entrar("contador")
    r = enviar(c, "/configuracion/openai", token=f"  {TOKEN}  ")
    assert "guardado de forma cifrada" in _mensaje(c, r)
    guardado = _token_bd(c.correo)
    assert guardado.startswith("gAAAA") and TOKEN not in guardado
    html = c.get("/configuracion").text
    assert TOKEN not in html and "Token guardado (cifrado)" in html


def test_probar_conexion_correcta_y_envia_el_token_a_openai(monkeypatch):
    c = entrar("contador")
    enviar(c, "/configuracion/openai", token=TOKEN)
    vistos = []

    def manejador(req: httpx.Request):
        vistos.append(req)
        return httpx.Response(200, json={"data": []})

    _simular(monkeypatch, manejador)
    r = enviar(c, "/configuracion/openai/probar")
    assert "Conexión correcta" in _mensaje(c, r)
    assert vistos[0].url.host == "api.openai.com" and vistos[0].headers["authorization"] == f"Bearer {TOKEN}"


def test_errores_de_openai_dan_mensajes_claros(monkeypatch):
    c = entrar("contador")
    enviar(c, "/configuracion/openai", token=TOKEN)
    casos = [(401, "rechazó el token"), (429, "límite o saldo"), (500, "código 500")]
    for codigo, esperado in casos:
        _simular(monkeypatch, lambda req, codigo=codigo: httpx.Response(codigo, json={"error": TOKEN}))
        r = enviar(c, "/configuracion/openai/probar")
        msg = _mensaje(c, r)
        assert esperado in msg and TOKEN not in msg, codigo

    def sin_red(req):
        raise httpx.ConnectError(f"fallo con {TOKEN}")

    _simular(monkeypatch, sin_red)
    msg = _mensaje(c, enviar(c, "/configuracion/openai/probar"))
    assert "No se pudo conectar" in msg and TOKEN not in msg

    def lento(req):
        raise httpx.ReadTimeout("tiempo agotado")

    _simular(monkeypatch, lento)
    assert "a tiempo" in _mensaje(c, enviar(c, "/configuracion/openai/probar"))


def test_el_token_no_queda_en_bitacora_ni_logs(monkeypatch, caplog):
    c = entrar("administrador")
    _simular(monkeypatch, lambda req: httpx.Response(200, json={}))
    with caplog.at_level(logging.DEBUG):
        enviar(c, "/configuracion/openai", token=TOKEN)
        enviar(c, "/configuracion/openai/probar")
    assert TOKEN not in caplog.text
    with SessionLocal() as db:
        acciones = " ".join(f"{a.accion} {a.detalle}" for a in db.scalars(select(Auditoria)))
    assert TOKEN not in acciones and "openai.token_guardar" in acciones and "openai.token_probar" in acciones


def test_eliminar_token():
    c = entrar("contador")
    enviar(c, "/configuracion/openai", token=TOKEN)
    enviar(c, "/configuracion/openai/eliminar")
    assert _token_bd(c.correo) is None


def test_cada_usuario_tiene_su_propio_token():
    a, b = entrar("contador"), entrar("contador")
    enviar(a, "/configuracion/openai", token=TOKEN)
    assert _token_bd(a.correo) and _token_bd(b.correo) is None


def test_sin_clave_de_cifrado_no_guarda_el_token(monkeypatch):
    from app.config import settings
    c = entrar("contador")
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", "")
    r = enviar(c, "/configuracion/openai", token=TOKEN)
    assert "ENCRYPTION_KEY" in _mensaje(c, r) and _token_bd(c.correo) is None
