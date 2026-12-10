"""RF-IA-02 a 07, RN-03 y RN-04 con la IA simulada: respuesta válida e inválida, umbral, revisión, correcciones,
reglas por proveedor, distribución por ítem y caché."""
import json
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models.auditoria import Auditoria
from app.models.ia import Clasificacion, ClasificacionItem, HistorialClasificacion, ReglaProveedor
from app.modules.documentos import servicio as docs
from app.modules.ia import esquemas, servicio
from tests.ayudas import enviar, ver
from tests.ayudas_ia import (categorias, clas, consumos, contar, doc, en_cola, escenario, ia, importar,  # noqa: F401
                             marcar_eliminado, nueva_factura, nueva_nota, proveedor_nuevo, usuario_de)
from tests.ayudas_sri import factura, retencion


def _clasificar(c, doc_id, **datos):
    r = enviar(c, f"/documentos/{doc_id}/clasificar", **datos)
    assert r.status_code == 303, r.text
    return r


def _historial(doc_id):
    with SessionLocal() as db:
        return list(db.scalars(select(HistorialClasificacion).where(HistorialClasificacion.documento_id == doc_id)
                               .order_by(HistorialClasificacion.id)))


# ------------------------------------------------------------------ respuesta válida (RF-IA-02/03)
def test_json_valido_guarda_categoria_confianza_justificacion_origen_usuario_y_consumo(ia):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    cats = categorias()
    ia.por_palabra = {"arroz": (0, 0.91), "aceite": (0, 0.88)}
    _clasificar(c, did)

    d, k = doc(did), clas(did)
    assert d.estado == "clasificado" and d.categoria_id == cats[0][0]
    assert [i.categoria_id for i in d.items] == [cats[0][0]] * 2
    assert (k.origen, k.estado, k.modelo, k.usuario_id) == ("ia", "clasificado", "gpt-4o-mini", usuario_de(c).id)
    assert k.confianza == Decimal("0.880") and k.justificacion and k.creado_en
    assert (k.tokens_entrada, k.tokens_salida) == (500, 100)
    [gasto] = consumos(c)
    assert (gasto.tokens_entrada, gasto.tokens_salida, gasto.resultado) == (500, 100, "ok")
    assert gasto.costo_usd == Decimal("0.000135")      # 500 × 0,15 + 100 × 0,60 por millón
    assert en_cola(did).estado == "clasificado" and ia.llamadas == 1
    assert [(h.accion, h.categoria_nueva_id, h.origen_nuevo) for h in _historial(did)] == [("clasificar", cats[0][0], "ia")]
    assert contar(Auditoria, Auditoria.accion == "documento.clasificar", Auditoria.entidad_id == str(did),
                  Auditoria.usuario_id == usuario_de(c).id) == 1


def test_las_categorias_ofrecidas_son_las_activas_y_el_esquema_es_estricto(ia):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    _clasificar(c, did)
    formato = ia.cuerpo()["text"]["format"]
    item = formato["schema"]["properties"]["items"]["items"]
    assert formato["type"] == "json_schema" and formato["strict"] is True
    assert item["properties"]["categoria"]["enum"] == [n for _, n in categorias()]
    assert item["additionalProperties"] is False and set(item["required"]) == set(item["properties"])


# ------------------------------------------------------------------ respuesta inválida (RF-IA-03)
def _item(**cambios):
    d = {"n": 1, "categoria": "Alimentación", "confianza": 0.9, "justificacion": "Comida."}
    d.update(cambios)
    return d


@pytest.mark.parametrize("texto", [
    "esto no es JSON", "", "[]", '{"items": "x"}', '{"otra": []}',
    json.dumps({"items": [_item(categoria="Mascotas")]}),          # categoría fuera de la lista
    json.dumps({"items": [_item(confianza=1.5)]}),                 # confianza fuera de 0-1
    json.dumps({"items": [_item(confianza=-0.1)]}),
    json.dumps({"items": [_item(confianza="0.9")]}),
    json.dumps({"items": [_item(confianza=True)]}),
    '{"items": [{"n": 1, "categoria": "Alimentación", "confianza": NaN, "justificacion": "x"}]}',
    json.dumps({"items": [_item(justificacion="   ")]}),
    json.dumps({"items": [_item(sobra=1)]}),
    json.dumps({"items": []}),                                     # falta el ítem
    json.dumps({"items": [_item(), _item()]}),                     # repetido
    json.dumps({"items": [_item(n=2)]}),
])
def test_respuestas_invalidas_se_rechazan(texto):
    with pytest.raises(esquemas.RespuestaInvalida):
        esquemas.validar(texto, ["Alimentación", "Vivienda"], 1)


