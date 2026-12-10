"""Inyección de dependencias: las rutas reciben sus puertos con Depends y una prueba los reemplaza con
`app.dependency_overrides`, sin tocar la red, el reloj real ni el código de producción."""
from datetime import datetime

import pytest

from app.dependencias import RelojFijo, RelojSistema, exportador, reloj
from app.main import ConfiguracionInsegura, app, crear_app
from tests.ayudas import entrar


@pytest.fixture
def reemplazos():
    yield app.dependency_overrides
    app.dependency_overrides.clear()


def test_el_exportador_se_puede_reemplazar(reemplazos):
    recibidos = []

    def exportador_falso(reporte, formato):
        recibidos.append((reporte.titulo, formato))
        return b"contenido de prueba"

    reemplazos[exportador] = lambda: exportador_falso
    r = entrar("contador").get("/reportes/exportar/csv?tipo=gastos&anio=2026")
    assert r.status_code == 200 and r.content == b"contenido de prueba"
    assert recibidos == [("Gastos por categoría", "csv")]


def test_el_reloj_inyectado_fecha_el_reporte(reemplazos):
    reemplazos[reloj] = lambda: RelojFijo(datetime(2030, 1, 2, 9, 30))
    from openpyxl import load_workbook
    import io
    r = entrar("contador").get("/reportes/exportar/xlsx?tipo=gastos&anio=2026")
    assert "Generado el 02/01/2030 09:30" in load_workbook(io.BytesIO(r.content)).worksheets[0]["A4"].value


def test_el_reloj_real_y_el_fijo_cumplen_el_mismo_contrato():
    fijo = RelojFijo(datetime(2026, 12, 10, 8, 0))
    assert fijo.ahora() == datetime(2026, 12, 10, 8, 0) and fijo.hoy().isoformat() == "2026-12-10"
    real = RelojSistema()
    assert abs((real.ahora() - datetime.now()).total_seconds()) < 5 and real.hoy() == datetime.now().date()


def test_la_fabrica_crea_aplicaciones_independientes():
    otra = crear_app()
    assert otra is not app and otra.state.config is app.state.config
    otra.dependency_overrides[reloj] = lambda: RelojFijo(datetime(2000, 1, 1))
    assert reloj not in app.dependency_overrides                  # reemplazar en una no afecta a la otra


def test_produccion_insegura_no_arranca():
    class ConfigInsegura(type(app.state.config)):
        APP_ENV = "produccion"
        SECRET_KEY_DEFINIDA = False

    from fastapi.testclient import TestClient
    with pytest.raises(ConfiguracionInsegura, match="SECRET_KEY"):
        with TestClient(crear_app(ConfigInsegura())):
            pass
