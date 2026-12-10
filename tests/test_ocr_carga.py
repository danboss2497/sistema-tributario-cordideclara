"""RF-OCR-01 y 06 y seguridad de archivos: carga individual y por lotes, rechazo antes de gastar, permisos y CSRF."""
import io

import pytest
from PIL import Image

from app.config import settings
from app.modules.ocr import cola
from scripts import generar_ejemplos_ocr as g
from tests.ayudas import entrar, token, ver
from tests.ayudas_ia import consumos, escenario
from tests.ayudas_ocr import (accion, bitacora, del_contribuyente, escaneo, factura, formulario, leida, respuesta_de,
                              subir, subir_uno, vision)  # noqa: F401


def _jpg(f) -> bytes:
    return g.en_bytes(g.imagen(f), "JPEG")


@pytest.mark.parametrize("nombre, convertir", [
    ("factura.jpg", lambda f: g.en_bytes(g.imagen(f), "JPEG")),
    ("factura.jpeg", lambda f: g.en_bytes(g.imagen(f), "JPEG")),
    ("factura.PNG", lambda f: g.en_bytes(g.imagen(f))),
    ("factura.pdf", g.pdf_de_imagen),
])
def test_los_formatos_admitidos_se_cargan_y_se_leen(vision, nombre, convertir):
    c, cid, ruc = escenario()
    f = factura(ruc)
    vision.lecturas.append(respuesta_de(f))
    e = escaneo(subir_uno(c, cid, nombre, convertir(f)))
    assert (e.estado, e.motor, e.paginas) == ("por_revisar", "vision", 1)
    assert e.archivo.endswith(".enc") and nombre.lower().split(".")[0] not in e.archivo       # nombre al azar
    ruta = settings.FILES_DIR / e.archivo
    assert ruta.exists() and convertir(f)[:16] not in ruta.read_bytes()                      # cifrado en disco
    assert [a.accion for a in bitacora(e.id)] == ["escaneo.cargar", "escaneo.extraer"]


def test_un_pdf_con_texto_se_lee_gratis(vision):
    c, cid, ruc = escenario()
    f = factura(ruc)
    e = escaneo(subir_uno(c, cid, "ride.pdf", g.pdf_con_texto(f)))
    assert (e.estado, e.motor, e.llamadas_ia) == ("por_revisar", "texto_pdf", 0)
    assert f.numero in e.datos and f.clave in e.datos
    assert vision.llamadas == 0 and not vision.visiones and consumos(c) == []


@pytest.mark.parametrize("nombre, contenido, motivo", [
    ("virus.exe", b"MZ\x90\x00", "PDF o una imagen"),
    ("notas.txt", b"hola", "PDF o una imagen"),
    ("falsa.pdf", b"esto no es un pdf", "no corresponde a un archivo .pdf"),
    ("falsa.jpg", b"\x89PNG\r\n\x1a\n0000", "no corresponde a un archivo .jpg"),       # un PNG renombrado
    ("falsa.png", b"<html><script>alert(1)</script>", "no corresponde a un archivo .png"),
    ("vacio.pdf", b"", "vacío"),
    ("roto.pdf", b"%PDF-1.4\nbasura sin estructura", "dañado"),
    ("roto.jpg", b"\xff\xd8\xff" + b"0" * 100, "dañada"),
])
def test_archivos_no_validos_se_rechazan_sin_gastar(vision, nombre, contenido, motivo):
    c, cid, _ = escenario()
    e = escaneo(subir_uno(c, cid, nombre, contenido))
    assert e.estado == "rechazado" and motivo in e.motivo, e.motivo
    assert not vision.visiones and consumos(c) == []
    assert motivo in ver(c, f"/facturas-escaneadas/{e.id}")


def test_el_tamano_maximo_se_respeta(vision, monkeypatch):
    c, cid, _ = escenario()
    monkeypatch.setattr(settings, "OCR_MAX_MB", 0.1)
    e = escaneo(subir_uno(c, cid, "grande.pdf", b"%PDF-1.4\n" + b"0" * 200_000))
    assert e.estado == "rechazado" and "0.1 MB" in e.motivo and e.archivo is None
    r = subir(c, cid, ("enorme.pdf", b"%PDF-1.4\n" + b"0" * 2_500_000))      # ni siquiera se recibe
    assert r.status_code == 303 and "demasiado grande" in ver(c, r.headers["location"])
    assert len(del_contribuyente(cid)[0]) == 1 and not vision.visiones


