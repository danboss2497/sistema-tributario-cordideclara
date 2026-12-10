"""RF-USR-02: contribuyentes por usuario, con validación, aislamiento y borrado lógico."""
from sqlalchemy import select

from app.database import SessionLocal
from app.models.auditoria import Auditoria
from app.models.contribuyente import Contribuyente
from tests.ayudas import crear_contribuyente, datos_contribuyente, entrar, enviar, ruc_nuevo


def _bd(cid):
    with SessionLocal() as db:
        return db.get(Contribuyente, cid)


def test_crear_ruc_y_cedula_aparecen_en_la_lista():
    c = entrar("contador")
    ruc = ruc_nuevo()
    cid = crear_contribuyente(c, identificacion=ruc, nombre="  Comercial   Andina S.A. ")
    ced = "0923456789"
    crear_contribuyente(c, identificacion=ced, nombre="Mora Salas Ana Lucía", tipo="natural")
    html = c.get("/contribuyentes").text
    assert ruc in html and ced in html and "Comercial Andina S.A." in html  # espacios normalizados
    assert "Persona jurídica" in html and "Persona natural" in html
    assert _bd(cid).usuario_id is not None


def test_validaciones_de_identificacion_nombre_y_tipo():
    c = entrar("contador")
    casos = [
        (dict(identificacion="12345"), "10 dígitos o un RUC de 13"),
        (dict(identificacion="17123456ab"), "solo números"),
        (dict(identificacion="9912345678"), "provincia válida"),
        (dict(identificacion="1712345678000"), "no puede terminar en 000"),
        (dict(nombre="ab"), "razón social"),
        (dict(tipo="otro"), "tipo de contribuyente"),
        (dict(identificacion="1712345678", tipo="juridica"), "persona natural"),
        (dict(correo_titular="no-es-correo"), "correo electrónico válido"),
    ]
    for cambios, esperado in casos:
        r = enviar(c, "/contribuyentes", **datos_contribuyente(**cambios))
        assert r.status_code == 400 and esperado in r.text, (cambios, esperado)


def test_identificacion_repetida_solo_por_usuario():
    a, b = entrar("contador"), entrar("contador")
    ruc = ruc_nuevo()
    crear_contribuyente(a, identificacion=ruc)
    r = enviar(a, "/contribuyentes", **datos_contribuyente(identificacion=ruc))
    assert r.status_code == 400 and "Ya registró" in r.text
    crear_contribuyente(b, identificacion=ruc)  # otro usuario sí puede


def test_editar_y_datos_inactivos():
    c = entrar("contador")
    cid = crear_contribuyente(c)
    r = enviar(c, f"/contribuyentes/{cid}", **datos_contribuyente(nombre="Nuevo Nombre SA", activo=""))
    assert r.status_code == 303
    x = _bd(cid)
    assert x.nombre == "Nuevo Nombre SA" and x.activo is False
    assert "Inactivo" in c.get("/contribuyentes").text


def test_cada_usuario_ve_solo_los_suyos_y_no_puede_tocar_ajenos():
    a, b = entrar("contador"), entrar("contador")
    cid = crear_contribuyente(a, nombre="Solo De A SA")
    assert "Solo De A SA" not in b.get("/contribuyentes").text
    assert b.get(f"/contribuyentes/{cid}/editar").status_code == 404
    assert enviar(b, f"/contribuyentes/{cid}", **datos_contribuyente()).status_code == 404
    assert enviar(b, f"/contribuyentes/{cid}/eliminar").status_code == 404
    assert enviar(b, f"/contribuyentes/{cid}/credenciales", usuario_sri="x1234", clave_sri="y").status_code == 404
    assert b.get(f"/contribuyentes/{cid}/exportar").status_code == 404
    assert _bd(cid).eliminado_en is None
    admin = entrar("administrador")
    assert "Solo De A SA" in admin.get("/contribuyentes").text  # el administrador ve todos


def test_eliminar_es_borrado_logico_y_queda_en_bitacora():
    c = entrar("contador")
    cid = crear_contribuyente(c, nombre="Para Borrar SA")
    assert enviar(c, f"/contribuyentes/{cid}/eliminar").status_code == 303
    x = _bd(cid)
    assert x is not None and x.eliminado_en is not None and x.eliminado_por is not None  # se conserva (RN-07)
    assert "Para Borrar SA" not in c.get("/contribuyentes").text
    assert c.get(f"/contribuyentes/{cid}/editar").status_code == 404
    with SessionLocal() as db:
        acciones = {a.accion for a in db.scalars(select(Auditoria).where(Auditoria.entidad_id == str(cid)))}
    assert {"contribuyente.crear", "contribuyente.eliminar"} <= acciones


def test_nombre_con_html_se_escapa():
    c = entrar("contador")
    crear_contribuyente(c, nombre="<script>alert(1)</script> SA")
    html = c.get("/contribuyentes").text
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html


def test_csrf_obligatorio_en_formularios():
    c = entrar("contador")
    r = c.post("/contribuyentes", data=datos_contribuyente())
    assert r.status_code == 403
