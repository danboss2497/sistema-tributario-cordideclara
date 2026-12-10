"""RF-USR-05: roles administrador, contador/operador y contribuyente (solo consulta), en rutas y menú."""
import re

from sqlalchemy import select, update
from starlette.testclient import TestClient

from app.database import SessionLocal, get_db
from app.main import app
from app.models.usuario import Usuario
from tests.ayudas import (CLAVE, crear_contribuyente, datos_contribuyente, entrar, enviar, nuevo_cliente, token)

TODAS = ["/panel", "/contribuyentes", "/sincronizacion-sri", "/documentos", "/facturas-escaneadas",
         "/registro-manual", "/reportes", "/configuracion"]
SOLO_ADMIN = ["/configuracion/usuarios", "/configuracion/auditoria"]


def _menu(html):
    return re.findall(r'<a href="(/[a-z-]+)" class="', html)


def test_administrador_y_contador_ven_todo_el_menu():
    for rol in ("administrador", "contador"):
        c = entrar(rol)
        assert _menu(c.get("/panel").text) == TODAS, rol
        for ruta in TODAS:
            assert c.get(ruta).status_code == 200, (rol, ruta)


def test_contribuyente_solo_ve_su_menu_y_las_demas_rutas_dan_403():
    c = entrar("contribuyente")
    assert _menu(c.get("/panel").text) == ["/panel", "/contribuyentes", "/documentos", "/reportes"]
    for ruta in ["/panel", "/contribuyentes", "/documentos", "/reportes"]:
        assert c.get(ruta).status_code == 200, ruta
    for ruta in ["/sincronizacion-sri", "/facturas-escaneadas", "/registro-manual", "/configuracion",
                 "/configuracion/parametros", "/contribuyentes/nuevo"] + SOLO_ADMIN:
        r = c.get(ruta)
        assert r.status_code == 403 and "Acceso denegado" in r.text, ruta


def test_contribuyente_es_de_solo_consulta():
    contador = entrar("contador")
    t = entrar("contribuyente")
    cid = crear_contribuyente(contador, nombre="Visible Para Titular SA", correo_titular=t.correo)
    crear_contribuyente(contador, nombre="Ajeno A Titular SA")
    html = t.get("/contribuyentes").text
    assert "Visible Para Titular SA" in html and "Ajeno A Titular SA" not in html
    assert "Nuevo contribuyente" not in html and "Editar" not in html
    # Ninguna modificación está permitida
    assert enviar(t, "/contribuyentes", **datos_contribuyente()).status_code == 403
    assert enviar(t, f"/contribuyentes/{cid}", **datos_contribuyente()).status_code == 403
    assert enviar(t, f"/contribuyentes/{cid}/eliminar").status_code == 403
    assert t.get(f"/contribuyentes/{cid}/exportar").status_code == 403
    assert enviar(t, "/configuracion/openai", token="sk-proj-1234567890abcdef").status_code == 403


def test_contador_no_accede_a_administracion():
    c = entrar("contador")
    for ruta in SOLO_ADMIN:
        assert c.get(ruta).status_code == 403, ruta
    assert enviar(c, "/configuracion/parametros/categorias", nombre="Nueva").status_code == 403
    assert enviar(c, "/configuracion/parametros/iva", porcentaje="12").status_code == 403
    assert enviar(c, "/configuracion/usuarios/1/rol", rol="administrador").status_code == 403
    html = c.get("/configuracion").text
    assert "Usuarios y roles" not in html and "Bitácora" not in html


def test_sin_sesion_las_rutas_nuevas_redirigen_al_login():
    c = nuevo_cliente()
    for ruta in ["/contribuyentes", "/contribuyentes/nuevo", "/configuracion", "/configuracion/parametros",
                 "/configuracion/usuarios", "/configuracion/auditoria", "/contribuyentes/1/exportar"]:
        r = c.get(ruta)
        assert r.status_code == 303 and r.headers["location"] == "/login", ruta


def test_administrador_cambia_roles_y_el_cambio_se_aplica():
    admin = entrar("administrador")
    otro = entrar("contador")
    with SessionLocal() as db:
        uid = db.scalar(select(Usuario.id).where(Usuario.correo == otro.correo))
    assert "Usuarios y roles" in admin.get("/configuracion/usuarios").text
    r = enviar(admin, f"/configuracion/usuarios/{uid}/rol", rol="contribuyente")
    assert "Rol actualizado" in admin.get(r.headers["location"]).text
    assert otro.get("/configuracion").status_code == 403  # ya no es contador
    assert enviar(admin, f"/configuracion/usuarios/{uid}/rol", rol="superusuario").status_code == 303
    with SessionLocal() as db:
        assert db.get(Usuario, uid).rol == "contribuyente"


def test_no_se_puede_quitar_al_ultimo_administrador():
    admin = entrar("administrador")
    with SessionLocal() as db:
        yo = db.scalar(select(Usuario.id).where(Usuario.correo == admin.correo))
        db.execute(update(Usuario).where(Usuario.rol == "administrador", Usuario.id != yo).values(rol="contador"))
        db.commit()
    r = enviar(admin, f"/configuracion/usuarios/{yo}/rol", rol="contador")
    assert "al menos un administrador" in admin.get(r.headers["location"]).text
    with SessionLocal() as db:
        assert db.get(Usuario, yo).rol == "administrador"


def test_el_primer_usuario_registrado_es_administrador_y_los_demas_contador(tmp_path):
    from app.database import Base
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.migraciones import aplicar_migraciones

    url = f"sqlite:///{tmp_path}/vacia.db"
    aplicar_migraciones(url)
    motor = create_engine(url, connect_args={"check_same_thread": False})
    Sesion = sessionmaker(bind=motor, autoflush=False, expire_on_commit=False)

    def get_db_temporal():
        with Sesion() as db:
            yield db

    app.dependency_overrides[get_db] = get_db_temporal
    try:
        for correo in ("primero@ejemplo.com", "segundo@ejemplo.com"):
            c = TestClient(app, follow_redirects=False)
            tk = re.search(r'name="csrf" value="([^"]+)"', c.get("/registro").text).group(1)
            r = c.post("/registro", data={"nombre": "Persona Prueba", "correo": correo, "contrasena": CLAVE,
                                           "confirmar": CLAVE, "csrf": tk})
            assert r.status_code == 303
        with Sesion() as db:
            roles = {u.correo: u.rol for u in db.scalars(select(Usuario))}
        assert roles == {"primero@ejemplo.com": "administrador", "segundo@ejemplo.com": "contador"}
    finally:
        app.dependency_overrides.clear()
        motor.dispose()
