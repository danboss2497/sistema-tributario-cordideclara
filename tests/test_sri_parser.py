"""RF-SRI-05 y RN-01: lectura del XML del SRI sin IA, y clave de acceso de 49 dígitos."""
from datetime import date
from decimal import Decimal

import pytest

from app.modules.sri import clave_acceso as ca
from app.modules.sri import ejemplos, parser
from tests.ayudas_sri import PROVEEDOR, factura, nota_credito, numero_de, retencion

RUC = "1712345678001"


# ------------------------------------------------------------------ clave de acceso
def test_clave_generada_es_valida_y_tiene_49_digitos():
    clave = ca.generar(date(2026, 11, 3), "factura", PROVEEDOR[0], "001002", 12345)
    assert len(clave) == 49 and clave.isdigit()
    partes = ca.validar(clave)
    assert partes.fecha == date(2026, 11, 3) and partes.ruc == PROVEEDOR[0] and partes.numero == "001-002-000012345"


@pytest.mark.parametrize("clave", ["", "123", "1" * 48, "1" * 50, "a" * 49, "١" * 49, " " * 49])
def test_clave_con_formato_incorrecto_se_rechaza(clave):
    with pytest.raises(ca.ClaveInvalida):
        ca.validar(clave)


def test_clave_con_digito_verificador_incorrecto_se_rechaza():
    clave = ca.generar(date(2026, 11, 3), "factura", PROVEEDOR[0], "001002", 1)
    malo = clave[:-1] + str((int(clave[-1]) + 1) % 10)
    with pytest.raises(ca.ClaveInvalida, match="verificador"):
        ca.validar(malo)


def test_clave_con_fecha_imposible_se_rechaza():
    base = "31022026" + "01" + PROVEEDOR[0] + "2" + "001002" + "000000001" + "12345678" + "1"
    with pytest.raises(ca.ClaveInvalida, match="fecha"):
        ca.validar(base + str(ca.digito_verificador(base)))


# ------------------------------------------------------------------ factura
def test_factura_dentro_del_sobre_de_autorizacion():
    clave, xml = factura(RUC, secuencial=12345, lineas=[("Arroz 1 kg", 2, "1.25", 0), ("Aceite 1 L", 1, "3.50", 15)])
    d = parser.parsear(xml)
    assert (d.tipo, d.clave_acceso, d.numero) == ("factura", clave, "001-002-000012345")
    assert d.fecha_emision == date(2026, 11, 3)
    assert (d.emisor_ruc, d.emisor_razon_social) == PROVEEDOR
    assert (d.receptor_identificacion, d.receptor_nombre) == (RUC, "Comercial Andina S.A.")
    assert d.base_imponible == Decimal("6.00") and d.iva == Decimal("0.53") and d.total == Decimal("6.53")
    assert d.numero_autorizacion == clave and d.fecha_autorizacion is not None
    assert len(d.items) == 2
    assert d.items[1].descripcion == "Aceite 1 L" and d.items[1].iva_porcentaje == Decimal("15")
    assert d.items[1].iva_valor == Decimal("0.53") and d.items[0].iva_valor == Decimal("0.00")


def test_factura_sin_sobre_se_lee_igual():
    _, con = factura(RUC, secuencial=7)
    _, sin = factura(RUC, secuencial=7, con_sobre=False)
    a, b = parser.parsear(con), parser.parsear(sin)
    assert (a.clave_acceso, a.total, a.base_imponible, a.iva) == (b.clave_acceso, b.total, b.base_imponible, b.iva)
    assert b.numero_autorizacion is None


def test_varios_tipos_de_iva_en_una_factura():
    _, xml = factura(RUC, lineas=[("A", 1, "10.00", 15), ("B", 2, "5.00", 5), ("C", 1, "2.00", 0)])
    d = parser.parsear(xml)
    assert d.base_imponible == Decimal("22.00") and d.iva == Decimal("2.00")   # 1.50 + 0.50
    assert d.total == Decimal("24.00")


