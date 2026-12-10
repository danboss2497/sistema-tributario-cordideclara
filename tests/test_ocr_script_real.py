"""El script de la prueba real (scripts/probar_ocr_real.py), con la API SIMULADA: confirmación, tope y una llamada."""
from app.config import settings
from scripts import generar_ejemplos_ocr as g
from scripts import probar_ocr_real
from tests.ayudas_ia import CLAVE_FALSA
from tests.ayudas_ocr import respuesta_de, vision  # noqa: F401


def test_sin_confirmar_no_se_llama(vision, capsys):
    assert probar_ocr_real.probar("low", 0.02, preguntar=lambda _: "si") == 1
    assert not vision.visiones and "Costo MÁXIMO estimado" in capsys.readouterr().out


def test_si_la_estimacion_supera_el_tope_no_pregunta_ni_llama(vision):
    def preguntar(_):
        raise AssertionError("no debía preguntar")
    assert probar_ocr_real.probar("high", 0.0001, preguntar=preguntar) == 1
    assert not vision.visiones


def test_sin_clave_no_se_llama(vision, monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    assert probar_ocr_real.probar("low", 0.02, preguntar=lambda _: "SI") == 1
    assert not vision.visiones


def test_confirmando_hace_una_sola_llamada_y_no_muestra_la_clave(vision, capsys):
    vision.lecturas.append(respuesta_de(g.FacturaSintetica()))
    assert probar_ocr_real.probar("low", 0.02, preguntar=lambda _: "SI") == 0
    salida = capsys.readouterr().out
    assert len(vision.visiones) == 1 and "Campos correctos: 8 de 8" in salida and CLAVE_FALSA not in salida


def test_un_fallo_no_se_reintenta(vision):
    vision.lecturas.append("timeout")
    assert probar_ocr_real.probar("low", 0.02, preguntar=lambda _: "SI") == 1
    assert len(vision.visiones) == 1 and settings.IA_MAX_INTENTOS == 3


def test_el_tope_de_la_linea_de_ordenes_no_puede_subir(monkeypatch):
    topes = []
    monkeypatch.setattr(probar_ocr_real, "probar", lambda detalle, tope: topes.append(tope) or 0)
    monkeypatch.setattr("sys.argv", ["x", "--tope", "5"])
    probar_ocr_real.main()
    assert topes == [0.02]