def test_respuesta_valida_se_acepta_y_la_justificacion_se_recorta():
    [i] = esquemas.validar(json.dumps({"items": [_item(confianza=1, justificacion="a" * 900)]}), ["Alimentación"], 1)
    assert i.confianza == 1 and len(i.justificacion) == esquemas.MAX_JUSTIFICACION


def test_json_invalido_se_reintenta_una_vez_y_si_luego_es_valido_se_guarda(ia):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    ia.guion = [("texto", "no soy json")]
    _clasificar(c, did)
    assert ia.llamadas == 2 and doc(did).estado == "clasificado"
    assert [g.resultado for g in consumos(c)] == ["respuesta_invalida", "ok"]   # lo gastado se registra siempre


@pytest.mark.parametrize("mala", [
    ("texto", "no soy json"),
    ("texto", json.dumps({"items": [_item(categoria="Mascotas"), _item(n=2, categoria="Mascotas")]})),
    ("texto", json.dumps({"items": [_item(confianza=7), _item(n=2, confianza=7)]})),
    ("cuerpo", {"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal", "refusal": "no"}]}]}),
    ("cuerpo", {"status": "incomplete", "output": [], "usage": {"input_tokens": 10, "output_tokens": 5}}),
])
def test_invalido_dos_veces_queda_pendiente_de_revision_manual(ia, mala):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    ia.guion = [mala, mala]
    _clasificar(c, did)

    d, k = doc(did), clas(did)
    assert ia.llamadas == 2                                   # reintento limitado
    assert (d.estado, d.categoria_id, k.estado, k.categoria_id) == ("requiere_revision", None, "revision_manual", None)
    assert (en_cola(did).estado, en_cola(did).codigo_error) == ("error", "respuesta_invalida")
    assert "revisión manual" in ver(c, f"/documentos/{did}")
    enviar(c, "/ia/clasificar-pendientes")                    # no se vuelve a gastar solo
    assert ia.llamadas == 2
    # y no se puede validar hasta que una persona asigne la categoría (RN-04)
    enviar(c, f"/documentos/{did}/validar")
    assert doc(did).estado == "requiere_revision"
    enviar(c, f"/documentos/{did}/confirmar")                 # sin categoría no hay nada que confirmar
    assert doc(did).estado == "requiere_revision"


def test_reclasificar_con_respuesta_invalida_conserva_la_clasificacion_anterior(ia):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    _clasificar(c, did)
    antes = doc(did).categoria_id
    ia.guion = [("texto", "x"), ("texto", "x")]
    _clasificar(c, did, forzar="on")
    assert (doc(did).categoria_id, doc(did).estado, clas(did).estado) == (antes, "clasificado", "clasificado")


# ------------------------------------------------------------------ umbral y RN-04 (RF-IA-05)
@pytest.mark.parametrize("confianza, estado", [(0.69, "requiere_revision"), (0.6999, "requiere_revision"),
                                               (0.70, "clasificado"), (1.0, "clasificado")])
def test_umbral_de_confianza(ia, confianza, estado):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    ia.por_palabra = {"aceite": (0, confianza)}
    _clasificar(c, did)
    assert doc(did).estado == estado
    assert ("Requiere revisión</span>" in ver(c, f"/documentos/{did}")) == (estado == "requiere_revision")


def test_el_umbral_es_configurable(ia, monkeypatch):
    monkeypatch.setattr(settings, "IA_UMBRAL_CONFIANZA", 0.99)
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    _clasificar(c, did)
    assert doc(did).estado == "requiere_revision"


