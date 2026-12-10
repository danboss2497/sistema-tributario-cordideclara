"""RF-OCR-02: orden de los motores (gratis primero), respuesta de la IA simulada, privacidad y topes de gasto."""
import base64
import io
import json
import logging

import pytest
from PIL import Image

from app.config import settings
from app.modules.ocr import extraccion, limites, tesseract, vision as modulo_vision
from app.modules.ia.esquemas import RespuestaInvalida
from scripts import generar_ejemplos_ocr as g
from tests.ayudas import ver
from tests.ayudas_ia import CLAVE_FALSA, consumos, escenario
from tests.ayudas_ocr import (accion, bitacora, datos_de, del_contribuyente, escaneo, factura, respuesta_de, subir,
                              subir_uno, tesseract_falso, versiones, vision)  # noqa: F401


def _jpg(f) -> bytes:
    return g.en_bytes(g.imagen(f), "JPEG")


def _foto(c, cid, ruc, **kwargs):
    f = factura(ruc)
    return f, subir_uno(c, cid, "foto.jpg", _jpg(f), **kwargs)


def test_la_vision_recibe_una_imagen_reducida_con_detalle_alto_y_sin_guardar(vision):
    c, cid, ruc = escenario()
    grande = factura(ruc)
    vision.lecturas.append(respuesta_de(grande))
    eid = subir_uno(c, cid, "grande.png", g.en_bytes(g.imagen(grande, 2480, 3508)))
    [cuerpo] = vision.visiones
    assert cuerpo["model"] == "gpt-4o-mini" and cuerpo["store"] is False and cuerpo["max_output_tokens"] == 2000
    assert cuerpo["text"]["format"]["strict"] is True
    [texto, imagen] = cuerpo["input"][0]["content"]
    assert imagen["type"] == "input_image" and imagen["detail"] == "high"
    enviada = Image.open(io.BytesIO(base64.b64decode(imagen["image_url"].split(",", 1)[1])))
    assert enviada.format == "JPEG" and max(enviada.size) <= settings.OCR_LADO_MAXIMO
    assert ruc not in json.dumps({k: v for k, v in cuerpo.items() if k != "input"})     # solo va la imagen
    e = escaneo(eid)
    assert (e.motor, e.llamadas_ia, float(e.confianza)) == ("vision", 1, 0.93)
    assert float(e.costo_ia_usd) == pytest.approx((3000 * 0.15 + 700 * 0.60) / 1_000_000, abs=1e-6)
    [uso] = consumos(c)
    assert (uso.resultado, uso.tokens_entrada, uso.tokens_salida, uso.documento_id) == ("ocr", 3000, 700, None)
    assert "detalle BAJO" not in ver(c, f"/facturas-escaneadas/{eid}")
    assert datos_de(eid)["total"] == "14.49" and len(datos_de(eid)["items"]) == 3
    assert [v.tipo for v in versiones(eid)] == ["extraccion"]


def test_el_detalle_por_defecto_es_alto(monkeypatch):
    from app.config import _opcion
    monkeypatch.delenv("OCR_DETALLE")
    assert _opcion("OCR_DETALLE", ("high", "low")) == "high"
    import inspect
    from app import config
    assert '_opcion("OCR_DETALLE", ("high", "low"))' in inspect.getsource(config)


def test_con_detalle_bajo_se_avisa(vision, monkeypatch):
    monkeypatch.setattr(settings, "OCR_DETALLE", "low")
    c, cid, ruc = escenario()
    f = factura(ruc)
    vision.lecturas.append(respuesta_de(f))
    eid = subir_uno(c, cid, "foto.jpg", _jpg(f))
    assert vision.visiones[0]["input"][0]["content"][1]["detail"] == "low"
    assert "detalle BAJO" in ver(c, f"/facturas-escaneadas/{eid}")


@pytest.mark.parametrize("impresa, esperada", [
    ("03/11/2026", "2026-11-03"), ("3-11-2026", "2026-11-03"), ("2026-11-03", "2026-11-03"),
    ("03/11/26", "03/11/26"), ("3 de noviembre", "3 de noviembre"), ("31/02/2026", "31/02/2026"),
])
def test_la_fecha_impresa_se_lee_como_dia_mes_anio(vision, impresa, esperada):
    c, cid, ruc = escenario()
    f = factura(ruc)
    vision.lecturas.append(respuesta_de(f, fecha_emision=impresa))
    eid = subir_uno(c, cid, "foto.jpg", _jpg(f))
    assert datos_de(eid)["fecha_emision"] == esperada          # lo que no se entiende queda a la vista
    assert "día/mes/año" in vision.visiones[0]["instructions"]


def test_sin_autorizacion_la_imagen_no_sale_del_equipo(vision):
    c, cid, ruc = escenario()
    _, eid = _foto(c, cid, ruc, autorizo=False)
    assert not vision.visiones and consumos(c) == []
    assert escaneo(eid).estado == "por_revisar" and escaneo(eid).motor == "manual"
    pagina = ver(c, f"/facturas-escaneadas/{eid}")
    assert "no se autorizó el envío" in pagina and "complete los datos" in pagina


