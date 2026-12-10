"""RF-IA-08 y RF-IA-09: errores de la API, reintentos, cola sin pérdidas, límites de consumo y de lote."""
import threading
import time
from decimal import Decimal

import pytest

from app.config import settings
from app.database import SessionLocal
from app.models.ia import ColaIA, ConsumoIA
from app.modules.documentos import servicio as docs
from app.modules.ia import cola, consumo
from tests.ayudas import enviar, ver
from tests.ayudas_ia import (clas, consumos, contar, doc, en_cola, escenario, ia, nueva_factura,  # noqa: F401
                             usuario_de)


def _facturas(n, lineas=None):
    c, cid, ruc = escenario()
    return c, cid, [nueva_factura(c, cid, ruc, lineas=lineas)[0] for _ in range(n)]


def _pendientes(c, cid):
    r = enviar(c, "/ia/clasificar-pendientes", contribuyente_id=str(cid))
    assert r.status_code == 303
    return ver(c, "/documentos")


# ------------------------------------------------------------------ errores de la API
def test_429_se_reintenta_con_espera_creciente_y_termina_bien(ia, monkeypatch):
    monkeypatch.setattr(settings, "IA_REINTENTO_SEGUNDOS", 2.0)
    c, cid, [did] = _facturas(1)
    ia.guion = [("estado", 429, {}), ("estado", 429, {})]
    enviar(c, f"/documentos/{did}/clasificar")
    assert ia.llamadas == 3 and ia.esperas == [2.0, 4.0]
    assert doc(did).estado == "clasificado" and en_cola(did).intentos == 3


def test_se_respeta_retry_after_con_un_tope(ia):
    c, cid, [did] = _facturas(1)
    ia.guion = [("estado", 429, {}, {"retry-after": "7"}), ("estado", 503, {}, {"retry-after": "99999"})]
    enviar(c, f"/documentos/{did}/clasificar")
    assert ia.esperas == [7.0, 60.0]


@pytest.mark.parametrize("fallo, codigo, texto", [
    (("estado", 429, {}), "limite_tasa", "429"),
    (("estado", 500, {}), "servidor", "500"),
    (("estado", 503, {}), "servidor", "503"),
    ("timeout", "timeout", "a tiempo"),
    ("red", "red", "internet"),
])
def test_error_persistente_no_pierde_documentos(ia, fallo, codigo, texto):
    c, cid, ids = _facturas(3)
    ia.guion = [fallo] * 3
    _pendientes(c, cid)
    assert ia.llamadas == 3                           # 3 intentos con el primero y no se insiste con los demás
    assert (en_cola(ids[0]).estado, en_cola(ids[0]).codigo_error) == ("error", codigo)
    assert texto in en_cola(ids[0]).mensaje and texto in ver(c, f"/documentos/{ids[0]}")
    assert [en_cola(i).estado for i in ids[1:]] == ["pendiente", "pendiente"]
    assert all(doc(i).estado == "pendiente_clasificacion" and clas(i) is None for i in ids)
    _pendientes(c, cid)                               # cuando vuelve el servicio, se recuperan todos
    assert [doc(i).estado for i in ids] == ["clasificado"] * 3
    assert [en_cola(i).estado for i in ids] == ["clasificado"] * 3


@pytest.mark.parametrize("fallo, codigo, estado", [
    (("estado", 401, {}), "clave_rechazada", "error"),
    (("estado", 400, {}), "peticion", "error"),
    (("estado", 404, {}), "peticion", "error"),
    (("estado", 429, {"error": {"code": "insufficient_quota"}}), "sin_saldo", "pendiente"),
])
def test_errores_que_no_se_reintentan(ia, fallo, codigo, estado):
    c, cid, ids = _facturas(2)
    ia.guion = [fallo]
    _pendientes(c, cid)
    assert ia.llamadas == 1 and ia.esperas == []
    assert (en_cola(ids[0]).estado, en_cola(ids[0]).codigo_error) == (estado, codigo)
    assert en_cola(ids[1]).estado == "pendiente" and doc(ids[1]).estado == "pendiente_clasificacion"


def test_si_la_ia_falla_las_reglas_del_lote_se_siguen_aplicando(ia):
    c, cid, ruc = escenario()
    prov = ("1790099999001", "Farmacia de la regla")
    base, _ = nueva_factura(c, cid, ruc, proveedor=prov)
    from tests.ayudas_ia import categorias
    enviar(c, f"/documentos/{base}/categoria", categoria_id=str(categorias()[2][0]), recordar="on")
    sin_regla, _ = nueva_factura(c, cid, ruc)
    con_regla, _ = nueva_factura(c, cid, ruc, proveedor=prov)
    ia.guion = ["red"] * 3
    _pendientes(c, cid)
    assert en_cola(sin_regla).estado == "error" and clas(con_regla).origen == "regla"


