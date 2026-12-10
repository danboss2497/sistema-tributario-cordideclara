"""RF-REG-04: formatos (identificación, numeración, fechas, clave de acceso) y consistencia de totales."""
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.modules.registro import formularios
from app.modules.registro import validaciones as v
from app.modules.sri import clave_acceso as ca
from tests.ayudas_registro import CEDULA

HOY = date(2026, 12, 4)
TARIFAS = {Decimal("0"), Decimal("5"), Decimal("15")}
TODOS = ("cedula", "ruc", "pasaporte", "consumidor_final")


@pytest.mark.parametrize("tipo,valor,esperado", [
    ("cedula", CEDULA, ("cedula", CEDULA)), ("ruc", "1790012345001", ("ruc", "1790012345001")),
    ("pasaporte", "ab12345", ("pasaporte", "AB12345")), ("consumidor_final", "", ("consumidor_final", "9" * 13)),
    ("Consumidor Final", "9" * 13, ("consumidor_final", "9" * 13))])
def test_identificaciones_validas(tipo, valor, esperado):
    assert v.identificacion(tipo, valor, TODOS) == esperado


@pytest.mark.parametrize("tipo,valor", [
    ("cedula", CEDULA[:-1] + "0"),       # dígito verificador incorrecto
    ("cedula", "171003406"), ("cedula", "2510034065"), ("cedula", "17100340650"),
    ("ruc", "1790012345002"),            # no termina en 001
    ("ruc", "179001234500"), ("ruc", "9990012345001"), ("ruc", "9" * 13),
    ("cedula", "9" * 13), ("pasaporte", "9" * 13), ("pasaporte", "a b"), ("consumidor_final", "1790012345001"),
    ("otro", "1790012345001")])
def test_identificaciones_invalidas(tipo, valor):
    with pytest.raises(v.ValorInvalido):
        v.identificacion(tipo, valor, TODOS)


def test_el_consumidor_final_solo_donde_corresponde():
    with pytest.raises(v.ValorInvalido):
        v.identificacion("consumidor_final", "", ("ruc", "cedula"))


@pytest.mark.parametrize("valor", ["001-001-000000001", "999-123-999999999"])
def test_numeracion_valida(valor):
    assert v.numero_comprobante(valor) == valor


@pytest.mark.parametrize("valor", ["", "1-1-1", "001-001-00000001", "001001000000001", "001-001-0000000001",
                                   "00a-001-000000001", 1001000000001])
def test_numeracion_invalida(valor):
    with pytest.raises(v.ValorInvalido):
        v.numero_comprobante(valor)


def test_fechas():
    assert v.fecha("2026-11-03", HOY) == v.fecha("03/11/2026", HOY) == v.fecha(datetime(2026, 11, 3, 8), HOY)
    assert v.fecha(HOY, HOY) == HOY
    for mala in ("2026-12-05", "1999-12-31", "31/02/2026", "ayer", "", None, 45000):
        with pytest.raises(v.ValorInvalido):
            v.fecha(mala, HOY)


def test_periodo_fiscal():
    assert v.periodo_fiscal("10/2026", HOY) == v.periodo_fiscal(date(2026, 10, 1), HOY) == "2026-10"
    for malo in ("13/2026", "1/2026", "2026-10", "01/2027", "12/1999", ""):
        with pytest.raises(v.ValorInvalido):
            v.periodo_fiscal(malo, HOY)


def test_clave_de_acceso_opcional_de_49_digitos_con_modulo_11():
    buena = ca.generar(date(2026, 11, 3), "factura", "1790012345001", "001001", 7)
    assert v.clave_acceso("") is None and v.clave_acceso(buena) == buena
    mala = buena[:-1] + str((int(buena[-1]) + 1) % 10)
    for clave in (mala, buena[:-1], buena + "1", "x" * 49):
        with pytest.raises(v.ValorInvalido):
            v.clave_acceso(clave)
    assert v.clave_describe(buena, "factura", "1790012345001", "001-001-000000007", date(2026, 11, 3))
    assert not v.clave_describe(buena, "factura", "1790012345001", "001-001-000000008", date(2026, 11, 3))
    assert not v.clave_describe(buena, "retencion", "1790012345001", "001-001-000000007", date(2026, 11, 3))


def test_numeros():
    assert v.dinero("1234.5") == Decimal("1234.50") and v.dinero("12,30") == Decimal("12.30")
    assert v.dinero(0.1 + 0.2) == Decimal("0.30")          # ruido de un número de Excel
    for malo in ("-1", "1.234,50", "1e3", "abc", "", "10.005", "1000000000", True, "NaN", "Infinity"):
        with pytest.raises(v.ValorInvalido):
            v.dinero(malo)
    assert v.cantidad("") == 1 and v.cantidad("2.5") == Decimal("2.5")
    for mala in ("0", "101", "-2"):
        with pytest.raises(v.ValorInvalido):
            v.porcentaje(mala)


