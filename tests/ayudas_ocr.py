"""Ayudas de las pruebas de facturas escaneadas: visión y OCR SIMULADOS, y facturas sintéticas."""
import itertools
import json

import httpx
import pytest
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models.auditoria import Auditoria
from app.models.documento import Documento
from app.models.escaneo import Escaneo, EscaneoVersion
from app.modules.ia import cliente
from app.modules.ocr import tesseract
from app.modules.ocr.vision import ConfianzaCampos
from scripts import generar_ejemplos_ocr as ejemplos_ocr
from tests.ayudas import token
from tests.ayudas_ia import CLAVE_FALSA, IAFalsa, escenario

_sec = itertools.count(700000)


def factura(ruc_cliente: str, **cambios) -> ejemplos_ocr.FacturaSintetica:
    """Factura sintética de compra, con número distinto cada vez (12.60 + 1.89 = 14.49)."""
    cambios.setdefault("secuencial", next(_sec))
    return ejemplos_ocr.FacturaSintetica(cliente_id=ruc_cliente, **cambios)


def respuesta_de(f: ejemplos_ocr.FacturaSintetica, **cambios) -> dict:
    """Lo que devolvería la visión al leer `f` correctamente."""
    r = {"legible": True, "motivo_ilegible": None, "emisor_ruc": f.ruc, "emisor_razon_social": f.razon,
         "numero": f.numero, "fecha_emision": f.fecha.isoformat(), "numero_autorizacion": f.clave,
         "clave_acceso": f.clave, "receptor_identificacion": f.cliente_id, "receptor_nombre": f.cliente,
         "items": [{"descripcion": d, "cantidad": float(c), "precio_unitario": float(p), "subtotal": float(s)}
                   for (d, c, p), s in zip(f.lineas, f.subtotales())],
         "subtotal": float(f.subtotal), "iva": float(f.iva), "ice": None, "propina": None,
         "emisor_actividad": None, "total": float(f.total), "forma_pago": f.forma_pago,
         "confianza": 0.93, "confianza_campos": {c: 0.95 for c in ConfianzaCampos.model_fields}}
    r.update(cambios)
    return r


def formulario(f: ejemplos_ocr.FacturaSintetica, **cambios) -> dict:
    """Lo que enviaría la pantalla de revisión con los datos correctos."""
    d = {"operacion": "compra", "emisor_ruc": f.ruc, "emisor_razon_social": f.razon, "numero": f.numero,
         "fecha_emision": f.fecha.isoformat(), "numero_autorizacion": f.clave, "clave_acceso": f.clave,
         "receptor_identificacion": f.cliente_id, "receptor_nombre": f.cliente, "subtotal": str(f.subtotal),
         "iva": str(f.iva), "total": str(f.total), "forma_pago": f.forma_pago,
         "linea_descripcion": [x[0] for x in f.lineas], "linea_cantidad": [x[1] for x in f.lineas],
         "linea_precio_unitario": [x[2] for x in f.lineas], "linea_subtotal": [str(s) for s in f.subtotales()],
         "accion": "guardar"}
    d.update(cambios)
    return d


class IAOCRFalsa(IAFalsa):
    """Atiende las dos clases de petición: la lectura por visión y la clasificación (esta, como `IAFalsa`)."""

    def __init__(self):
        super().__init__()
        self.visiones: list[dict] = []          # cuerpos enviados a la visión
        self.lecturas: list = []                # respuestas de visión a usar, en orden (dict, str, "timeout", código)
        self.por_defecto: dict | None = None
        self.tokens_vision = (3000, 700)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        cuerpo = json.loads(request.content)
        if cuerpo["text"]["format"]["name"] != "factura_escaneada":
            return super().__call__(request)
        self.visiones.append(cuerpo)
        paso = self.lecturas.pop(0) if self.lecturas else self.por_defecto
        assert paso is not None, "La prueba no esperaba una llamada a la visión."
        if paso == "timeout":
            raise httpx.ReadTimeout("tiempo", request=request)
        if isinstance(paso, int):
            return httpx.Response(paso, json={"error": {"code": "x", "message": "detalle interno del proveedor"}})
        return self.respuesta(paso if isinstance(paso, str) else json.dumps(paso), self.tokens_vision)