@pytest.mark.parametrize("revisar", ["confirmar", "corregir"])
def test_rn04_baja_confianza_no_se_valida_sin_revision_de_un_usuario(ia, revisar):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    ia.por_palabra = {"arroz": (0, 0.4)}
    _clasificar(c, did)

    enviar(c, f"/documentos/{did}/validar")
    assert doc(did).estado == "requiere_revision"
    assert "No se puede validar" in ver(c, f"/documentos/{did}")
    with SessionLocal() as db:                                  # tampoco llamando al servicio directamente
        usuario = usuario_de(c)
        with pytest.raises(servicio.ErrorClasificacion):
            servicio.validar(db, usuario, docs.obtener(db, usuario, did))

    if revisar == "confirmar":
        enviar(c, f"/documentos/{did}/confirmar")
        assert (clas(did).origen, clas(did).estado) == ("ia", "revisado")
    else:
        enviar(c, f"/documentos/{did}/categoria", categoria_id=str(categorias()[1][0]))
        assert (clas(did).origen, clas(did).estado) == ("manual", "revisado")
    assert doc(did).estado == "clasificado"
    enviar(c, f"/documentos/{did}/validar")
    assert doc(did).estado == "validado"
    assert [h.accion for h in _historial(did)][-1] == "validar"
    assert contar(Auditoria, Auditoria.accion == "documento.validar", Auditoria.entidad_id == str(did)) == 1


def test_un_documento_sin_clasificar_no_se_valida(ia):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    enviar(c, f"/documentos/{did}/validar")
    assert doc(did).estado == "pendiente_clasificacion" and ia.llamadas == 0


# ------------------------------------------------------------------ caché y protección de lo manual
def test_cache_no_se_llama_dos_veces_salvo_que_se_pida(ia):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    _clasificar(c, did)
    _clasificar(c, did)
    enviar(c, "/ia/clasificar-pendientes")
    assert ia.llamadas == 1
    _clasificar(c, did, forzar="on")
    assert ia.llamadas == 2


@pytest.mark.parametrize("decision", ["manual", "validado"])
def test_nunca_se_pisa_una_decision_del_usuario_sin_confirmacion(ia, decision):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    cats = categorias()
    if decision == "manual":
        enviar(c, f"/documentos/{did}/categoria", categoria_id=str(cats[2][0]))
    else:
        _clasificar(c, did)
        enviar(c, f"/documentos/{did}/validar")
        cats = [cats[0], cats[0], cats[0]]
    llamadas = ia.llamadas
    _clasificar(c, did, forzar="on")
    assert ia.llamadas == llamadas and doc(did).categoria_id == cats[2][0]
    ia.por_palabra = {"arroz": (3, 0.9), "aceite": (3, 0.9)}
    _clasificar(c, did, forzar="on", sobrescribir="on")
    assert ia.llamadas == llamadas + 1 and doc(did).categoria_id == categorias()[3][0] and clas(did).origen == "ia"


def test_si_el_usuario_corrige_mientras_la_ia_responde_gana_el_usuario(ia):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    elegida = categorias()[4][0]

    def corregir_y_responder(request):
        with SessionLocal() as db:
            usuario = usuario_de(c)
            servicio.corregir_documento(db, usuario, docs.obtener(db, usuario, did), elegida)
            db.commit()
        return ia.normal(request)

    ia.guion = [corregir_y_responder]
    _clasificar(c, did)
    assert (doc(did).categoria_id, clas(did).origen) == (elegida, "manual")
    assert len(consumos(c)) == 1                              # la llamada hecha sí cuenta en el consumo


def test_si_se_valida_mientras_se_reclasifica_no_se_pisa(ia):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    _clasificar(c, did)

    def validar_y_responder(request):
        with SessionLocal() as db:
            usuario = usuario_de(c)
            servicio.validar(db, usuario, docs.obtener(db, usuario, did))
            db.commit()
        ia.por_palabra = {"arroz": (3, 0.9), "aceite": (3, 0.9)}
        return ia.normal(request)

    ia.guion = [validar_y_responder]
    _clasificar(c, did, forzar="on")
    assert (doc(did).estado, doc(did).categoria_id) == ("validado", categorias()[0][0])


