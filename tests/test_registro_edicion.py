"""Regresión: editar enviando el formulario tal como lo arma la pantalla (todos los campos, líneas en blanco incluidas)."""
from datetime import date
from html.parser import HTMLParser

import pytest

from app.modules.sri import clave_acceso as ca
from tests.ayudas import ver
from tests.ayudas_ia import doc, escenario
from tests.ayudas_registro import (bitacora, documentos, factura_form, guardar, nota_form, post, rechazado,
                                   retencion_form)

TIPOS = ("factura", "nota_credito", "retencion")


class _Formulario(HTMLParser):
    """Campos (nombre → lista de valores) del formulario cuya acción es `accion`, como los enviaría el navegador."""
    def __init__(self, accion: str):
        super().__init__()
        self.accion, self.campos, self.dentro, self.select, self.opciones = accion, {}, False, None, []

    def handle_starttag(self, etiqueta, atributos):
        a = dict(atributos)
        if etiqueta == "form":
            self.dentro = a.get("action") == self.accion
        elif not self.dentro:
            return
        elif etiqueta == "input" and a.get("type") != "file" and a.get("name"):
            self.campos.setdefault(a["name"], []).append(a.get("value") or "")
        elif etiqueta == "select":
            self.select, self.opciones = a.get("name"), []
        elif etiqueta == "option":
            self.opciones.append((a.get("value") or "", "selected" in a))

    def handle_endtag(self, etiqueta):
        if etiqueta == "form":
            self.dentro = False
        elif etiqueta == "select" and self.select:
            elegida = next((v for v, marcada in self.opciones if marcada), self.opciones[0][0])
            self.campos.setdefault(self.select, []).append(elegida)
            self.select = None


def _en_pantalla(c, did: int) -> dict:
    ruta = f"/registro-manual/{did}/editar"
    lector = _Formulario(ruta)
    lector.feed(ver(c, ruta))
    campos = {k: v if k.startswith("linea_") else v[0] for k, v in lector.campos.items()}
    campos.pop("csrf")
    return campos


def _alta(c, cid: int, tipo: str, **cambios) -> int:
    if tipo == "factura":
        return guardar(c, factura_form(cid, **cambios))
    if tipo == "retencion":
        return guardar(c, retencion_form(cid, **cambios))
    return guardar(c, nota_form(cid, guardar(c, factura_form(cid)), **cambios))


def _editar(c, did: int, datos: dict) -> None:
    r = post(c, f"/registro-manual/{did}/editar", datos)
    assert r.status_code == 303, r.text[r.text.find("No se guardó"):][:400]


def _lineas(did: int) -> list[tuple]:
    return [(i.id, i.descripcion, i.cantidad, i.base_imponible, i.iva_valor, i.valor_retenido,
             i.doc_sustento_fecha) for i in doc(did).items]


@pytest.mark.parametrize("tipo", TIPOS)
def test_editar_sin_cambiar_nada_y_con_la_clave_vacia(tipo):
    c, cid, _ = escenario()
    did = _alta(c, cid, tipo)
    antes = _lineas(did)
    datos = _en_pantalla(c, did)
    assert datos["clave_acceso"] == ""
    _editar(c, did, datos)
    assert _lineas(did) == antes and bitacora(did)[-1].detalle.endswith("sin cambios")


def test_cambiar_solo_el_proveedor_de_una_retencion_deja_antes_y_despues():
    c, cid, _ = escenario()
    did = _alta(c, cid, "retencion")
    _editar(c, did, {**_en_pantalla(c, did), "nombre": "Proveedor Cambio"})
    assert doc(did).receptor_nombre == "Proveedor Cambio" and str(doc(did).total) == "6.25"
    ultimo = bitacora(did)[-1]
    assert ultimo.accion == "registro.editar" and "nombre modificado" in ultimo.detalle


def test_quitar_la_fecha_del_sustento_de_una_retencion():
    c, cid, _ = escenario()
    did = _alta(c, cid, "retencion")
    _editar(c, did, {**_en_pantalla(c, did), "linea_sustento_fecha": ["", "", ""]})
    assert [i.doc_sustento_fecha for i in doc(did).items] == [None, None]


def _clave(tipo: str, ruc: str, numero: str, fecha: date) -> str:
    return ca.generar(fecha, tipo, ruc, numero[:3] + numero[4:7], int(numero[8:]))


@pytest.mark.parametrize("tipo,fecha", [("factura", date(2026, 11, 3)), ("nota_credito", date(2026, 11, 10)),
                                        ("retencion", date(2026, 11, 12))])
def test_editar_conservando_su_clave_real_y_rechazar_la_de_otro(tipo, fecha):
    c, cid, ruc = escenario()
    secuencial = 600 + TIPOS.index(tipo)
    numeros = [f"001-001-{secuencial:06d}{n:03d}" for n in (1, 2)]
    claves = [_clave(tipo, ruc, n, fecha) for n in numeros]
    otro = _alta(c, cid, tipo, numero=numeros[1], clave_acceso=claves[1])
    did = _alta(c, cid, tipo, numero=numeros[0], clave_acceso=claves[0])

    datos = _en_pantalla(c, did)
    assert datos["clave_acceso"] == claves[0]
    _editar(c, did, datos)
    assert doc(did).clave_acceso == claves[0]

    ruta = f"/registro-manual/{did}/editar"
    rechazado(c, {**datos, "clave_acceso": claves[1]}, "no coincide", ruta=ruta)       # clave ajena, mismo número
    rechazado(c, {**datos, "clave_acceso": claves[1], "numero": numeros[1]}, "No se admiten duplicados", ruta=ruta)
    assert (doc(did).clave_acceso, doc(did).numero, doc(otro).clave_acceso) == (claves[0], numeros[0], claves[1])


@pytest.mark.parametrize("tipo", TIPOS)
def test_no_se_puede_editar_el_numero_al_de_otro_documento(tipo):
    c, cid, _ = escenario()
    otro, did = _alta(c, cid, tipo), _alta(c, cid, tipo)
    original = doc(did).numero
    rechazado(c, {**_en_pantalla(c, did), "numero": doc(otro).numero}, "No se admiten duplicados",
              ruta=f"/registro-manual/{did}/editar")
    assert doc(did).numero == original and len({d.numero for d in documentos(cid) if d.tipo == tipo}) == 2
