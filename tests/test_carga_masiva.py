"""RNF de rendimiento (§6.3): una carga grande por «Cargar XML» no se rechaza por cantidad de archivos."""
import sqlite3
from datetime import date

import httpx

from app.config import settings
from app.modules.sri import servicio_web, sincronizacion
from tests.ayudas import entrar, token
from tests.ayudas_ia import escenario
from tests.ayudas_sri import (Estado, PortalFalso, contribuyente_con_credenciales, factura, ids_documentos, sync)
from tests.test_sri_claves import _autorizado


def test_mas_de_mil_archivos_en_una_carga_se_admiten():
    """La pantalla promete hasta 5000 archivos (p. ej. 600 XML con su PDF son 1200)."""
    c, cid, ruc = escenario()
    _, xml = factura(ruc)
    archivos = [("archivos", ("uno.xml", xml))] + [("archivos", (f"{i}.pdf", b"%PDF-1.4")) for i in range(1100)]
    r = c.post("/sincronizacion-sri/xml", data={"csrf": token(c), "contribuyente_id": str(cid)}, files=archivos)
    assert r.status_code == 303, r.text
    assert len(ids_documentos(cid)) == 1


# ------------------------------------------------------------------ la app sigue escribiendo mientras se descarga
def _otro_puede_escribir() -> bool:
    """¿Podría guardar algo otra persona ahora mismo? (SQLite admite un solo escritor a la vez)."""
    otra = sqlite3.connect(settings.DATABASE_URL.removeprefix("sqlite:///"), timeout=0.05)
    try:
        otra.execute("BEGIN IMMEDIATE")
        otra.rollback()
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        otra.close()


def test_mientras_se_espera_al_sri_por_claves_la_base_no_queda_tomada(monkeypatch):
    c, cid, ruc = escenario()
    facturas = dict(factura(ruc, con_sobre=False) for _ in range(3))
    libre = []

    def atender(peticion: httpx.Request):
        libre.append(_otro_puede_escribir())
        clave = peticion.content.decode().split("<claveAccesoComprobante>")[1][:49]
        return httpx.Response(200, content=_autorizado(clave, facturas[clave]))

    monkeypatch.setattr(servicio_web, "crear_cliente", lambda: httpx.Client(transport=httpx.MockTransport(atender)))
    monkeypatch.setattr(settings, "SRI_WS_PAUSA_SEGUNDOS", 0)
    c.post("/sincronizacion-sri/claves",
           data={"csrf": token(c), "contribuyente_id": str(cid), "claves": "\n".join(facturas)})
    assert len(ids_documentos(cid)) == 3 and libre == [True, True, True]


def test_mientras_se_descarga_del_portal_la_base_no_queda_tomada():
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    libre = []

    class Portal(PortalFalso):
        def _xml(self, xml):
            def f():
                libre.append(_otro_puede_escribir())
                return xml
            return f

    comprobantes = []
    for _ in range(3):
        clave, xml = factura(ruc)
        comprobantes.append((clave, "compras", date(2026, 11, 3), xml, None))
    estado = Estado(comprobantes)
    sincronizacion.ejecutar(sync(cid), lambda: Portal(estado))
    assert len(ids_documentos(cid)) == 3 and libre == [True, True, True]
