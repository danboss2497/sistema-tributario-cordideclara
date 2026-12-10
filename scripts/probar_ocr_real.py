"""PRUEBA OPCIONAL DE LA VISIÓN CON LA API REAL DE OPENAI. CONSUME CRÉDITO (menos de un centavo).

    python -m scripts.probar_ocr_real                    # detalle alto (lo que usa la aplicación)
    python -m scripts.probar_ocr_real --detalle low      # unas 6 veces más barato, lee peor

Lee UNA sola imagen de una factura inventada, sin reintentos. Antes de llamar muestra el costo máximo estimado y
pide escribir SI. No toca la base de datos. La clave se lee del .env y nunca se imprime.
El gasto de esta prueba NO aparece en «Consumo de IA»: revíselo en su cuenta de OpenAI.
"""
import argparse
from decimal import Decimal

from app.config import settings
from app.modules.ia import cliente, consumo
from app.modules.ia.esquemas import RespuestaInvalida
from app.modules.ocr import vision
from scripts import generar_ejemplos_ocr as ejemplos

TOPE_USD = 0.02
CAMPOS = ("emisor_ruc", "numero", "fecha_emision", "clave_acceso", "receptor_identificacion", "subtotal", "iva",
          "total")


def _esperado(f: ejemplos.FacturaSintetica) -> dict:
    return {"emisor_ruc": f.ruc, "numero": f.numero, "fecha_emision": f.fecha.isoformat(), "clave_acceso": f.clave,
            "receptor_identificacion": f.cliente_id, "subtotal": f"{f.subtotal:.2f}", "iva": f"{f.iva:.2f}",
            "total": f"{f.total:.2f}"}


def probar(detalle: str, tope: float, preguntar=input) -> int:
    """Devuelve 0 si se llamó y la respuesta fue válida; 1 si no."""
    if not settings.OPENAI_API_KEY:
        print("No hay OPENAI_API_KEY en el archivo .env. No se llamó a OpenAI.")
        return 1
    f = ejemplos.FacturaSintetica()
    imagen = ejemplos.imagen(f)
    imagen.thumbnail((settings.OCR_LADO_MAXIMO, settings.OCR_LADO_MAXIMO))
    cuerpo, entrada = vision.preparar([imagen], detalle)
    peor = consumo.costo(settings.OPENAI_MODEL, entrada, settings.OCR_MAX_SALIDA_TOKENS)
    print(f"Modelo: {settings.OPENAI_MODEL} · detalle: {detalle} · 1 imagen inventada de {imagen.width}×"
          f"{imagen.height} píxeles")
    print(f"Costo MÁXIMO estimado: US$ {peor:.6f} (≈ {entrada} tokens de entrada y hasta "
          f"{settings.OCR_MAX_SALIDA_TOKENS} de salida). Tope de esta prueba: US$ {tope}")
    if peor > Decimal(str(tope)):
        print("La estimación supera el tope: no se llamó a OpenAI.")
        return 1
    if preguntar("Escriba SI (en mayúsculas) para gastar crédito real: ").strip() != "SI":
        print("Cancelado: no se llamó a OpenAI.")
        return 1

    reintentos, settings.IA_MAX_INTENTOS = settings.IA_MAX_INTENTOS, 1      # una sola llamada
    try:
        r = cliente.llamar(settings.OPENAI_API_KEY, cuerpo)
        datos, _, confianza, ilegible = vision.interpretar(r.texto)
    except cliente.ErrorIA as e:
        print(f"Falló la llamada: {e.mensaje}")
        return 1
    except RespuestaInvalida as e:
        print(f"Respuesta no válida: {e}")
        return 1
    finally:
        settings.IA_MAX_INTENTOS = reintentos

    print(f"\nConfianza declarada: {confianza}" + (f" · problemas: {ilegible}" if ilegible else ""))
    aciertos = 0
    for campo, esperado in _esperado(f).items():
        bien = datos[campo] == esperado
        aciertos += bien
        print(f"  {'OK ' if bien else 'MAL'} {campo}: {datos[campo] or '(vacío)'}"
              + ("" if bien else f"   (correcto: {esperado})"))
    print(f"  ítems leídos: {len(datos['items'])} de {len(f.lineas)}")
    print(f"Campos correctos: {aciertos} de {len(CAMPOS)}")
    print(f"Tokens: {r.tokens_entrada} entrada, {r.tokens_salida} salida · costo ESTIMADO US$ "
          f"{consumo.costo(settings.OPENAI_MODEL, r.tokens_entrada, r.tokens_salida):.6f}")
    return 0


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--detalle", choices=("low", "high"), default=settings.OCR_DETALLE)
    a.add_argument("--tope", type=float, default=TOPE_USD, help="costo máximo en US$ (no más de 0.02)")
    x = a.parse_args()
    return probar(x.detalle, min(x.tope, TOPE_USD))


if __name__ == "__main__":
    raise SystemExit(main())
