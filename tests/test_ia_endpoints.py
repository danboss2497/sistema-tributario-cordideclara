"""Seguridad de los endpoints de IA (sesión, rol, CSRF, comprobantes ajenos) y pantallas."""
import re

import pytest
from sqlalchemy import select

from app.database import SessionLocal
from app.models.ia import HistorialClasificacion, ReglaProveedor
from tests.ayudas import entrar, enviar, nuevo_cliente, token, ver
from tests.ayudas_ia import (categorias, clas, contar, doc, en_cola, escenario, ia, nueva_factura,  # noqa: F401
                             usuario_de)


def _datos():
    """Un usuario con un documento clasificado (baja confianza) y una regla."""
    c, cid, ruc = escenario()
    prov = ("1790077777001", "Proveedor Reservado S.A.")
    base, _ = nueva_factura(c, cid, ruc, proveedor=prov)
    enviar(c, f"/documentos/{base}/categoria", categoria_id=str(categorias()[2][0]), recordar="on")
    did, numero = nueva_factura(c, cid, ruc)
    with SessionLocal() as db:
        regla = db.scalar(select(ReglaProveedor.id).where(ReglaProveedor.contribuyente_id == cid))
    return c, cid, did, numero, regla


def _posts(did, item_id, regla):
    cat = str(categorias()[1][0])
    return [(f"/documentos/{did}/clasificar", {"forzar": "on", "sobrescribir": "on"}),
            (f"/documentos/{did}/categoria", {"categoria_id": cat, "recordar": "on"}),
            (f"/documentos/{did}/items/{item_id}/categoria", {"categoria_id": cat}),
            (f"/documentos/{did}/confirmar", {}),
            (f"/documentos/{did}/validar", {}),
            ("/ia/reclasificar-masivo", {"documento_ids": [str(did)], "categoria_id": cat}),
            (f"/ia/reglas/{regla}/desactivar", {}),
            (f"/ia/reglas/{regla}/eliminar", {})]


def _foto(did, regla):
    d, k = doc(did), clas(did)
    with SessionLocal() as db:
        r = db.get(ReglaProveedor, regla)
        estado_regla = (r.activa, r.eliminado_en, r.categoria_id)
    return (d.estado, d.categoria_id, [i.categoria_id for i in d.items], None if k is None else (k.origen, k.estado),
            estado_regla, contar(HistorialClasificacion, HistorialClasificacion.documento_id == did))


def test_otro_usuario_no_ve_ni_modifica_nada(ia):
    c, cid, did, numero, regla = _datos()
    ia.por_palabra = {"arroz": (0, 0.3)}
    enviar(c, f"/documentos/{did}/clasificar")
    item = doc(did).items[0].id
    antes, llamadas = _foto(did, regla), ia.llamadas
    intruso, cid2, _ = escenario()

    for ruta, datos in _posts(did, item, regla):
        assert enviar(intruso, ruta, **datos).status_code == 404, ruta
    assert intruso.get(f"/documentos/{did}/clasificacion").status_code == 404
    assert intruso.get(f"/documentos/{did}").status_code == 404
    assert enviar(intruso, "/ia/clasificar-pendientes", contribuyente_id=str(cid)).status_code == 404
    enviar(intruso, "/ia/clasificar-pendientes")            # sin filtro: solo lo suyo (nada)
    assert _foto(did, regla) == antes and ia.llamadas == llamadas
    assert "Proveedor Reservado" not in ver(intruso, "/ia/reglas")
    assert usuario_de(c).correo not in ver(intruso, "/ia/consumo")
    assert "Todavía no se ha consultado" in ver(intruso, "/ia/consumo")
    panel = ver(intruso, "/panel")
    assert 'id="ia-pendientes">0<' in panel and 'id="ia-revision">0<' in panel


def test_el_cambio_masivo_con_un_documento_ajeno_no_cambia_ninguno(ia):
    c, cid, did, _, _ = _datos()
    intruso, cid2, ruc2 = escenario()
    propio, _ = nueva_factura(intruso, cid2, ruc2)
    r = enviar(intruso, "/ia/reclasificar-masivo", documento_ids=[str(propio), str(did)],
               categoria_id=str(categorias()[1][0]))
    assert r.status_code == 404 and doc(propio).categoria_id is None and doc(did).categoria_id is None


def test_cambio_masivo_de_categoria(ia):
    c, cid, ruc = escenario()
    ids = [nueva_factura(c, cid, ruc)[0] for _ in range(3)]
    cat = categorias()[3][0]
    enviar(c, "/ia/reclasificar-masivo", documento_ids=[str(i) for i in ids], categoria_id=str(cat))
    assert [(doc(i).categoria_id, clas(i).origen, doc(i).estado) for i in ids] == [(cat, "manual", "clasificado")] * 3
    assert contar(ReglaProveedor, ReglaProveedor.contribuyente_id == cid) == 0 and ia.llamadas == 0
    enviar(c, "/ia/reclasificar-masivo", categoria_id=str(cat))
    assert "Seleccione entre 1" in ver(c, "/documentos")