def test_una_respuesta_200_que_no_es_json_cuenta_como_invalida(ia):
    import httpx
    c, cid, [did] = _facturas(1)
    basura = lambda request: httpx.Response(200, content=b"<html>")  # noqa: E731
    ia.guion = [basura, basura]
    enviar(c, f"/documentos/{did}/clasificar")
    assert clas(did).estado == "revision_manual"


def test_un_fallo_interno_no_pierde_el_documento(ia, monkeypatch):
    from app.modules.ia import servicio
    c, cid, [did] = _facturas(1)

    def romper(*a, **k):
        raise KeyError("dato inesperado")

    monkeypatch.setattr(servicio.privacidad, "construir_carga", romper)
    enviar(c, f"/documentos/{did}/clasificar")
    assert (en_cola(did).estado, en_cola(did).codigo_error) == ("error", "interno")
    assert doc(did).estado == "pendiente_clasificacion"


# ------------------------------------------------------------------ cola
def test_no_se_procesa_dos_veces_la_misma_entrada(ia):
    c, cid, [did] = _facturas(1)
    with SessionLocal() as db:
        u = usuario_de(c)
        d = docs.obtener(db, u, did)
        primero, segundo = cola.encolar(db, u, d), cola.encolar(db, u, d)
        db.commit()
    assert primero == segundo
    cola.procesar([primero, segundo])
    cola.procesar([primero])
    assert ia.llamadas == 1 and contar(ColaIA, ColaIA.documento_id == did) == 1


def test_lo_interrumpido_por_un_reinicio_vuelve_a_la_cola_sin_llamar_solo(ia):
    c, cid, [did] = _facturas(1)
    with SessionLocal() as db:
        db.add(ColaIA(documento_id=did, solicitado_por=usuario_de(c).id, estado="en_proceso"))
        db.commit()
    cola.recuperar_interrumpidos()
    assert (en_cola(did).estado, en_cola(did).codigo_error) == ("pendiente", "interrumpida") and ia.llamadas == 0
    _pendientes(c, cid)
    assert doc(did).estado == "clasificado"


def test_se_revisan_los_permisos_al_procesar(ia):
    c, cid, [did] = _facturas(1)
    c2, _, _ = escenario()
    with SessionLocal() as db:
        db.add(ColaIA(documento_id=did, solicitado_por=usuario_de(c2).id, estado="pendiente"))
        db.commit()
    cola.procesar([en_cola(did).id])
    assert ia.llamadas == 0 and en_cola(did).codigo_error == "no_disponible"


def test_en_segundo_plano_la_peticion_vuelve_enseguida(ia, monkeypatch):
    monkeypatch.setattr(settings, "IA_TRABAJOS", "hilo")
    c, cid, [did] = _facturas(1)
    seguir = threading.Event()

    def lenta(request):
        assert seguir.wait(20)
        return ia.normal(request)

    ia.guion = [lenta]
    try:
        r = enviar(c, f"/documentos/{did}/clasificar")
        assert r.status_code == 303
        pagina = ver(c, f"/documentos/{did}")
        assert 'http-equiv="refresh"' in pagina and doc(did).estado == "pendiente_clasificacion"
        enviar(c, f"/documentos/{did}/clasificar")               # segundo clic: no duplica
    finally:
        seguir.set()
    fin = time.monotonic() + 20
    while time.monotonic() < fin and en_cola(did).estado != "clasificado":
        time.sleep(0.05)
    assert doc(did).estado == "clasificado" and ia.llamadas == 1
    cola.detener()


# ------------------------------------------------------------------ límites de consumo (RF-IA-08)
def test_costo_estimado_y_precios_configurables(monkeypatch):
    assert consumo.costo("gpt-4o-mini", 1_000_000, 1_000_000) == Decimal("0.75")
    assert consumo.precios("modelo-raro") == (Decimal(5), Decimal(15), False)
    monkeypatch.setattr(settings, "IA_PRECIOS", "mal, modelo-raro:1:2, otro:x:y")
    assert consumo.precios("modelo-raro") == (Decimal(1), Decimal(2), True)
    assert consumo.precios("otro")[2] is False


