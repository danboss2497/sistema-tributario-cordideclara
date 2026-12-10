"""RF-SEG-01: bitácora de auditoría (append-only) y borrado lógico (RN-07)."""
import pytest
from sqlalchemy import select

from app.database import SessionLocal
from app.models.auditoria import Auditoria
from app.models.usuario import Usuario
from tests.ayudas import CLAVE, crear_contribuyente, crear_usuario, entrar, enviar, nuevo_cliente
import re


def _acciones(**filtro):
    with SessionLocal() as db:
        q = select(Auditoria).order_by(Auditoria.id)
        for k, v in filtro.items():
            q = q.where(getattr(Auditoria, k) == v)
        return [(a.accion, a.entidad, a.entidad_id, a.usuario_id) for a in db.scalars(q)]


def _uid(correo):
    with SessionLocal() as db:
        return db.scalar(select(Usuario.id).where(Usuario.correo == correo))


def test_login_logout_y_fallos_quedan_registrados():
    correo = crear_usuario("contador")
    c = nuevo_cliente()
    tk = lambda: re.search(r'name="csrf" value="([^"]+)"', c.get("/login").text).group(1)  # noqa: E731
    c.post("/login", data={"correo": correo, "contrasena": "Mala12345", "csrf": tk()})
    c.post("/login", data={"correo": correo, "contrasena": CLAVE, "csrf": tk()})
    uid = _uid(correo)
    c.post("/logout", data={"csrf": re.search(r'name="csrf" value="([^"]+)"', c.get("/panel").text).group(1)})
    acciones = [a[0] for a in _acciones(usuario_id=uid)]
    assert acciones == ["login.fallido", "login.ok", "logout"]


def test_bloqueo_por_intentos_queda_registrado():
    correo = crear_usuario("contador")
    c = nuevo_cliente()
    for _ in range(3):  # MAX_FAILED_ATTEMPTS=3 en pruebas
        tk = re.search(r'name="csrf" value="([^"]+)"', c.get("/login").text).group(1)
        c.post("/login", data={"correo": correo, "contrasena": "Mala12345", "csrf": tk})
    assert "login.bloqueo_cuenta" in [a[0] for a in _acciones(usuario_id=_uid(correo))]


def test_cada_cambio_deja_quien_que_y_cuando():
    c = entrar("contador")
    cid = crear_contribuyente(c)
    enviar(c, f"/contribuyentes/{cid}", identificacion="1712345678001", nombre="Otro Nombre SA", tipo="juridica",
           activo="on", correo_titular="")
    enviar(c, f"/contribuyentes/{cid}/eliminar")
    uid = _uid(c.correo)
    mias = [(a[0]) for a in _acciones(entidad_id=str(cid), entidad="contribuyente")]
    assert mias == ["contribuyente.crear", "contribuyente.modificar", "contribuyente.eliminar"]
    with SessionLocal() as db:
        for a in db.scalars(select(Auditoria).where(Auditoria.entidad_id == str(cid), Auditoria.entidad == "contribuyente")):
            assert a.usuario_id == uid and a.fecha is not None and a.ip


def test_la_bitacora_no_se_puede_modificar_ni_borrar():
    c = entrar("contador")
    crear_contribuyente(c)
    with SessionLocal() as db:
        fila = db.scalars(select(Auditoria).order_by(Auditoria.id.desc())).first()
        fila.detalle = "alterado"
        with pytest.raises(PermissionError):
            db.commit()
        db.rollback()
        db.delete(db.scalars(select(Auditoria).order_by(Auditoria.id.desc())).first())
        with pytest.raises(PermissionError):
            db.commit()
        db.rollback()


def test_el_administrador_ve_la_bitacora_y_puede_filtrar():
    c = entrar("contador")
    crear_contribuyente(c)
    admin = entrar("administrador")
    html = admin.get("/configuracion/auditoria").text
    assert "contribuyente.crear" in html and "login.ok" in html
    filtrado = admin.get("/configuracion/auditoria?accion=contribuyente.crear").text
    assert "contribuyente.crear" in filtrado and "login.ok" not in filtrado
    assert admin.get("/configuracion/auditoria?pagina=-4&accion=%25_%27").status_code == 200  # entradas raras no rompen
    assert c.get("/configuracion/auditoria").status_code == 403
