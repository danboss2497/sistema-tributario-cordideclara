"""Pruebas de RF-USR-01: registro, login, logout y rutas protegidas."""
import itertools

from app.database import SessionLocal
from app.models.usuario import Usuario

PANTALLAS = ["/panel", "/contribuyentes", "/sincronizacion-sri", "/documentos",
             "/facturas-escaneadas", "/registro-manual", "/reportes", "/configuracion"]
_n = itertools.count(1)


def correo_nuevo():
    return f"usuario{next(_n)}@ejemplo.com"


def registrar(c, csrf, correo, clave="Segura123"):
    return c.post("/registro", data={"nombre": "Ana Prueba", "correo": correo, "contrasena": clave,
                                      "confirmar": clave, "csrf": csrf(c, "/registro")})


def test_sin_sesion_redirige_al_login(cliente):
    for ruta in PANTALLAS:
        r = cliente.get(ruta)
        assert r.status_code == 303 and r.headers["location"] == "/login", ruta


def test_registro_crea_usuario_con_hash_y_abre_sesion(cliente, csrf):
    correo = correo_nuevo()
    r = registrar(cliente, csrf, correo)
    assert r.status_code == 303 and r.headers["location"] == "/panel"
    with SessionLocal() as db:
        u = db.query(Usuario).filter_by(correo=correo).one()
        assert u.hash_contrasena.startswith("$argon2") and "Segura123" not in u.hash_contrasena
    assert cliente.get("/panel").status_code == 200


def test_registro_valida_campos(cliente, csrf):
    r = cliente.post("/registro", data={"nombre": "A", "correo": "no-es-correo", "contrasena": "corta",
                                         "confirmar": "otra", "csrf": csrf(cliente, "/registro")})
    assert r.status_code == 400
    for msg in ["nombre completo", "correo electrónico válido", "al menos 8 caracteres"]:
        assert msg in r.text


def test_registro_correo_duplicado(cliente, csrf):
    correo = correo_nuevo()
    registrar(cliente, csrf, correo)
    cliente.cookies.clear()
    r = registrar(cliente, csrf, correo)
    assert r.status_code == 400 and "Ya existe una cuenta" in r.text


def test_login_logout_y_acceso_bloqueado(cliente, csrf):
    correo = correo_nuevo()
    registrar(cliente, csrf, correo)
    cliente.cookies.clear()

    r = cliente.post("/login", data={"correo": correo, "contrasena": "Segura123", "csrf": csrf(cliente)})
    assert r.status_code == 303 and r.headers["location"] == "/panel"
    for ruta in PANTALLAS:
        assert cliente.get(ruta).status_code == 200, ruta

    r = cliente.post("/logout", data={"csrf": csrf(cliente, "/panel")})
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    r = cliente.get("/panel")
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_credenciales_incorrectas_mensaje_generico(cliente, csrf):
    correo = correo_nuevo()
    registrar(cliente, csrf, correo)
    cliente.cookies.clear()
    r1 = cliente.post("/login", data={"correo": correo, "contrasena": "Equivocada1", "csrf": csrf(cliente)})
    r2 = cliente.post("/login", data={"correo": "nadie@ejemplo.com", "contrasena": "Equivocada1", "csrf": csrf(cliente)})
    assert r1.status_code == r2.status_code == 401
    assert "Correo o contraseña incorrectos." in r1.text and "Correo o contraseña incorrectos." in r2.text


def test_bloqueo_tras_intentos_fallidos(cliente, csrf):
    correo = correo_nuevo()
    registrar(cliente, csrf, correo)
    cliente.cookies.clear()
    for _ in range(3):  # MAX_FAILED_ATTEMPTS=3 en las pruebas
        r = cliente.post("/login", data={"correo": correo, "contrasena": "Mala12345", "csrf": csrf(cliente)})
    assert r.status_code == 429 and "bloque" in r.text
    # Aun con la contraseña correcta, sigue bloqueada
    r = cliente.post("/login", data={"correo": correo, "contrasena": "Segura123", "csrf": csrf(cliente)})
    assert r.status_code == 429


def test_csrf_requerido(cliente):
    r = cliente.post("/login", data={"correo": "a@b.com", "contrasena": "x", "csrf": "falso"})
    assert r.status_code == 403