@pytest.mark.parametrize("entrada,salida", [
    ('=HYPERLINK("http://x","y")', 'HYPERLINK("http://x","y")'), ("+1+1", "1+1"), ("-2+3", "2+3"),
    ("@SUM(A1)", "SUM(A1)"), ("  =  =cmd|' /C calc'!A0", "cmd|' /C calc'!A0"), ("Pan\x00 de\tyema", "Pan de yema")])
def test_los_textos_no_pueden_empezar_como_formula(entrada, salida):
    assert v.texto_seguro(entrada) == salida


# ------------------------------------------------------------------ consistencia de totales
def _factura(**cambios):
    datos = {"operacion": "venta", "tipo_identificacion": "ruc", "identificacion": "1790012345001",
             "nombre": "Cliente", "fecha": "2026-11-03", "numero": "001-001-000000001", "iva": "15.00",
             "total": "135.00"}
    datos.update(cambios)
    lineas = [{"descripcion": "A", "cantidad": "1", "base_imponible": "100", "tarifa_iva": "15"},
              {"descripcion": "B", "cantidad": "2", "base_imponible": "20", "tarifa_iva": "0"}]
    return formularios.leer("factura", datos, lineas, tarifas=TARIFAS, hoy=HOY)


def _campos(llamada) -> set[str]:
    with pytest.raises(formularios.DatosInvalidos) as e:
        llamada()
    return {x.campo for x in e.value.errores}


def test_factura_coherente_y_tolerancia_de_un_centavo():
    c = _factura()
    assert (c.base, c.iva, c.total) == (Decimal("120.00"), Decimal("15.00"), Decimal("135.00"))
    assert [i["iva_valor"] for i in c.items] == [Decimal("15.00"), Decimal("0.00")]
    assert _factura(total="135.01").total == Decimal("135.01")
    assert _factura(iva="15.01", total="135.01").iva == Decimal("15.01")


def test_totales_que_no_cuadran():
    assert "total" in _campos(lambda: _factura(total="135.02"))
    assert "iva" in _campos(lambda: _factura(iva="15.02", total="135.02"))
    assert {"iva", "total"} <= _campos(lambda: _factura(iva="", total=""))


def test_campos_obligatorios_y_tarifa_no_configurada():
    assert {"numero", "fecha", "identificacion", "iva", "total", "descripcion"} - _campos(
        lambda: formularios.leer("factura", {}, [], tarifas=TARIFAS, hoy=HOY)) <= {"identificacion", "iva", "total"}
    linea = {"descripcion": "A", "base_imponible": "10", "tarifa_iva": "12"}
    assert "tarifa_iva" in _campos(lambda: formularios.leer("factura", {}, [linea], tarifas=TARIFAS, hoy=HOY))


def test_compra_exige_ruc_y_se_puede_desactivar():
    assert _factura(operacion="compra").operacion == "compra"
    assert "identificacion" in _campos(lambda: _factura(operacion="compra", tipo_identificacion="cedula",
                                                        identificacion=CEDULA))
    datos = {"operacion": "compra"}
    with pytest.raises(formularios.DatosInvalidos) as e:
        formularios.leer("factura", datos, [], tarifas=TARIFAS, permitir_compras=False, hoy=HOY)
    assert "operacion" in {x.campo for x in e.value.errores}


def test_retencion_valor_igual_a_base_por_porcentaje():
    datos = {"tipo_identificacion": "ruc", "identificacion": "1790012345001", "nombre": "Proveedor",
             "fecha": "2026-11-12", "numero": "001-001-000000009", "periodo_fiscal": "10/2026"}
    linea = {"impuesto": "renta", "codigo": "312", "porcentaje": "1.75", "base_imponible": "100",
             "valor_retenido": "1.75", "sustento_numero": "001-002-000000123", "sustento_fecha": ""}
    c = formularios.leer("retencion", datos, [linea], tarifas=TARIFAS, hoy=HOY)
    assert (c.total, c.periodo_fiscal, c.operacion) == (Decimal("1.75"), "2026-10", "compra")

    def con(**cambios):
        return lambda: formularios.leer("retencion", datos, [{**linea, **cambios}], tarifas=TARIFAS, hoy=HOY)

    assert "valor_retenido" in _campos(con(valor_retenido="1.77"))
    assert "impuesto" in _campos(con(impuesto="isd"))
    assert "sustento_numero" in _campos(con(sustento_numero=""))
    assert "sustento_fecha" in _campos(con(sustento_fecha="2026-11-30"))
    assert "codigo" in _campos(lambda: formularios.leer("retencion", datos, [linea, linea], tarifas=TARIFAS, hoy=HOY))