def test_demasiadas_paginas_o_pixeles(vision):
    c, cid, ruc = escenario()
    e = escaneo(subir_uno(c, cid, "largo.pdf", g.pdf_de_imagen(factura(ruc), paginas=4)))
    assert e.estado == "rechazado" and "4 páginas" in e.motivo
    bomba = io.BytesIO()
    Image.new("1", (7000, 7000), 1).save(bomba, "PNG")            # 49 MP en pocos KB
    e = escaneo(subir_uno(c, cid, "bomba.png", bomba.getvalue()))
    assert e.estado == "rechazado" and "megapíxeles" in e.motivo
    assert not vision.visiones


@pytest.mark.parametrize("mala, motivo", [
    ("mala_borrosa.jpg", "borrosa"), ("mala_oscura.jpg", "oscura"), ("mala_en_blanco.png", "en blanco"),
    ("mala_pequena.jpg", "Resolución demasiado baja"),
])
def test_la_baja_calidad_se_rechaza_con_su_motivo_y_sin_ia(vision, mala, motivo):
    c, cid, ruc = escenario()
    e = escaneo(subir_uno(c, cid, mala, g.malas(factura(ruc))[mala]))
    assert e.estado == "rechazado" and motivo in e.motivo, e.motivo
    assert not vision.visiones and consumos(c) == [] and e.archivo      # se conserva para poder reprocesarlo


def test_se_puede_insistir_a_pesar_de_la_calidad(vision):
    c, cid, ruc = escenario()
    f = factura(ruc)
    eid = subir_uno(c, cid, "borrosa.jpg", g.malas(f)["mala_borrosa.jpg"])
    vision.lecturas.append(respuesta_de(f))
    accion(c, eid, "reprocesar", omitir_calidad="on", autorizo_ia="on")
    assert escaneo(eid).estado == "por_revisar" and len(vision.visiones) == 1


def test_texto_no_reconocible_segun_la_ia(vision):
    c, cid, ruc = escenario()
    f = factura(ruc)
    vacia = respuesta_de(f, legible=False, motivo_ilegible="no hay texto reconocible", numero=None, total=None,
                         items=[])
    vision.lecturas.append(vacia)
    e = escaneo(subir_uno(c, cid, "paisaje.jpg", _jpg(f)))
    assert e.estado == "rechazado" and "no hay texto reconocible" in e.motivo


# ------------------------------------------------------------------ lotes
def test_carga_por_lotes_con_estados_distintos(vision):
    c, cid, ruc = escenario()
    f1, f2 = factura(ruc), factura(ruc)
    vision.lecturas.append(respuesta_de(f2))
    r = subir(c, cid, ("a.pdf", g.pdf_con_texto(f1)), ("b.jpg", _jpg(f2)), ("c.txt", b"x"),
              ("d.png", g.malas(f1)["mala_en_blanco.png"]), ("a_otra_vez.pdf", g.pdf_con_texto(f1)))
    assert r.headers["location"] == "/facturas-escaneadas"
    escaneos = del_contribuyente(cid)[0]
    assert [e.estado for e in escaneos] == ["por_revisar", "por_revisar", "rechazado", "rechazado", "duplicado"]
    assert len({e.lote for e in escaneos}) == 1 and len(vision.visiones) == 1
    assert "mismo archivo" in escaneos[4].motivo and escaneos[4].archivo is None
    pagina = ver(c, "/facturas-escaneadas")
    for texto in ("a.pdf", "b.jpg", "Por revisar", "Rechazado", "Duplicado", f1.numero):
        assert texto in pagina


def test_el_lote_tiene_un_maximo_de_archivos(vision, monkeypatch):
    c, cid, ruc = escenario()
    monkeypatch.setattr(settings, "OCR_MAX_ARCHIVOS_LOTE", 2)
    r = subir(c, cid, *[(f"{i}.pdf", g.pdf_con_texto(factura(ruc))) for i in range(3)])
    assert r.status_code == 303 and "entre 1 y 2 archivos" in ver(c, r.headers["location"])
    r = subir(c, cid)                                                           # sin archivos
    assert "entre 1 y 2 archivos" in ver(c, r.headers["location"])
    assert del_contribuyente(cid)[0] == []