def test_al_superar_el_limite_del_usuario_no_se_llama_y_queda_en_cola(ia, monkeypatch):
    c, cid, ids = _facturas(3)
    ia.tokens = (10_000_000, 0)                       # la primera consulta «gasta» US$ 1,50
    _pendientes(c, cid)
    assert ia.llamadas == 1 and doc(ids[0]).estado == "clasificado"
    for did in ids[1:]:
        assert (en_cola(did).estado, en_cola(did).codigo_error) == ("pendiente", "limite")
        assert doc(did).estado == "pendiente_clasificacion"
    assert "límite mensual" in ver(c, f"/documentos/{ids[1]}")
    assert "1.5000" in ver(c, "/ia/consumo")
    c2, cid2, [otra] = _facturas(1)                   # el límite es por usuario
    ia.tokens = (500, 100)
    enviar(c2, f"/documentos/{otra}/clasificar")
    assert doc(otra).estado == "clasificado"
    monkeypatch.setattr(settings, "IA_LIMITE_MENSUAL_USD", 10.0)     # al subirlo, la cola se completa
    _pendientes(c, cid)
    assert all(doc(i).estado == "clasificado" for i in ids)


def test_el_limite_se_comprueba_antes_de_gastar(ia, monkeypatch):
    monkeypatch.setattr(settings, "IA_LIMITE_MENSUAL_USD", 0.0)
    c, cid, [did] = _facturas(1)
    enviar(c, f"/documentos/{did}/clasificar")
    assert ia.llamadas == 0 and consumos(c) == [] and en_cola(did).codigo_error == "limite"


def test_limite_global_para_todo_el_sistema(ia, monkeypatch):
    monkeypatch.setattr(settings, "IA_LIMITE_GLOBAL_MENSUAL_USD", 0.0)
    c, cid, [did] = _facturas(1)
    enviar(c, f"/documentos/{did}/clasificar")
    assert ia.llamadas == 0 and "todo el sistema" in en_cola(did).mensaje


def test_el_consumo_se_guarda_por_mes(ia):
    c, cid, [did] = _facturas(1)
    enviar(c, f"/documentos/{did}/clasificar")
    [g] = consumos(c)
    assert g.periodo == consumo.periodo_actual() and g.documento_id == did
    with SessionLocal() as db:
        assert consumo.gastado(db, usuario_de(c).id) == g.costo_usd
        assert consumo.gastado(db, usuario_de(c).id, "2000-01") == 0


# ------------------------------------------------------------------ límites de lote
def test_limite_de_documentos_por_lote(ia, monkeypatch):
    monkeypatch.setattr(settings, "IA_MAX_DOCUMENTOS_LOTE", 2)
    c, cid, ids = _facturas(5)
    r = enviar(c, "/ia/clasificar-pendientes", contribuyente_id=str(cid))
    assert r.status_code == 303
    assert ia.llamadas == 2 and "3 quedan para el siguiente lote" in ver(c, "/documentos")
    assert sum(doc(i).estado == "clasificado" for i in ids) == 2


def test_limite_de_items_por_lote_y_documentos_demasiado_grandes(ia, monkeypatch):
    monkeypatch.setattr(settings, "IA_MAX_ITEMS_LOTE", 5)
    c, cid, ruc = escenario()
    grande, _ = nueva_factura(c, cid, ruc, lineas=[(f"P{i}", 1, "1.00", 0) for i in range(6)])
    pequenas = [nueva_factura(c, cid, ruc)[0] for _ in range(3)]      # 2 ítems cada una
    aviso = _pendientes(c, cid)
    assert ia.llamadas == 2 and "superan el límite de ítems" in aviso
    assert en_cola(grande) is None and doc(grande).estado == "pendiente_clasificacion"
    assert [doc(i).estado for i in pequenas] == ["clasificado", "clasificado", "pendiente_clasificacion"]
    enviar(c, f"/documentos/{grande}/clasificar")                     # a mano, de uno en uno, sí
    assert doc(grande).estado == "clasificado"


def test_documentos_con_muchos_items_se_envian_en_varias_peticiones(ia, monkeypatch):
    monkeypatch.setattr(settings, "IA_ITEMS_POR_PETICION", 3)
    c, cid, [did] = _facturas(1, lineas=[(f"Producto {i}", 1, "1.00", 0) for i in range(7)])
    enviar(c, f"/documentos/{did}/clasificar")
    assert [len(ia.carga(i)["items"]) for i in range(ia.llamadas)] == [3, 3, 1]
    assert all(i.categoria_id for i in doc(did).items)
    assert contar(ConsumoIA, ConsumoIA.documento_id == did) == 3 and clas(did).tokens_entrada == 1500
