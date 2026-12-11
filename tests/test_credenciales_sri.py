"""RF-USR-03, RF-SEG-02 y RF-SEG-03: credenciales del SRI cifradas, solo con consentimiento registrado."""
import logging

import pytest

from sqlalchemy import select, text

from app.config import settings
from app.database import SessionLocal
from app.models.auditoria import Auditoria
from app.models.contribuyente import Consentimiento, Contribuyente
from app.modules.usuarios import consentimiento as texto, contribuyentes as svc
from tests.ayudas import crear_contribuyente, entrar, enviar

USUARIO_SRI = "1712345678001"
CLAVE_SRI = "MiClaveSecretaSRI#2026"


def _guardar(c, cid, **extra):
    datos = {"usuario_sri": USUARIO_SRI, "clave_sri": CLAVE_SRI}
    datos.update(extra)
    return enviar(c, f"/contribuyentes/{cid}/credenciales", **datos)


def _filas_crudas(cid):
    with SessionLocal() as db:
        return db.execute(text("SELECT usuario_cifrado, clave_cifrada FROM credenciales_sri "
                               "WHERE contribuyente_id=:i"), {"i": cid}).fetchall()


def test_sin_consentimiento_no_se_guardan_credenciales():
    c = entrar("contador")
    cid = crear_contribuyente(c)
    r = _guardar(c, cid)
    assert r.status_code == 303
    assert "consentimiento explícito" in c.get(r.headers["location"]).text
    assert _filas_crudas(cid) == []
    with SessionLocal() as db:
        assert db.scalars(select(Consentimiento).where(Consentimiento.contribuyente_id == cid)).first() is None


def test_con_consentimiento_se_guardan_cifradas_y_se_registra_el_consentimiento():
    c = entrar("contador")
    cid = crear_contribuyente(c)
    r = _guardar(c, cid, acepta_consentimiento="on")
    assert "guardadas de forma cifrada" in c.get(r.headers["location"]).text
    filas = _filas_crudas(cid)
    assert len(filas) == 1
    for valor in filas[0]:  # RF-SEG-02: lo guardado NO es el texto original
        assert valor.startswith("gAAAA") and USUARIO_SRI not in valor and CLAVE_SRI not in valor
    with SessionLocal() as db:  # RF-SEG-03: fecha y versión del texto
        cons = db.scalars(select(Consentimiento).where(Consentimiento.contribuyente_id == cid)).one()
        assert cons.version_texto == texto.VERSION and cons.huella_texto == texto.HUELLA
        assert cons.aceptado_en is not None and cons.revocado_en is None
        cont = db.get(Contribuyente, cid)
        assert svc.leer_credenciales(cont) == (USUARIO_SRI, CLAVE_SRI)  # se pueden descifrar para uso interno
    # Nunca se muestran de vuelta
    html = c.get(f"/contribuyentes/{cid}/editar").text
    assert CLAVE_SRI not in html and USUARIO_SRI not in html and "Configuradas" in html
    assert "Configuradas" in c.get("/contribuyentes").text


def test_solo_consentimiento_queda_pendiente():
    c = entrar("contador")
    cid = crear_contribuyente(c)
    enviar(c, f"/contribuyentes/{cid}/credenciales", acepta_consentimiento="on")
    assert "Pendientes" in c.get("/contribuyentes").text
    # Con el consentimiento ya vigente, se pueden agregar credenciales después sin volver a marcar
    _guardar(c, cid)
    assert len(_filas_crudas(cid)) == 1


def test_credenciales_incompletas_no_guardan_nada_ni_el_consentimiento():
    c = entrar("contador")
    cid = crear_contribuyente(c)
    r = enviar(c, f"/contribuyentes/{cid}/credenciales", acepta_consentimiento="on", usuario_sri="ab", clave_sri="")
    assert "usuario del SRI" in c.get(r.headers["location"]).text
    assert _filas_crudas(cid) == []
    with SessionLocal() as db:
        assert db.scalars(select(Consentimiento).where(Consentimiento.contribuyente_id == cid)).first() is None


@pytest.mark.parametrize("usuario, valido", [("1712345678", True), ("1712345678001", True), ("17123456780011", False),
                                            ("171234567", False), ("usuario.sri.prueba", True), ("AB123456", True)])
def test_usuario_numerico_del_sri_debe_ser_cedula_o_ruc(usuario, valido):
    """Caso real (10/12/2026): se guardó un usuario de 14 dígitos y el SRI respondió «Usuario no encontrado»."""
    errores = svc.validar_credenciales(usuario, "clave")
    assert ("usuario_sri" not in errores) is valido
    if not valido:
        assert "10 dígitos" in errores["usuario_sri"] and "13" in errores["usuario_sri"]


def test_revocar_consentimiento_borra_credenciales():
    c = entrar("contador")
    cid = crear_contribuyente(c)
    _guardar(c, cid, acepta_consentimiento="on")
    enviar(c, f"/contribuyentes/{cid}/consentimiento/revocar")
    assert _filas_crudas(cid) == []
    assert "Sin consentimiento" in c.get("/contribuyentes").text
    with SessionLocal() as db:
        cons = db.scalars(select(Consentimiento).where(Consentimiento.contribuyente_id == cid)).one()
        assert cons.revocado_en is not None  # el registro se conserva como evidencia


def test_eliminar_solo_credenciales_deja_el_consentimiento():
    c = entrar("contador")
    cid = crear_contribuyente(c)
    _guardar(c, cid, acepta_consentimiento="on")
    enviar(c, f"/contribuyentes/{cid}/credenciales/eliminar")
    assert _filas_crudas(cid) == []
    assert "Pendientes" in c.get("/contribuyentes").text


def test_sin_clave_de_cifrado_falla_con_mensaje_claro(monkeypatch):
    c = entrar("contador")
    cid = crear_contribuyente(c)
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", "")
    r = _guardar(c, cid, acepta_consentimiento="on")
    assert r.status_code == 303  # no revienta con error 500
    assert "ENCRYPTION_KEY" in c.get(r.headers["location"]).text
    assert _filas_crudas(cid) == []


def test_los_secretos_no_aparecen_en_bitacora_ni_en_logs(caplog):
    c = entrar("contador")
    cid = crear_contribuyente(c)
    with caplog.at_level(logging.DEBUG):
        _guardar(c, cid, acepta_consentimiento="on")
        c.get(f"/contribuyentes/{cid}/editar")
    with SessionLocal() as db:
        texto_bitacora = " ".join(f"{a.accion} {a.detalle}" for a in db.scalars(select(Auditoria)))
    assert CLAVE_SRI not in texto_bitacora and USUARIO_SRI not in texto_bitacora
    assert CLAVE_SRI not in caplog.text and USUARIO_SRI not in caplog.text
    assert "credenciales_sri.guardar" in texto_bitacora


def test_el_rol_contribuyente_no_puede_guardar_credenciales():
    a = entrar("contador")
    cid = crear_contribuyente(a)
    t = entrar("contribuyente")
    assert enviar(t, f"/contribuyentes/{cid}/credenciales", usuario_sri=USUARIO_SRI, clave_sri=CLAVE_SRI,
                  acepta_consentimiento="on").status_code == 403
    assert _filas_crudas(cid) == []
