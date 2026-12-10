"""Ayudas de las pruebas de IA: una OpenAI falsa (httpx.MockTransport) y comprobantes ya importados.

Ninguna prueba llama a la API real (además, conftest bloquea cualquier conexión a openai.com).
"""
import itertools
import json
from datetime import date

import httpx
import pytest
from sqlalchemy import func, select

from app.config import settings
from app.database import SessionLocal
from app.models.contribuyente import Contribuyente
from app.models.documento import Documento
from app.models.ia import Clasificacion, ColaIA, ConsumoIA
from app.models.usuario import Usuario, ahora
from app.modules.documentos import servicio as docs
from app.modules.ia import cliente, servicio
from tests.ayudas import crear_contribuyente, entrar, ruc_nuevo
from tests.ayudas_sri import factura, nota_credito, numero_de

CLAVE_FALSA = "sk-clave-falsa-de-pruebas-0123456789abcdef"
_prov = itertools.count(1)
_sec = itertools.count(1)


def proveedor_nuevo(nombre: str = "Supermercados La Estrella S.A.") -> tuple[str, str]:
    return f"17{90000000 + next(_prov):08d}001", nombre


class IAFalsa:
    """Responde como la API «Responses». Por defecto clasifica todo en la primera categoría permitida con 0.95.

    - `por_palabra`: {palabra de la descripción: (índice de categoría, confianza)}
    - `guion`: respuestas especiales que se consumen en orden antes de volver a la normal:
      ("estado", 429, cuerpo, cabeceras) | "timeout" | "red" | ("texto", str) | ("cuerpo", dict) | función(request)
    """
    def __init__(self):
        self.peticiones: list[httpx.Request] = []
        self.guion: list = []
        self.por_palabra: dict[str, tuple[int, float]] = {}
        self.esperas: list[float] = []
        self.tokens = (500, 100)

    # --- lo que se envió
    @property
    def llamadas(self) -> int:
        return len(self.peticiones)

    def cuerpo(self, i: int = -1) -> dict:
        return json.loads(self.peticiones[i].content)

    def carga(self, i: int = -1) -> dict:
        return json.loads(self.cuerpo(i)["input"])

    # --- respuestas
    @staticmethod
    def respuesta(texto: str, tokens=(500, 100), estado: str = "completed") -> httpx.Response:
        return httpx.Response(200, json={
            "status": estado,
            "output": [{"type": "message", "role": "assistant",
                        "content": [{"type": "output_text", "text": texto}]}],
            "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1]}})

    def normal(self, request: httpx.Request) -> httpx.Response:
        cuerpo = json.loads(request.content)
        categorias = cuerpo["text"]["format"]["schema"]["properties"]["items"]["items"]["properties"]["categoria"]["enum"]
        salida = []
        for it in json.loads(cuerpo["input"])["items"]:
            indice, confianza = next((v for k, v in self.por_palabra.items() if k.lower() in it["descripcion"].lower()),
                                     (0, 0.95))
            salida.append({"n": it["n"], "categoria": categorias[indice], "confianza": confianza,
                           "justificacion": f"Motivo para el ítem {it['n']}."})
        return self.respuesta(json.dumps({"items": salida}), self.tokens)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.peticiones.append(request)
        paso = self.guion.pop(0) if self.guion else None
        if paso is None:
            return self.normal(request)
        if paso == "timeout":
            raise httpx.ReadTimeout("tiempo", request=request)
        if paso == "red":
            raise httpx.ConnectError("sin red", request=request)
        if callable(paso):
            return paso(request)
        if paso[0] == "texto":
            return self.respuesta(paso[1])
        if paso[0] == "cuerpo":
            return httpx.Response(200, json=paso[1])
        _, codigo, cuerpo, cabeceras = (*paso, {}, {})[:4]
        return httpx.Response(codigo, json=cuerpo, headers=cabeceras)


@pytest.fixture()
def ia(monkeypatch):
    falsa = IAFalsa()
    monkeypatch.setattr(cliente, "TRANSPORTE", httpx.MockTransport(falsa))
    monkeypatch.setattr(cliente, "ESPERAR", falsa.esperas.append)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", CLAVE_FALSA)
    return falsa


# ------------------------------------------------------------------ datos
def categorias() -> list[tuple[int, str]]:
    """Categorías activas (id, nombre), en el orden en que se ofrecen a la IA."""
    with SessionLocal() as db:
        return [(c.id, c.nombre) for c in servicio.categorias_activas(db)]


def escenario(nombre: str = "Comercial Andina S.A.", tipo: str = "juridica"):
    """(cliente con sesión, id del contribuyente, RUC)."""
    c = entrar("contador")
    ruc = ruc_nuevo()
    cid = crear_contribuyente(c, identificacion=ruc, nombre=nombre, tipo=tipo)
    return c, cid, ruc


def importar(c, cid: int, xml: bytes) -> int:
    with SessionLocal() as db:
        usuario = db.scalar(select(Usuario).where(Usuario.correo == c.correo))
        r = docs.importar_xml(db, db.get(Contribuyente, cid), xml, usuario_id=usuario.id, via="xml_manual")
        assert r.estado == "nuevo", r.mensaje
        db.commit()
        return r.documento.id


def nueva_factura(c, cid: int, ruc: str, lineas=None, proveedor=None, fecha=date(2026, 11, 3)) -> tuple[int, str]:
    """Importa una factura de compra y devuelve (id, número)."""
    clave, xml = factura(ruc, fecha=fecha, lineas=lineas, proveedor=proveedor or proveedor_nuevo(),
                         secuencial=500000 + next(_sec))
    return importar(c, cid, xml), numero_de(clave)


def nueva_nota(c, cid: int, ruc: str, numero_factura: str, proveedor) -> int:
    _, xml = nota_credito(ruc, numero_factura, proveedor=proveedor, secuencial=600000 + next(_sec))
    return importar(c, cid, xml)


def usuario_de(c) -> Usuario:
    with SessionLocal() as db:
        return db.scalar(select(Usuario).where(Usuario.correo == c.correo))


def doc(doc_id: int) -> Documento:
    from sqlalchemy.orm import selectinload
    with SessionLocal() as db:
        return db.scalar(select(Documento).where(Documento.id == doc_id)
                         .options(selectinload(Documento.items), selectinload(Documento.categoria)))


def marcar_eliminado(doc_id: int) -> None:
    """Borrado lógico directo en la base (desde la pantalla solo se eliminan los registros manuales)."""
    with SessionLocal() as db:
        d = db.get(Documento, doc_id)
        d.eliminado_en, d.eliminado_por = ahora(), 1
        db.commit()


def clas(doc_id: int) -> Clasificacion | None:
    with SessionLocal() as db:
        return db.scalar(select(Clasificacion).where(Clasificacion.documento_id == doc_id))


def en_cola(doc_id: int) -> ColaIA | None:
    with SessionLocal() as db:
        return db.scalar(select(ColaIA).where(ColaIA.documento_id == doc_id))


def consumos(c) -> list[ConsumoIA]:
    with SessionLocal() as db:
        return list(db.scalars(select(ConsumoIA).where(ConsumoIA.usuario_id == usuario_de(c).id).order_by(ConsumoIA.id)))


def contar(modelo, *condiciones) -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(modelo).where(*condiciones))