# ------------------------------------------------------------------ nota de crédito (RF-SRI-10)
def test_nota_de_credito_trae_el_documento_que_modifica():
    clave, xml = nota_credito(RUC, "001-002-000012345", fecha=date(2026, 11, 10), fecha_modificado=date(2026, 11, 3))
    d = parser.parsear(xml)
    assert d.tipo == "nota_credito" and d.clave_acceso == clave
    assert (d.cod_doc_modificado, d.numero_modificado, d.fecha_modificado) == ("01", "001-002-000012345", date(2026, 11, 3))
    assert d.total == Decimal("4.03") and d.motivo == "Devolución de mercadería"
    assert d.items[0].descripcion == "Aceite 1 L"


# ------------------------------------------------------------------ retención
@pytest.mark.parametrize("version", ["1.0.0", "2.0.0"])
def test_retencion_en_las_dos_versiones(version):
    clave, xml = retencion(RUC, "001-002-000012345", version=version)
    d = parser.parsear(xml)
    assert d.tipo == "retencion" and d.clave_acceso == clave
    assert (d.receptor_identificacion, d.emisor_ruc) == (RUC, PROVEEDOR[0])
    assert d.periodo_fiscal == "2026-11"                       # RN-05: periodo del comprobante
    assert d.total == Decimal("6.25") and d.base_imponible == 0 and d.iva == 0
    renta, iva = d.items
    assert (renta.impuesto, renta.codigo_retencion, renta.valor_retenido) == ("renta", "312", Decimal("1.75"))
    assert (iva.impuesto, iva.porcentaje_retenido, iva.valor_retenido) == ("iva", Decimal("30"), Decimal("4.50"))
    assert renta.doc_sustento_numero == "001-002-000012345" and renta.doc_sustento_fecha == date(2026, 11, 3)


# ------------------------------------------------------------------ rechazos
def test_no_autorizado_se_rechaza():
    _, xml = factura(RUC, con_sobre=False)
    sobre = ejemplos.sobre_autorizacion(xml.decode(), "1" * 49, date(2026, 11, 3), estado="NO AUTORIZADO")
    with pytest.raises(parser.XMLInvalido, match="no está autorizado"):
        parser.parsear(sobre)


@pytest.mark.parametrize("contenido,mensaje", [
    (b"", "vacío"),
    (b"esto no es xml", "XML válido"),
    (b"<factura><infoTributaria>", "XML válido"),
    (b"<algo/>", "no es un comprobante"),
    (b"<notaDebito/>", "nota de débito"),
    (b"<factura/>", "infoTributaria"),
    (b'<!DOCTYPE x [<!ENTITY a "b">]><factura/>', "no permitidas"),
])
def test_archivos_que_no_son_comprobantes_se_rechazan_con_mensaje_claro(contenido, mensaje):
    with pytest.raises(parser.XMLInvalido, match=mensaje):
        parser.parsear(contenido)


def test_ataque_billion_laughs_se_rechaza_sin_consumir_memoria():
    bomba = (b'<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
             b'<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">]><factura>&c;</factura>')
    with pytest.raises(parser.XMLInvalido):
        parser.parsear(bomba)


def test_xml_demasiado_grande_se_rechaza():
    with pytest.raises(parser.XMLInvalido, match="demasiado grande"):
        parser.parsear(b"<factura>" + b"a" * (parser.MAX_XML_BYTES + 1) + b"</factura>")


def test_clave_que_no_coincide_con_el_contenido_se_rechaza():
    clave, xml = factura(RUC, secuencial=500, con_sobre=False)
    otra = ca.generar(date(2026, 11, 3), "factura", PROVEEDOR[0], "001002", 501)   # válida, pero de OTRO número
    alterado = xml.decode().replace(clave, otra).encode()
    with pytest.raises(parser.XMLInvalido, match="no coincide"):
        parser.parsear(alterado)


def test_xml_con_valores_no_numericos_se_rechaza():
    _, xml = factura(RUC, con_sobre=False)
    roto = xml.decode().replace("<importeTotal>6.53</importeTotal>", "<importeTotal>abc</importeTotal>").encode()
    with pytest.raises(parser.XMLInvalido, match="numérico"):
        parser.parsear(roto)


def test_numero_de_clave_coincide_con_numero_del_xml():
    clave, xml = factura(RUC)
    assert parser.parsear(xml).numero == numero_de(clave)
