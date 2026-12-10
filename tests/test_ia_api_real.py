"""PRUEBA OPCIONAL CON LA API REAL DE OPENAI. Consume crédito (céntimos).

Está excluida de las pruebas normales. Solo corre si usted lo pide de las DOS formas:

    $env:IA_PRUEBA_REAL = "1"
    .\\.venv\\Scripts\\python.exe -m pytest tests/test_ia_api_real.py -m api_real -s --tb=short
    Remove-Item Env:IA_PRUEBA_REAL

Clasifica 2 facturas inventadas en una base temporal (no toca sus datos), con tope de US$ 0,02 y sin reintentos.
La clave se lee del .env y no se imprime.
"""
import os

import pytest

from app.config import BASE_DIR, Secreto, settings
from tests.ayudas import enviar
from tests.ayudas_ia import clas, consumos, doc, en_cola, escenario, nueva_factura, proveedor_nuevo

pytestmark = pytest.mark.api_real
TOPE_USD = 0.02


def _del_env(nombre: str) -> str:
    env = BASE_DIR / ".env"
    if env.exists():
        for linea in env.read_text(encoding="utf-8-sig").splitlines():
            clave, _, valor = linea.strip().partition("=")
            if clave.strip() == nombre:
                return valor.strip().strip("\"'")
    return ""


def test_clasificar_dos_comprobantes_con_la_api_real(monkeypatch):
    if os.environ.get("IA_PRUEBA_REAL") != "1":
        pytest.skip("Defina IA_PRUEBA_REAL=1 para gastar crédito real.")
    clave = Secreto(_del_env("OPENAI_API_KEY"))
    if not clave:
        pytest.skip("No hay OPENAI_API_KEY en el .env.")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", clave)
    monkeypatch.setattr(settings, "OPENAI_MODEL", _del_env("OPENAI_MODEL") or settings.OPENAI_MODEL)
    monkeypatch.setattr(settings, "OPENAI_REASONING_EFFORT", _del_env("OPENAI_REASONING_EFFORT"))
    monkeypatch.setattr(settings, "IA_PRECIOS", _del_env("IA_PRECIOS") or settings.IA_PRECIOS)
    monkeypatch.setattr(settings, "IA_LIMITE_MENSUAL_USD", TOPE_USD)
    monkeypatch.setattr(settings, "IA_MAX_INTENTOS", 1)
    monkeypatch.setattr(settings, "IA_MAX_INTENTOS_RESPUESTA", 1)
    monkeypatch.setattr(settings, "IA_MAX_SALIDA_TOKENS", 1000)

    c, cid, ruc = escenario()
    ejemplos = [("Farmacia Ejemplo", [("Paracetamol 500 mg x 20", 1, "2.50", 0), ("Alcohol antiséptico", 1, "1.80", 15)]),
                ("Supermercado Ejemplo", [("Arroz 5 kg", 1, "5.20", 0), ("Camiseta de algodón", 2, "6.00", 15)])]
    for nombre, lineas in ejemplos:
        did, _ = nueva_factura(c, cid, ruc, lineas=lineas, proveedor=proveedor_nuevo(nombre))
        enviar(c, f"/documentos/{did}/clasificar")
        entrada, k = en_cola(did), clas(did)
        if entrada.estado != "clasificado" or k is None:
            pytest.fail(f"No se clasificó: [{entrada.codigo_error}] {entrada.mensaje}", pytrace=False)
        print(f"\n{nombre} · modelo {k.modelo} · estado {doc(did).estado}")
        nombres = {i["id"]: i for i in c.get(f"/documentos/{did}/clasificacion").json()["items"]}
        for item in nombres.values():
            print(f"  - {item['descripcion']}: {item['categoria']} ({item['confianza']})")

    total = sum(g.costo_usd for g in consumos(c))
    print(f"\nTokens: {sum(g.tokens_entrada for g in consumos(c))} entrada, "
          f"{sum(g.tokens_salida for g in consumos(c))} salida · costo ESTIMADO US$ {total}")
    assert 0 < total <= TOPE_USD
