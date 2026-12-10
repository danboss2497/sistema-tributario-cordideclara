"""Ajustes contrastados con el PDF: criterios de la sección 3, RN-02, RF-DOC-05/RN-03, RF-USR-04 y RF-SEG-05."""
import os
import time
from decimal import Decimal

import httpx
from sqlalchemy import func, select

from app.config import settings
from app.database import SessionLocal
from app.models.auditoria import Auditoria
from app.models.contribuyente import Contribuyente
from app.models.documento import Documento
from app.models.usuario import Usuario
from app.modules import respaldo_auto
from app.modules.documentos import servicio as docs
from app.modules.documentos import totales
from app.modules.usuarios import openai_token
from tests.ayudas import entrar, enviar, ver
from tests.ayudas_ia import (CLAVE_FALSA, categorias, clas, doc, en_cola, escenario, ia, nueva_factura,  # noqa: F401
                             nueva_nota, proveedor_nuevo, usuario_de)
from tests.ayudas_sri import factura

TOKEN = "sk-token-personal-de-prueba-000000000000"


def _indice(nombre: str) -> int:
    return [n for _, n in categorias()].index(nombre)


def _id(nombre: str) -> int:
    return next(i for i, n in categorias() if n == nombre)


# ------------------------------------------------------------------ sección 3: categorías
def test_la_ia_recibe_los_criterios_de_las_categorias(ia):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    enviar(c, f"/documentos/{did}/clasificar")
    texto = ia.cuerpo()["instructions"]
    for parte in ("licores y el tabaco NO", "sector salud", "arte", "lujo", "parte de un viaje"):
        assert parte in texto, parte


def test_otros_no_deducible_queda_sujeto_a_revision_aunque_la_confianza_sea_alta(ia):
    c, cid, ruc = escenario()
    ia.por_palabra = {"whisky": (_indice("Otros / No deducible"), 0.99)}
    did, _ = nueva_factura(c, cid, ruc, lineas=[("Whisky 750 ml", 1, "20.00", 15)])
    enviar(c, f"/documentos/{did}/clasificar")
    assert (doc(did).estado, clas(did).estado) == ("requiere_revision", "requiere_revision")
    enviar(c, f"/documentos/{did}/validar")
    assert doc(did).estado == "requiere_revision"          # RN-04: primero lo revisa una persona
    enviar(c, f"/documentos/{did}/confirmar")
    enviar(c, f"/documentos/{did}/validar")
    assert doc(did).estado == "validado"


def test_las_categorias_sujetas_a_revision_son_configurables(ia, monkeypatch):
    monkeypatch.setattr(settings, "IA_CATEGORIAS_REVISION", "")
    c, cid, ruc = escenario()
    ia.por_palabra = {"varios": (_indice("Otros / No deducible"), 0.99)}
    did, _ = nueva_factura(c, cid, ruc, lineas=[("Varios", 1, "2.00", 0)])
    enviar(c, f"/documentos/{did}/clasificar")
    assert doc(did).estado == "clasificado"


# ------------------------------------------------------------------ RN-02: el XML del SRI prevalece
def _importar(cid, xml):
    with SessionLocal() as db:
        r = docs.importar_xml(db, db.get(Contribuyente, cid), xml, usuario_id=None, via="xml_manual")
        db.commit()
        return r.estado, r.documento.id if r.documento else None


def _a_mano(doc_id, *, origen, clave):
    with SessionLocal() as db:
        d = db.get(Documento, doc_id)
        d.origen, d.clave_acceso, d.total, d.emisor_razon_social = origen, clave, Decimal("999.99"), "Mal leído"
        db.commit()
        return d.numero


def _cuantos(cid):
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(Documento).where(Documento.contribuyente_id == cid))


def test_el_xml_reemplaza_un_registro_manual_o_escaneado():
    c, cid, ruc = escenario()
    for origen, sin_clave, secuencial in (("manual", True, 710001), ("escaneado", False, 710002)):
        clave, xml = factura(ruc, proveedor=proveedor_nuevo("Proveedor Real S.A."), secuencial=secuencial)
        _, did = _importar(cid, xml)
        total_xml = doc(did).total
        numero = _a_mano(did, origen=origen, clave=None if sin_clave else clave)
        with SessionLocal() as db:      # no impide volver a descargarlo del portal
            assert docs.claves_existentes(db, cid, [clave]) == set()
        estado, mismo = _importar(cid, xml)
        d = doc(did)
        assert (estado, mismo) == ("nuevo", did), origen
        assert (d.origen, d.clave_acceso, d.total, d.emisor_razon_social) == ("sri", clave, total_xml,
                                                                              "Proveedor Real S.A."), numero
        assert _importar(cid, xml)[0] == "duplicado"       # ya es del SRI: no se toca más
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(Auditoria).where(
                Auditoria.accion == "documento.reemplazar_por_xml", Auditoria.entidad_id == str(did))) == 1
    assert _cuantos(cid) == 2


# ------------------------------------------------------------------ RF-DOC-05 / RN-03
def test_sin_clasificar_la_nota_tambien_resta():
    c, cid, ruc = escenario()
    prov = proveedor_nuevo()
    did, numero = nueva_factura(c, cid, ruc, proveedor=prov, lineas=[("Arroz", 10, "10.00", 0)])
    n = doc(nueva_nota(c, cid, ruc, numero, prov))
    f = doc(did)
    assert _gasto(c) == ({totales.SIN_CATEGORIA: (f.base_imponible - n.base_imponible, f.iva - n.iva)}, 0)