def test_la_casilla_de_envio_viene_desmarcada_y_avisa(vision):
    c, _, _ = escenario()
    pagina = ver(c, "/facturas-escaneadas")
    casilla = pagina[pagina.index('name="autorizo_ia"') - 60:pagina.index('name="autorizo_ia"') + 60]
    assert "checked" not in casilla and "OpenAI" in pagina and "datos personales" in pagina and "Maqueta" not in pagina


def test_motor_local_nunca_llama_a_la_ia(vision, monkeypatch):
    monkeypatch.setattr(settings, "OCR_MOTOR", "local")
    c, cid, ruc = escenario()
    _, eid = _foto(c, cid, ruc)
    accion(c, eid, "reprocesar", usar_vision="on", autorizo_ia="on")
    assert not vision.visiones and escaneo(eid).estado == "por_revisar"


def test_el_ocr_local_completo_evita_la_vision(vision, tesseract_falso):
    c, cid, ruc = escenario()
    f = factura(ruc)
    tesseract_falso.texto = "\n".join(f.renglones())
    eid = subir_uno(c, cid, "foto.jpg", _jpg(f))
    assert (escaneo(eid).motor, escaneo(eid).llamadas_ia, tesseract_falso.usos) == ("ocr_local", 0, 1)
    assert not vision.visiones and datos_de(eid)["numero"] == f.numero


def test_si_el_ocr_local_no_basta_se_usa_la_vision(vision, tesseract_falso):
    c, cid, ruc = escenario()
    f = factura(ruc)
    tesseract_falso.texto = f"R.U.C.: {f.ruc}\nmanchas"
    vision.lecturas.append(respuesta_de(f))
    eid = subir_uno(c, cid, "foto.jpg", _jpg(f))
    assert escaneo(eid).motor == "vision" and len(vision.visiones) == 1 and tesseract_falso.usos == 1


def test_con_motor_vision_no_se_usa_el_ocr_local(vision, tesseract_falso, monkeypatch):
    monkeypatch.setattr(settings, "OCR_MOTOR", "vision")
    c, cid, ruc = escenario()
    f = factura(ruc)
    vision.lecturas.append(respuesta_de(f))
    subir_uno(c, cid, "foto.jpg", _jpg(f))
    assert tesseract_falso.usos == 0 and len(vision.visiones) == 1
    subir_uno(c, cid, "texto.pdf", g.pdf_con_texto(factura(ruc)))      # el texto del PDF sigue siendo gratis
    assert len(vision.visiones) == 1


def test_reprocesar_con_vision_y_detalle_alto_conserva_la_lectura_anterior(vision):
    c, cid, ruc = escenario()
    f = factura(ruc)
    eid = subir_uno(c, cid, "ride.pdf", g.pdf_con_texto(f))
    vision.lecturas.append(respuesta_de(f, forma_pago="Efectivo"))
    accion(c, eid, "reprocesar", usar_vision="on", detalle="high", autorizo_ia="on")
    assert vision.visiones[0]["input"][0]["content"][1]["detail"] == "high"
    assert datos_de(eid)["forma_pago"] == "Efectivo"
    assert [v.motor for v in versiones(eid)] == ["texto_pdf", "vision"]
    assert "Tarjeta de debito" in versiones(eid)[0].datos
    assert "escaneo.reprocesar" in [a.accion for a in bitacora(eid)]


# ------------------------------------------------------------------ respuestas no válidas y errores
def _sin_clave(r):
    r.pop("total")
    return r


@pytest.mark.parametrize("cambiar", [
    lambda r: "esto no es JSON",
    lambda r: json.dumps([r]),
    _sin_clave,
    lambda r: {**r, "total": "14,49"},                    # texto donde va un número
    lambda r: {**r, "sorpresa": "campo extra"},
    lambda r: {**r, "confianza": 7},
    lambda r: {**r, "items": [{"descripcion": "x"}]},
], ids=["no-json", "lista", "falta-campo", "tipo", "extra", "confianza", "item"])
def test_una_respuesta_no_valida_se_descarta(vision, cambiar):
    c, cid, ruc = escenario()
    f = factura(ruc)
    vision.lecturas.append(cambiar(respuesta_de(f)))
    eid = subir_uno(c, cid, "foto.jpg", _jpg(f))
    e = escaneo(eid)
    assert e.estado == "error" and "descartó la respuesta" in e.motivo, e.motivo
    assert datos_de(eid)["total"] == "" and e.llamadas_ia == 1               # no entra nada, pero el gasto se anota
    assert [u.resultado for u in consumos(c)] == ["ocr_invalida"]
    assert del_contribuyente(cid)[1] == [] and len(vision.visiones) == 1      # no se insiste solo


