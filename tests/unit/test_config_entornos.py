"""Configuración por entorno (APP_ENV) y protección contra arrancar producción con valores de desarrollo.

`Settings` lee el entorno al importarse, así que cada caso se evalúa en un proceso aparte: no altera la configuración
compartida del resto de las pruebas."""
import json
import os
import subprocess
import sys

from app import config

CODIGO = ("import json; from app.config import settings as s; "
          "print(json.dumps({'env': s.APP_ENV, 'prod': s.es_produccion, 'problemas': s.problemas_de_produccion()}))")
VARIABLES = ("APP_ENV", "SECRET_KEY", "ENCRYPTION_KEY", "COOKIE_SECURE", "SRI_PORTAL")


def _evaluar(**variables) -> dict:
    # Todas definidas (aunque sea vacías): el .env real solo completa las que faltan y no debe influir aquí.
    entorno = {**os.environ, **{k: "" for k in VARIABLES}, "COOKIE_SECURE": "false", **variables}
    r = subprocess.run([sys.executable, "-c", CODIGO], cwd=config.BASE_DIR, env=entorno, capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_por_defecto_es_desarrollo_y_un_valor_raro_tambien():
    assert _evaluar()["env"] == "desarrollo"
    assert _evaluar(APP_ENV="PRODUCCIÓN?")["env"] == "desarrollo"
    assert _evaluar(APP_ENV="Pruebas")["env"] == "pruebas"


def test_produccion_exige_claves_propias_y_cookies_seguras():
    r = _evaluar(APP_ENV="produccion", SECRET_KEY="cambie-esta-clave-por-una-larga-y-aleatoria")
    assert r["prod"]
    for parte in ("SECRET_KEY", "ENCRYPTION_KEY", "COOKIE_SECURE"):
        assert parte in " ".join(r["problemas"])


def test_produccion_bien_configurada_no_tiene_problemas():
    r = _evaluar(APP_ENV="produccion", SECRET_KEY="x" * 64, ENCRYPTION_KEY="clave-fernet", COOKIE_SECURE="true",
                 SRI_PORTAL="real")
    assert r["problemas"] == []


def test_las_pruebas_corren_en_el_entorno_de_pruebas():
    assert config.settings.APP_ENV == "pruebas"
