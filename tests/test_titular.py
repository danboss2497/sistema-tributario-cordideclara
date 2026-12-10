"""RF-SEG-06: exportar o eliminar los datos y credenciales de un titular."""
import json

from sqlalchemy import select, text

from app.database import SessionLocal
from app.models.auditoria import Auditoria
from app.models.contribuyente import Consentimiento, Contribuyente
from tests.ayudas import crear_contribuyente, entrar, enviar, ruc_nuevo

USUARIO_SRI = "usuario.sri.titular"
CLAVE_SRI = "ClaveSriTitular#99"


def _preparar():
    c = entrar("contador")
    ruc = ruc_nuevo()
    cid = crear_contribuyente(c, identificacion=ruc, nombre="Titular Con Datos SA", correo_titular="titular@ejemplo.com")
    enviar(c, f"/contribuyentes/{cid}/credenciales", acepta_consentimiento="on", usuario_sri=USUARIO_SRI, clave_sri=CLAVE_SRI)
    return c, cid, ruc


def test_exportar_entrega_los_datos_pero_no_los_secretos():
    c, cid, ruc = _preparar()
    r = c.get(f"/contribuyentes/{cid}/exportar")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    datos = json.loads(r.text)
    assert datos["contribuyente"]["identificacion"] == ruc and datos["contribuyente"]["nombre"] == "Titular Con Datos SA"
    assert datos["credenciales_sri"]["guardadas"] is True
    assert datos["consentimientos"][0]["version_texto"] and datos["consentimientos"][0]["revocado_en"] is None
    assert USUARIO_SRI not in r.text and CLAVE_SRI not in r.text
    with SessionLocal() as db:
        assert "titular.exportar" in [a.accion for a in db.scalars(select(Auditoria).where(Auditoria.entidad_id == str(cid)))]


def test_eliminar_datos_exige_confirmacion():
    c, cid, _ = _preparar()
    for confirmar in ("", "eliminar", "no"):
        r = enviar(c, f"/contribuyentes/{cid}/eliminar-datos", confirmar=confirmar)
        assert "escriba la palabra ELIMINAR" in c.get(r.headers["location"]).text
    with SessionLocal() as db:
        x = db.get(Contribuyente, cid)
        assert x.nombre == "Titular Con Datos SA" and x.eliminado_en is None and x.credencial is not None


def test_eliminar_datos_borra_credenciales_y_anonimiza_pero_conserva_la_auditoria():
    c, cid, ruc = _preparar()
    r = enviar(c, f"/contribuyentes/{cid}/eliminar-datos", confirmar="ELIMINAR")
    assert r.status_code == 303 and r.headers["location"] == "/contribuyentes"
    with SessionLocal() as db:
        x = db.get(Contribuyente, cid)
        assert x.identificacion == "ELIMINADO" and "Titular Con Datos" not in x.nombre and x.correo_titular is None
        assert x.eliminado_en is not None and x.credencial is None and x.activo is False
        assert db.execute(text("SELECT COUNT(*) FROM credenciales_sri WHERE contribuyente_id=:i"), {"i": cid}).scalar() == 0
        cons = db.scalars(select(Consentimiento).where(Consentimiento.contribuyente_id == cid)).all()
        assert cons and all(k.revocado_en is not None for k in cons)
        bitacora = " ".join(f"{a.accion} {a.detalle}" for a in db.scalars(select(Auditoria)))
        assert "titular.eliminar_datos" in bitacora and ruc not in bitacora  # sin datos personales en la bitácora
    assert "Titular Con Datos SA" not in c.get("/contribuyentes").text
    assert c.get(f"/contribuyentes/{cid}/exportar").status_code == 404


def test_otro_usuario_no_puede_exportar_ni_eliminar_los_datos_de_un_titular_ajeno():
    _, cid, _ = _preparar()
    otro = entrar("contador")
    assert otro.get(f"/contribuyentes/{cid}/exportar").status_code == 404
    assert enviar(otro, f"/contribuyentes/{cid}/eliminar-datos", confirmar="ELIMINAR").status_code == 404