# ------------------------------------------------------------------ por ítem y distribución (RF-IA-04)
def test_factura_mixta_distribuye_base_e_iva_y_las_sumas_cuadran(ia):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc, lineas=[("Arroz", 3, "0.35", 15), ("Paracetamol", 1, "0.35", 15),
                                                ("Cuaderno", 1, "0.35", 15), ("Leche", 1, "2.00", 0)])
    cats = categorias()
    ia.por_palabra = {"paracetamol": (2, 0.9), "cuaderno": (3, 0.9)}
    _clasificar(c, did)
    d = doc(did)
    assert d.categoria_id == cats[0][0] and clas(did).justificacion.startswith("Factura mixta:")
    reparto = servicio.distribucion(d)
    assert {cat for cat, _, _ in reparto} == {cats[0][0], cats[2][0], cats[3][0]}
    assert sum(b for _, b, _ in reparto) == d.base_imponible
    assert sum(v for _, _, v in reparto) == d.iva
    pagina = ver(c, f"/documentos/{did}")
    assert "Distribución por categoría" in pagina
    assert "(mixta)" in ver(c, "/documentos")


@pytest.mark.parametrize("total, pesos", [("10.00", [1, 1, 1]), ("0.01", [1, 1]), ("100.00", ["33.33", "33.33", "33.35"]),
                                          ("5.00", [0, 0]), ("0.00", [3, 4]), ("12.34", [7, 0, 11, 13])])
def test_reparto_al_centavo_sin_perder_ni_sobrar(total, pesos):
    partes = servicio._repartir(Decimal(total), [Decimal(str(p)) for p in pesos])
    assert sum(partes) == Decimal(total) and all(p >= 0 and p == p.quantize(Decimal("0.01")) for p in partes)


def test_la_distribucion_usa_los_totales_del_documento_aunque_difieran_de_las_lineas_en_centavos(ia):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc, lineas=[("Arroz", 1, "1.11", 15), ("Paracetamol", 1, "2.22", 15)])
    ia.por_palabra = {"paracetamol": (2, 0.9)}
    _clasificar(c, did)
    d = doc(did)
    d.base_imponible, d.iva = Decimal("3.34"), Decimal("0.49")   # el comprobante redondea por tarifa
    reparto = servicio.distribucion(d)
    assert (sum(b for _, b, _ in reparto), sum(v for _, _, v in reparto)) == (Decimal("3.34"), Decimal("0.49"))


def test_el_filtro_por_categoria_incluye_facturas_mixtas(ia):
    c, cid, ruc = escenario()
    did, numero = nueva_factura(c, cid, ruc, lineas=[("Arroz", 10, "1.00", 0), ("Paracetamol", 1, "1.00", 0)])
    ia.por_palabra = {"paracetamol": (2, 0.9)}
    _clasificar(c, did)
    assert numero in ver(c, f"/documentos?categoria={categorias()[2][0]}")
    assert numero not in ver(c, f"/documentos?categoria={categorias()[5][0]}")


def test_corregir_un_item_recalcula_el_documento_y_deja_historial(ia):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    cats = categorias()
    ia.por_palabra = {"arroz": (0, 0.5), "aceite": (0, 0.5)}
    _clasificar(c, did)
    arroz, aceite = doc(did).items
    enviar(c, f"/documentos/{did}/items/{aceite.id}/categoria", categoria_id=str(cats[2][0]))
    d = doc(did)
    assert [i.categoria_id for i in d.items] == [cats[0][0], cats[2][0]]
    assert d.estado == "requiere_revision"                    # el otro ítem sigue sin revisar
    enviar(c, f"/documentos/{did}/items/{arroz.id}/categoria", categoria_id=str(cats[0][0]))
    assert (doc(did).estado, clas(did).origen, clas(did).estado) == ("clasificado", "manual", "revisado")
    assert doc(did).categoria_id == cats[2][0]                # ahora «aceite» (3,50) pesa más que «arroz» (2,50)
    cambios = [h for h in _historial(did) if h.accion == "corregir"]
    assert [(h.documento_item_id, h.categoria_anterior_id, h.categoria_nueva_id) for h in cambios] == [
        (aceite.id, cats[0][0], cats[2][0]), (arroz.id, cats[0][0], cats[0][0])]


