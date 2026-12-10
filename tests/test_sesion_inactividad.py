"""RF-SEG-04: cierre por inactividad y bloqueo por intentos fallidos."""
import re
from datetime import timedelta

from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models.auditoria import Auditoria
from app.models.usuario import Usuario, ahora
from app.security import sesion
from tests.ayudas import CLAVE, crear_usuario, entrar, nuevo_cliente


class Reloj:
    def __init__(self, monkeypatch):
        self.t = 1_000_000.0
        monkeypatch.setattr(sesion, "_ahora_ts", lambda: self.t)

    def avanzar(self, minutos):
        self.t += minutos * 60


def test_sesion_se_cierra_tras_el_tiempo_de_inactividad(monkeypatch):
    reloj = Reloj(monkeypatch)
    c = entrar("contador")
    limite = settings.SESSION_MAX_AGE // 60
    reloj.avanzar(limite - 1)
    assert c.get("/panel").status_code == 200  # dentro del límite sigue activa
    reloj.avanzar(limite + 1)
    r = c.get("/panel")
    assert r.status_code == 303 and r.headers["location"] == "/login?expirada=1"
    r = c.get("/panel")  # la sesión ya no existe
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert "cerró por inactividad" in c.get("/login?expirada=1").text
    with SessionLocal() as db:
        assert db.scalar(select(Auditoria).where(Auditoria.accion == "sesion.expirada")) is not None


def test_la_actividad_renueva_el_plazo(monkeypatch):
    reloj = Reloj(monkeypatch)
    c = entrar("contador")
    limite = settings.SESSION_MAX_AGE // 60
    for _ in range(3):  # tres visitas separadas por casi el límite: nunca pasa de golpe el tiempo
        reloj.avanzar(limite - 5)
        assert c.get("/panel").status_code == 200


def test_el_cierre_por_inactividad_tambien_aplica_a_acciones_post(monkeypatch):
    reloj = Reloj(monkeypatch)
    c = entrar("contador")
    tk = re.search(r'name="csrf" value="([^"]+)"', c.get("/contribuyentes/nuevo").text).group(1)
    reloj.avanzar(settings.SESSION_MAX_AGE // 60 + 1)
    r = c.post("/contribuyentes", data={"csrf": tk, "identificacion": "1700000001001", "nombre": "Ana Prueba",
                                         "tipo": "natural", "activo": "on"})
    assert r.status_code == 303 and r.headers["location"].startswith("/login")


def test_la_cuenta_se_bloquea_y_se_libera_al_vencer_el_bloqueo():
    correo = crear_usuario("contador")
    c = nuevo_cliente()

    def intentar(clave):
        tk = re.search(r'name="csrf" value="([^"]+)"', c.get("/login").text).group(1)
        return c.post("/login", data={"correo": correo, "contrasena": clave, "csrf": tk})

    for _ in range(settings.MAX_FAILED_ATTEMPTS - 1):
        assert intentar("Mala12345").status_code == 401
    assert intentar("Mala12345").status_code == 429
    assert intentar(CLAVE).status_code == 429  # bloqueada aunque la clave sea la correcta
    with SessionLocal() as db:  # simula que pasaron los minutos de bloqueo
        u = db.scalar(select(Usuario).where(Usuario.correo == correo))
        u.bloqueado_hasta = ahora() - timedelta(minutes=1)
        db.commit()
    r = intentar(CLAVE)
    assert r.status_code == 303 and r.headers["location"] == "/panel"