def test_valores_absurdos_de_la_ia_no_rompen(vision):
    with pytest.raises(RespuestaInvalida):
        modulo_vision.interpretar(None)
    c, cid, ruc = escenario()
    f = factura(ruc)
    texto = json.dumps(respuesta_de(f)).replace('"total": 14.49', '"total": 1e999')
    vision.lecturas.append(texto)
    assert escaneo(subir_uno(c, cid, "foto.jpg", _jpg(f))).estado == "error"


def test_un_error_de_la_api_no_filtra_nada_y_se_puede_completar_a_mano(vision, caplog):
    caplog.set_level(logging.DEBUG)
    c, cid, ruc = escenario()
    vision.lecturas.append(401)
    f, eid = _foto(c, cid, ruc)
    e = escaneo(eid)
    assert e.estado == "error" and "rechazó la clave" in e.motivo
    pagina = ver(c, f"/facturas-escaneadas/{eid}")
    assert "detalle interno" not in pagina and CLAVE_FALSA not in pagina + caplog.text + e.motivo
    assert "Validar y registrar" in pagina


def test_un_timeout_se_reintenta_y_cada_intento_cuenta(vision):
    c, cid, ruc = escenario()
    f = factura(ruc)
    vision.lecturas += ["timeout", respuesta_de(f)]
    e = escaneo(subir_uno(c, cid, "foto.jpg", _jpg(f)))
    assert (e.estado, e.llamadas_ia) == ("por_revisar", 2)
    assert [u.resultado for u in consumos(c)] == ["ocr_fallida", "ocr"]


def test_sin_clave_de_openai_se_explica(vision, monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    c, cid, ruc = escenario()
    _, eid = _foto(c, cid, ruc)
    assert "No hay clave de OpenAI" in escaneo(eid).motivo and not vision.visiones


def test_un_fallo_inesperado_deja_el_escaneo_en_error(vision, monkeypatch):
    def explotar(*a, **k):
        raise RuntimeError("secreto interno")
    monkeypatch.setattr(extraccion, "extraer", explotar)
    c, cid, ruc = escenario()
    _, eid = _foto(c, cid, ruc)
    e = escaneo(eid)
    assert e.estado == "error" and "Error interno" in e.motivo and "secreto" not in e.motivo


# ------------------------------------------------------------------ topes de gasto
def _lote(c, cid, ruc, vision, cuantos):
    facturas = [factura(ruc) for _ in range(cuantos)]
    vision.lecturas += [respuesta_de(f) for f in facturas]
    subir(c, cid, *[(f"{i}.jpg", _jpg(f)) for i, f in enumerate(facturas)])
    return del_contribuyente(cid)[0]


def test_tope_de_llamadas_por_lote(vision, monkeypatch):
    monkeypatch.setattr(settings, "OCR_MAX_LLAMADAS_LOTE", 2)
    c, cid, ruc = escenario()
    escaneos = _lote(c, cid, ruc, vision, 3)
    assert len(vision.visiones) == 2 and [e.estado for e in escaneos] == ["por_revisar", "por_revisar", "error"]
    assert "máximo 2 llamadas por lote" in escaneos[2].motivo


@pytest.mark.parametrize("ajuste, valor, texto", [
    ("OCR_LIMITE_LOTE_USD", 0.0001, "por lote"),
    ("OCR_LIMITE_DIARIO_USD", 0.0, "al día"),
    ("OCR_MAX_LLAMADAS_DIA", 0, "llamadas al día"),
    ("IA_LIMITE_MENSUAL_USD", 0.0000001, "límite mensual"),
])
def test_ningun_tope_se_supera(vision, monkeypatch, ajuste, valor, texto):
    monkeypatch.setattr(settings, ajuste, valor)
    c, cid, ruc = escenario()
    _, eid = _foto(c, cid, ruc)
    assert not vision.visiones and consumos(c) == [] and texto in escaneo(eid).motivo, escaneo(eid).motivo


def test_el_tope_diario_cuenta_lo_ya_gastado(vision, monkeypatch):
    from app.database import SessionLocal
    c, cid, ruc = escenario()
    with SessionLocal() as db:
        antes = limites.consumo_del_dia(db)[0]
    monkeypatch.setattr(settings, "OCR_MAX_LLAMADAS_DIA", antes + 1)
    primero, segundo = _lote(c, cid, ruc, vision, 1), None
    _, segundo = _foto(c, cid, ruc)
    assert primero[0].estado == "por_revisar" and len(vision.visiones) == 1
    assert "llamadas al día" in escaneo(segundo).motivo


def test_el_costo_estimado_de_la_imagen_depende_del_detalle():
    assert modulo_vision.tokens_de_imagen(1131, 1600, "low") == 2833
    assert modulo_vision.tokens_de_imagen(1131, 1600, "high") == 2833 + 5667 * 6


def test_tesseract_se_puede_desactivar():
    assert settings.OCR_TESSERACT_CMD == "no" and tesseract.ejecutable() is None