# ------------------------------------------------------------------ corrección, historial y reglas (RF-IA-06/07)
def test_correccion_manual_guarda_origen_usuario_historial_y_regla_que_se_aplica_antes_de_la_ia(ia):
    c, cid, ruc = escenario()
    prov = proveedor_nuevo("Farmacia Central")
    cats = categorias()
    did, _ = nueva_factura(c, cid, ruc, proveedor=prov)
    _clasificar(c, did)
    enviar(c, f"/documentos/{did}/categoria", categoria_id=str(cats[2][0]), recordar="on")

    d, k = doc(did), clas(did)
    assert (d.categoria_id, k.origen, k.estado, k.usuario_id) == (cats[2][0], "manual", "revisado", usuario_de(c).id)
    assert [(h.accion, h.origen_anterior, h.categoria_anterior_id, h.categoria_nueva_id) for h in _historial(did)][-1] == (
        "corregir", "ia", cats[0][0], cats[2][0])
    assert contar(Auditoria, Auditoria.accion == "documento.corregir_categoria", Auditoria.entidad_id == str(did)) == 1
    assert "Historial de cambios (2)" in ver(c, f"/documentos/{did}")

    otra, _ = nueva_factura(c, cid, ruc, proveedor=prov)
    llamadas = ia.llamadas
    _clasificar(c, otra)
    assert ia.llamadas == llamadas                            # la regla evita consultar a la IA
    assert (doc(otra).categoria_id, clas(otra).origen, doc(otra).estado) == (cats[2][0], "regla", "clasificado")

    with SessionLocal() as db:
        regla = db.scalar(select(ReglaProveedor).where(ReglaProveedor.contribuyente_id == cid))
    assert (regla.proveedor_ruc, regla.usos, regla.activa) == (prov[0], 1, True)

    enviar(c, f"/ia/reglas/{regla.id}/desactivar")
    tercera, _ = nueva_factura(c, cid, ruc, proveedor=prov)
    _clasificar(c, tercera)
    assert ia.llamadas == llamadas + 1 and clas(tercera).origen == "ia"

    enviar(c, f"/ia/reglas/{regla.id}/activar")
    enviar(c, f"/ia/reglas/{regla.id}/eliminar")
    assert prov[1] not in ver(c, "/ia/reglas")
    cuarta, _ = nueva_factura(c, cid, ruc, proveedor=prov)
    _clasificar(c, cuarta)
    assert clas(cuarta).origen == "ia"
    with SessionLocal() as db:                                # borrado lógico (RN-07)
        assert db.get(ReglaProveedor, regla.id).eliminado_en is not None
    enviar(c, f"/documentos/{cuarta}/categoria", categoria_id=str(cats[1][0]), recordar="on")
    with SessionLocal() as db:                                # volver a recordar restaura la misma regla
        r = db.get(ReglaProveedor, regla.id)
        assert (r.eliminado_en, r.activa, r.categoria_id) == (None, True, cats[1][0])


def test_la_regla_de_un_contribuyente_no_afecta_a_otro(ia):
    prov = proveedor_nuevo()
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc, proveedor=prov)
    enviar(c, f"/documentos/{did}/categoria", categoria_id=str(categorias()[2][0]), recordar="on")
    c2, cid2, ruc2 = escenario()
    otra, _ = nueva_factura(c2, cid2, ruc2, proveedor=prov)
    _clasificar(c2, otra)
    assert clas(otra).origen == "ia" and ia.llamadas == 1


def test_sin_recordar_no_se_crea_regla_y_una_categoria_inactiva_o_inexistente_se_rechaza(ia):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    for mala in ("999999", "", "abc"):
        enviar(c, f"/documentos/{did}/categoria", categoria_id=mala)
        assert doc(did).categoria_id is None and clas(did) is None
    enviar(c, f"/documentos/{did}/categoria", categoria_id=str(categorias()[1][0]))
    assert contar(ReglaProveedor, ReglaProveedor.contribuyente_id == cid) == 0


