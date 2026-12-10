"""Ayudas comunes de las pruebas: usuarios por rol, sesiones y formularios con CSRF."""
import itertools
import re

from starlette.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.usuario import Usuario
from app.security import passwords

CLAVE = "Segura123"
_n = itertools.count(1)
_ruc = itertools.count(1)


def crear_usuario(rol: str = "contador") -> str:
    correo = f"u{next(_n)}_{rol}@ejemplo.com"
    with SessionLocal() as db:
        db.add(Usuario(nombre=f"Usuario {rol}", correo=correo, hash_contrasena=passwords.hashear(CLAVE), rol=rol))
        db.commit()
    return correo


def nuevo_cliente() -> TestClient:
    return TestClient(app, follow_redirects=False)


def entrar(rol: str = "contador", correo: str | None = None) -> TestClient:
    """Cliente con sesión iniciada (usuario nuevo con ese rol, salvo que se indique un correo)."""
    correo = correo or crear_usuario(rol)
    c = nuevo_cliente()
    token = re.search(r'name="csrf" value="([^"]+)"', c.get("/login").text).group(1)
    r = c.post("/login", data={"correo": correo, "contrasena": CLAVE, "csrf": token})
    assert r.status_code == 303, r.text
    c.correo = correo
    return c


def token(c: TestClient) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', c.get("/panel").text).group(1)


def enviar(c: TestClient, ruta: str, **datos):
    datos["csrf"] = token(c)
    return c.post(ruta, data=datos)


def ruc_nuevo() -> str:
    return f"17{next(_ruc):08d}001"  # 13 dígitos, provincia 17, termina en 001


def datos_contribuyente(**cambios) -> dict:
    d = {"identificacion": ruc_nuevo(), "nombre": "Comercial Andina S.A.", "tipo": "juridica",
         "correo_titular": "", "activo": "on"}
    d.update(cambios)
    return d


def crear_contribuyente(c: TestClient, **cambios) -> int:
    r = enviar(c, "/contribuyentes", **datos_contribuyente(**cambios))
    assert r.status_code == 303, r.text
    return int(re.search(r"/contribuyentes/(\d+)/editar", r.headers["location"]).group(1))


def ver(c: TestClient, ruta: str) -> str:
    """Abre una página siguiendo una redirección (para leer los mensajes de aviso)."""
    r = c.get(ruta)
    return r.text
