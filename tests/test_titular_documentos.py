"""RF-SEG-06 con documentos: el titular puede exportar sus comprobantes y pedir su eliminación."""
import json

from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models.documento import Documento
from tests.ayudas import entrar, enviar, token
from tests.ayudas_sri import PROVEEDOR, contribuyente_con_credenciales, factura


def _con_documento():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    clave, xml = factura(ruc)
    c.post("/sincronizacion-sri/xml", data={"contribuyente_id": str(cid), "csrf": token(c)},
           files=[("archivos", ("f.xml", xml, "text/xml"))])
    with SessionLocal() as db:
        d = db.scalar(select(Documento).where(Documento.contribuyente_id == cid))
    return c, cid, ruc, clave, d


def test_la_exportacion_del_titular_incluye_sus_documentos_sin_los_archivos():
    c, cid, ruc, clave, d = _con_documento()
    datos = json.loads(c.get(f"/contribuyentes/{cid}/exportar").text)
    [doc] = datos["documentos"]
    assert doc["clave_acceso"] == clave and doc["emisor_razon_social"] == PROVEEDOR[1] and doc["total"] == "6.53"
    assert "xml_archivo" not in json.dumps(datos)


def test_eliminar_datos_del_titular_borra_archivos_originales_y_anonimiza_los_documentos():
    c, cid, ruc, clave, d = _con_documento()
    archivo = settings.FILES_DIR / d.xml_archivo
    assert archivo.exists()
    r = enviar(c, f"/contribuyentes/{cid}/eliminar-datos", confirmar="ELIMINAR")
    assert r.status_code == 303
    assert not archivo.exists()                                               # el XML con nombres y direcciones ya no está
    with SessionLocal() as db:
        x = db.get(Documento, d.id)
        assert x.eliminado_en is not None and x.xml_archivo is None and x.ride_archivo is None
        assert x.receptor_identificacion == "ELIMINADO" and "Comercial Andina" not in (x.receptor_nombre or "")
        assert x.emisor_razon_social == PROVEEDOR[1]                           # los datos del proveedor no son del titular
    assert PROVEEDOR[1] not in c.get("/documentos").text                      # y ya no se listan