def _gasto(c):
    with SessionLocal() as db:
        grupos, sueltas = totales.gasto_por_categoria(db, db.get(Usuario, usuario_de(c).id))
    return {nombre: (base, iva) for g in grupos for nombre, base, iva, _ in g.filas}, sueltas


def test_la_nota_de_credito_resta_del_gasto_de_su_factura(ia):
    c, cid, ruc = escenario()
    prov = proveedor_nuevo()
    ia.por_palabra = {"libro": (_indice("Educación"), 0.95)}
    did, numero = nueva_factura(c, cid, ruc, proveedor=prov,
                                lineas=[("Arroz", 10, "10.00", 0), ("Libro", 1, "50.00", 15)])
    enviar(c, f"/documentos/{did}/clasificar")
    nid = nueva_nota(c, cid, ruc, numero, prov)             # llega después: aún sin clasificar
    f, n = doc(did), doc(nid)
    assert n.base_imponible > 0 and n.categoria_id is None

    gasto, sueltas = _gasto(c)                              # resta en la misma proporción que la factura
    assert sueltas == 0
    assert sum(b for b, _ in gasto.values()) == f.base_imponible - n.base_imponible
    assert sum(i for _, i in gasto.values()) == f.iva - n.iva
    assert gasto["Alimentación"][0] < Decimal("100.00") and gasto["Educación"][0] < Decimal("50.00")

    enviar(c, f"/documentos/{nid}/categoria", categoria_id=_id("Alimentación"))   # con categoría propia
    gasto, _ = _gasto(c)
    assert gasto["Alimentación"][0] == Decimal("100.00") - n.base_imponible
    assert gasto["Educación"][0] == Decimal("50.00")
    html = ver(c, "/panel")
    assert "Gasto por categoría" in html and "Educación" in html

    otro = entrar("contador")
    assert _gasto(otro) == ({}, 0)                          # nadie ve el gasto ajeno


def test_una_nota_sin_factura_no_se_resta_y_se_avisa():
    c, cid, ruc = escenario()
    nueva_nota(c, cid, ruc, "001-001-000009999", proveedor_nuevo())
    assert _gasto(c) == ({}, 1)
    assert "no restadas): 1" in ver(c, "/panel")


# ------------------------------------------------------------------ RF-USR-04: verificar antes de usar
def _openai(monkeypatch, codigo, vistos=None):
    def responder(peticion):
        if vistos is not None:
            vistos.append(peticion.headers["authorization"])
        return httpx.Response(codigo, json={})
    monkeypatch.setattr(openai_token, "TRANSPORTE", httpx.MockTransport(responder))


def test_un_token_sin_verificar_no_se_usa(ia, monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    enviar(c, "/configuracion/openai", token=TOKEN)
    enviar(c, f"/documentos/{did}/clasificar")
    assert ia.llamadas == 0 and en_cola(did).codigo_error == "sin_clave" and "Probar conexión" in en_cola(did).mensaje

    _openai(monkeypatch, 401)
    enviar(c, "/configuracion/openai/probar")
    enviar(c, f"/documentos/{did}/clasificar")
    assert ia.llamadas == 0

    _openai(monkeypatch, 200)
    enviar(c, "/configuracion/openai/probar")
    assert "Verificado" in ver(c, "/configuracion")
    enviar(c, f"/documentos/{did}/clasificar")
    assert ia.llamadas == 1 and ia.peticiones[0].headers["authorization"] == f"Bearer {TOKEN}"

    enviar(c, "/configuracion/openai", token=TOKEN + "x")   # token nuevo: hay que verificarlo otra vez
    assert usuario_de(c).openai_token_validado is None


def test_probar_conexion_tambien_comprueba_la_clave_del_env_sin_mostrarla(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", CLAVE_FALSA)
    vistos = []
    _openai(monkeypatch, 200, vistos)
    c = entrar("contador")
    enviar(c, "/configuracion/openai/probar")
    html = ver(c, "/configuracion")
    assert "Clave del servidor (.env): Conexión correcta" in html and CLAVE_FALSA not in html
    assert vistos == [f"Bearer {CLAVE_FALSA}"]


# ------------------------------------------------------------------ RF-SEG-05: respaldo periódico
def test_el_respaldo_automatico_solo_se_crea_cuando_toca(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "BACKUP_DIR", tmp_path)
    monkeypatch.setattr(settings, "RESPALDO_CADA_HORAS", 0.0)
    assert respaldo_auto.respaldar_si_toca() is None and not list(tmp_path.iterdir())

    monkeypatch.setattr(settings, "RESPALDO_CADA_HORAS", 24.0)
    primero = respaldo_auto.respaldar_si_toca()
    assert primero.exists() and respaldo_auto.respaldar_si_toca() is None

    hace_dos_dias = time.time() - 48 * 3600
    os.utime(primero, (hace_dos_dias, hace_dos_dias))
    assert respaldo_auto.respaldar_si_toca() is not None
    assert len(list(tmp_path.glob("respaldo_*.zip"))) == 2