def test_sin_sesion_se_redirige_al_login(ia):
    c, cid, did, _, regla = _datos()
    anonimo = nuevo_cliente()
    for ruta, datos in _posts(did, doc(did).items[0].id, regla) + [("/ia/clasificar-pendientes", {})]:
        r = anonimo.post(ruta, data=datos)
        assert r.status_code == 303 and r.headers["location"].startswith("/login"), ruta
    for ruta in (f"/documentos/{did}/clasificacion", "/ia/reglas", "/ia/consumo"):
        assert anonimo.get(ruta).status_code == 303, ruta
    assert ia.llamadas == 0


@pytest.mark.parametrize("csrf", [None, "", "token-inventado"])
def test_todo_post_exige_csrf(ia, csrf):
    c, cid, did, _, regla = _datos()
    antes = _foto(did, regla)
    for ruta, datos in _posts(did, doc(did).items[0].id, regla) + [("/ia/clasificar-pendientes", {})]:
        if csrf is not None:
            datos = {**datos, "csrf": csrf}
        assert c.post(ruta, data=datos).status_code == 403, ruta
    assert _foto(did, regla) == antes and ia.llamadas == 0 and en_cola(did) is None


def test_el_rol_contribuyente_ve_su_clasificacion_pero_no_modifica(ia):
    c, cid, did, numero, regla = _datos()
    enviar(c, f"/documentos/{did}/clasificar")
    titular = entrar("contribuyente")
    from app.models.contribuyente import Contribuyente
    with SessionLocal() as db:
        db.get(Contribuyente, cid).correo_titular = titular.correo
        db.commit()
    antes, llamadas = _foto(did, regla), ia.llamadas
    r = titular.get(f"/documentos/{did}/clasificacion")
    assert r.status_code == 200 and r.json()["clasificacion"]["categoria"] == categorias()[0][1]
    pagina = ver(titular, f"/documentos/{did}")
    assert "Clasificación del gasto" in pagina and "Guardar categoría" not in pagina and "/clasificar" not in pagina
    assert "Clasificar pendientes" not in ver(titular, "/documentos") + ver(titular, "/panel")
    csrf = re.search(r'name="csrf" value="([^"]+)"', titular.get("/panel").text).group(1)
    for ruta, datos in _posts(did, doc(did).items[0].id, regla) + [("/ia/clasificar-pendientes", {})]:
        assert titular.post(ruta, data={**datos, "csrf": csrf}).status_code == 403, ruta
    for ruta in ("/ia/reglas", "/ia/consumo"):
        assert titular.get(ruta).status_code == 403
    assert _foto(did, regla) == antes and ia.llamadas == llamadas


def test_un_item_de_otro_documento_no_se_puede_cambiar(ia):
    c, cid, ruc = escenario()
    a, _ = nueva_factura(c, cid, ruc)
    b, _ = nueva_factura(c, cid, ruc)
    enviar(c, f"/documentos/{a}/items/{doc(b).items[0].id}/categoria", categoria_id=str(categorias()[1][0]))
    assert doc(b).items[0].categoria_id is None and clas(a) is None


def test_ver_resultado_en_json(ia):
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc)
    assert c.get(f"/documentos/{did}/clasificacion").json()["clasificacion"] is None
    enviar(c, f"/documentos/{did}/clasificar")
    j = c.get(f"/documentos/{did}/clasificacion").json()
    assert j["estado_documento"] == "clasificado"
    assert (j["clasificacion"]["origen"], j["clasificacion"]["confianza"]) == ("ia", 0.95)
    assert [i["categoria"] for i in j["items"]] == [categorias()[0][1]] * 2
    assert j["distribucion"] == [{"categoria": categorias()[0][1], "base_imponible": "6.00", "iva": "0.53"}]
    assert j["cola"]["estado"] == "clasificado"


def test_las_pantallas_muestran_categoria_confianza_justificacion_y_botones(ia):
    c, cid, ruc = escenario()
    did, numero = nueva_factura(c, cid, ruc)
    pagina = ver(c, f"/documentos/{did}")
    assert ">Clasificar</button>" in pagina
    ia.por_palabra = {"arroz": (0, 0.42)}
    enviar(c, f"/documentos/{did}/clasificar")
    pagina = ver(c, f"/documentos/{did}")
    for texto in (categorias()[0][1], "42%", "Motivo para el ítem", "Requiere revisión", "Reclasificar",
                  "Revisé: la categoría es correcta", "Guardar categoría", "Recordar para este proveedor"):
        assert texto in pagina, texto
    listado = ver(c, "/documentos")
    assert "Clasificar pendientes" in listado and "42%" in listado and 'form="masivo"' in listado
    panel = ver(c, "/panel")
    assert 'id="ia-revision">1<' in panel and "Clasificar pendientes" in panel
    assert "Clasificación por IA" in ver(c, "/configuracion") and "la del servidor" in ver(c, "/configuracion")


def test_la_respuesta_de_la_ia_se_muestra_escapada(ia):
    import json
    c, cid, ruc = escenario()
    did, _ = nueva_factura(c, cid, ruc, lineas=[("Cosa", 1, "1.00", 0)])
    ia.guion = [("texto", json.dumps({"items": [{"n": 1, "categoria": categorias()[0][1], "confianza": 0.9,
                                                 "justificacion": "<script>alert(1)</script>"}]}))]
    enviar(c, f"/documentos/{did}/clasificar")
    pagina = ver(c, f"/documentos/{did}")
    assert "<script>alert(1)</script>" not in pagina and "&lt;script&gt;" in pagina