def test_en_segundo_plano_queda_en_cola_y_tras_un_reinicio_pide_reprocesar(vision, monkeypatch):
    c, cid, ruc = escenario()
    monkeypatch.setattr(cola, "lanzar", lambda *a, **k: None)       # todavía no se ha procesado
    eid = subir_uno(c, cid, "a.pdf", g.pdf_con_texto(factura(ruc)))
    assert escaneo(eid).estado == "en_cola"
    pagina = ver(c, f"/facturas-escaneadas/{eid}")
    assert "En cola" in pagina and 'http-equiv="refresh"' in pagina
    cola.recuperar_interrumpidos()
    e = escaneo(eid)
    assert e.estado == "error" and "Reprocesar" in e.motivo and not vision.visiones


# ------------------------------------------------------------------ nombres y rutas
def test_el_nombre_del_archivo_nunca_se_usa_como_ruta(vision):
    c, cid, ruc = escenario()
    e = escaneo(subir_uno(c, cid, "..\\..\\..\\<script>.pdf", g.pdf_con_texto(factura(ruc))))
    assert ".." not in e.nombre_original and "\\" not in e.nombre_original and "<" not in e.nombre_original
    assert "/" not in e.archivo and "\\" not in e.archivo and (settings.FILES_DIR / e.archivo).exists()


def test_la_imagen_original_solo_para_quien_tiene_permiso(vision):
    c, cid, eid, f = leida(vision)
    r = c.get(f"/facturas-escaneadas/{eid}/pagina/1")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.content[:3] == b"\xff\xd8\xff"
    assert "no-store" in r.headers["cache-control"] and r.headers["x-content-type-options"] == "nosniff"
    r = c.get(f"/facturas-escaneadas/{eid}/original")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"] and r.content == _jpg(f)
    assert c.get(f"/facturas-escaneadas/{eid}/pagina/2").status_code == 404

    otro = entrar("contador")                      # otro usuario: no ve nada ajeno
    for ruta in ("", "/pagina/1", "/original"):
        assert otro.get(f"/facturas-escaneadas/{eid}{ruta}").status_code == 404
    for nombre, datos in (("guardar", formulario(f)), ("descartar", {}), ("duplicado", {}), ("reprocesar", {})):
        assert accion(otro, eid, nombre, **datos).status_code == 404
    assert f.numero not in otro.get("/facturas-escaneadas").text
    assert subir(otro, cid, ("a.pdf", g.pdf_con_texto(f))).status_code == 404
    assert escaneo(eid).estado == "por_revisar" and len(del_contribuyente(cid)[0]) == 1


def test_sin_sesion_o_como_contribuyente_no_se_entra(vision):
    _, _, eid, _ = leida(vision)
    from tests.ayudas import nuevo_cliente
    assert nuevo_cliente().get(f"/facturas-escaneadas/{eid}/original").status_code in (302, 303, 401)
    consulta = entrar("contribuyente")
    for ruta in ("/facturas-escaneadas", f"/facturas-escaneadas/{eid}", f"/facturas-escaneadas/{eid}/pagina/1"):
        assert consulta.get(ruta).status_code == 403


@pytest.mark.parametrize("ruta", ["", "/{eid}/guardar", "/{eid}/descartar", "/{eid}/duplicado", "/{eid}/reprocesar"])
@pytest.mark.parametrize("csrf", [None, "falso"])
def test_todo_post_exige_csrf(vision, ruta, csrf):
    c, cid, eid, f = leida(vision)
    datos = formulario(f) if ruta else {"contribuyente_id": str(cid)}
    if csrf:
        datos["csrf"] = csrf
    archivos = {"archivos": ("a.pdf", g.pdf_con_texto(f))} if ruta == "" else None
    token(c)                                      # la sesión tiene su token, pero no se envía
    r = c.post("/facturas-escaneadas" + ruta.format(eid=eid), data=datos, files=archivos)
    assert r.status_code == 403
    assert escaneo(eid).estado == "por_revisar" and len(del_contribuyente(cid)[0]) == 1