# ------------------------------------------------------------------ notas de crédito y retenciones (RN-03)
def test_la_nota_de_credito_hereda_la_categoria_de_su_factura_sin_llamar_a_la_ia(ia):
    c, cid, ruc = escenario()
    prov = proveedor_nuevo()
    fid, numero = nueva_factura(c, cid, ruc, proveedor=prov)
    nid = nueva_nota(c, cid, ruc, numero, prov)
    cats = categorias()
    _clasificar(c, nid)
    assert clas(nid) is None and en_cola(nid).codigo_error == "sin_factura" and ia.llamadas == 0

    _clasificar(c, fid)                                       # la nota sigue sola a su factura
    assert (doc(nid).categoria_id, clas(nid).origen, doc(nid).estado) == (cats[0][0], "factura", "clasificado")
    assert ia.llamadas == 1

    enviar(c, f"/documentos/{fid}/categoria", categoria_id=str(cats[2][0]))
    assert doc(nid).categoria_id == cats[2][0]
    enviar(c, f"/documentos/{nid}/categoria", categoria_id=str(cats[1][0]))
    enviar(c, f"/documentos/{fid}/categoria", categoria_id=str(cats[3][0]))
    assert doc(nid).categoria_id == cats[1][0]                # la decisión manual de la nota se respeta


def test_ventas_y_retenciones_no_se_clasifican(ia):
    c, cid, ruc = escenario()
    _, xml = retencion(ruc, "001-002-000000001")
    rid = importar(c, cid, xml)
    _, xml = factura("1790012345001", proveedor=(ruc, "Comercial Andina S.A."))
    vid = importar(c, cid, xml)                                # el contribuyente es el emisor: es una venta
    for did in (rid, vid):
        _clasificar(c, did)
        enviar(c, f"/documentos/{did}/categoria", categoria_id=str(categorias()[0][0]))
        assert doc(did).categoria_id is None and clas(did) is None and en_cola(did) is None
        assert 'id="clasificacion"' not in ver(c, f"/documentos/{did}")
    enviar(c, "/ia/clasificar-pendientes")
    assert ia.llamadas == 0


# ------------------------------------------------------------------ integración con las fases 1 y 2
def test_restaurar_un_documento_eliminado_descarta_su_clasificacion(ia):
    c, cid, ruc = escenario()
    _, xml = factura(ruc, proveedor=proveedor_nuevo())
    did = importar(c, cid, xml)
    _clasificar(c, did)
    marcar_eliminado(did)
    with SessionLocal() as db:
        from app.models.contribuyente import Contribuyente
        r = docs.importar_xml(db, db.get(Contribuyente, cid), xml, usuario_id=usuario_de(c).id, via="xml_manual")
        db.commit()
    assert r.estado == "nuevo" and r.documento.id == did
    assert (doc(did).estado, doc(did).categoria_id) == ("pendiente_clasificacion", None)
    assert clas(did) is None and contar(ClasificacionItem, ClasificacionItem.documento_id == did) == 0
    assert len(_historial(did)) == 1                          # el historial se conserva


def test_eliminar_los_datos_del_titular_borra_reglas_y_justificaciones(ia):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    _clasificar(c, did)
    enviar(c, f"/documentos/{did}/categoria", categoria_id=str(categorias()[1][0]), recordar="on")
    from app.models.contribuyente import Contribuyente
    from app.modules.usuarios import titular
    with SessionLocal() as db:
        assert titular.exportar(db.get(Contribuyente, cid), db)["documentos"][0]["categoria"] == categorias()[1][1]
        titular.eliminar_datos(db, db.get(Contribuyente, cid), usuario_de(c).id)
        db.commit()
    assert contar(ReglaProveedor, ReglaProveedor.contribuyente_id == cid) == 0
    assert contar(Clasificacion, Clasificacion.documento_id == did, Clasificacion.justificacion != "") == 0
    assert contar(ClasificacionItem, ClasificacionItem.documento_id == did, ClasificacionItem.justificacion != "") == 0