@pytest.fixture()
def vision(monkeypatch):
    falsa = IAOCRFalsa()
    monkeypatch.setattr(cliente, "TRANSPORTE", httpx.MockTransport(falsa))
    monkeypatch.setattr(cliente, "ESPERAR", falsa.esperas.append)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", CLAVE_FALSA)
    return falsa


@pytest.fixture()
def tesseract_falso(monkeypatch):
    """Simula un OCR local: `texto` es lo que «lee»; `usos` cuenta las veces."""
    class Falso:
        texto, usos = "", 0

        def leer(self, imagenes):
            self.usos += 1
            return self.texto
    falso = Falso()
    monkeypatch.setattr(tesseract, "ejecutable", lambda: "tesseract-falso")
    monkeypatch.setattr(tesseract, "leer", falso.leer)
    return falso


# ------------------------------------------------------------------ acciones
def subir(c, cid: int, *archivos: tuple[str, bytes], autorizo: bool = True, **extra):
    """Carga por el formulario. `archivos`: (nombre, contenido)."""
    datos = {"contribuyente_id": str(cid), "csrf": token(c), **extra}
    if autorizo:
        datos["autorizo_ia"] = "on"
    return c.post("/facturas-escaneadas", data=datos,
                  files=[("archivos", (nombre, contenido)) for nombre, contenido in archivos])


def subir_uno(c, cid: int, nombre: str, contenido: bytes, **kwargs) -> int:
    r = subir(c, cid, (nombre, contenido), **kwargs)
    assert r.status_code == 303, r.text
    return int(r.headers["location"].rsplit("/", 1)[1])


def leida(vision_falsa: IAOCRFalsa, **cambios_factura):
    """Escenario completo: (cliente, id contribuyente, id escaneo, factura) con una foto ya leída por la visión."""
    c, cid, ruc = escenario()
    f = factura(ruc, **cambios_factura)
    vision_falsa.lecturas.append(respuesta_de(f))
    eid = subir_uno(c, cid, "foto.jpg", ejemplos_ocr.en_bytes(ejemplos_ocr.imagen(f), "JPEG"))
    return c, cid, eid, f


def accion(c, eid: int, nombre: str, **datos):
    datos["csrf"] = token(c)
    return c.post(f"/facturas-escaneadas/{eid}/{nombre}", data=datos)


def validar(c, eid: int, f, **cambios):
    return accion(c, eid, "guardar", **formulario(f, accion="validar", **cambios))


# ------------------------------------------------------------------ consultas
def escaneo(eid: int) -> Escaneo:
    with SessionLocal() as db:
        return db.get(Escaneo, eid)


def datos_de(eid: int) -> dict:
    return json.loads(escaneo(eid).datos)


def versiones(eid: int) -> list[EscaneoVersion]:
    with SessionLocal() as db:
        return list(db.scalars(select(EscaneoVersion).where(EscaneoVersion.escaneo_id == eid)
                               .order_by(EscaneoVersion.id)))


def del_contribuyente(cid: int) -> tuple[list[Escaneo], list[Documento]]:
    with SessionLocal() as db:
        return (list(db.scalars(select(Escaneo).where(Escaneo.contribuyente_id == cid).order_by(Escaneo.id))),
                list(db.scalars(select(Documento).where(Documento.contribuyente_id == cid).order_by(Documento.id))))


def bitacora(eid: int) -> list[Auditoria]:
    with SessionLocal() as db:
        return list(db.scalars(select(Auditoria).where(Auditoria.entidad == "escaneo",
                                                       Auditoria.entidad_id == str(eid)).order_by(Auditoria.id)))
