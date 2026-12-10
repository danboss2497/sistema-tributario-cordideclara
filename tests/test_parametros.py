"""RF-USR-06: parámetros editables por el administrador (categorías, IVA, valores de referencia)."""
from sqlalchemy import select

from app.database import SessionLocal
from app.models.parametros import Categoria, PorcentajeIVA, ValorReferencia
from tests.ayudas import entrar, enviar

SIETE = ["Alimentación", "Vivienda", "Salud (medicina)", "Educación", "Vestimenta", "Turismo", "Otros / No deducible"]
P = "/configuracion/parametros"


def _mensaje(c, r):
    return c.get(r.headers["location"]).text


def _cat(nombre):
    with SessionLocal() as db:
        return db.scalar(select(Categoria).where(Categoria.nombre == nombre))


def test_valores_por_defecto_son_las_siete_categorias_y_el_iva():
    with SessionLocal() as db:
        nombres = [c.nombre for c in db.scalars(select(Categoria).order_by(Categoria.orden, Categoria.id))][:7]
        iva = {float(p.porcentaje): p.predeterminado for p in db.scalars(select(PorcentajeIVA))}
    assert nombres == SIETE
    assert iva[0.0] is False and iva[5.0] is False and iva[15.0] is True


def test_la_pantalla_muestra_los_parametros_y_el_contador_no_puede_editar():
    admin, contador = entrar("administrador"), entrar("contador")
    html_admin, html_cont = admin.get(P).text, contador.get(P).text
    for n in SIETE:
        assert n.replace("&", "&amp;") in html_admin and n in html_cont
    assert "Guardar valor" in html_admin and "Guardar valor" not in html_cont
    assert "Solo el administrador puede modificar" in html_cont


def test_categorias_crear_duplicada_renombrar_y_desactivar():
    a = entrar("administrador")
    assert "Categoría agregada" in _mensaje(a, enviar(a, f"{P}/categorias", nombre="  Mascotas  "))
    cat = _cat("Mascotas")
    assert cat is not None and cat.activa
    assert "Ya existe" in _mensaje(a, enviar(a, f"{P}/categorias", nombre="MASCOTAS"))
    assert "entre 2 y 60" in _mensaje(a, enviar(a, f"{P}/categorias", nombre="x"))
    assert "Ya existe" in _mensaje(a, enviar(a, f"{P}/categorias/{cat.id}", nombre="vivienda", activa="on"))
    enviar(a, f"{P}/categorias/{cat.id}", nombre="Mascotas y animales")  # sin marcar «activa» → se desactiva
    with SessionLocal() as db:
        x = db.get(Categoria, cat.id)
        assert x.nombre == "Mascotas y animales" and x.activa is False  # no se borra
    assert enviar(a, f"{P}/categorias/999999", nombre="Algo").status_code == 404


def test_iva_agregar_validar_y_predeterminado():
    a = entrar("administrador")
    for malo in ["-1", "101", "abc", "15.555", "", "nan", "inf"]:
        assert "entre 0 y 100" in _mensaje(a, enviar(a, f"{P}/iva", porcentaje=malo)), malo
    assert "agregado" in _mensaje(a, enviar(a, f"{P}/iva", porcentaje="12,5"))
    assert "ya existe" in _mensaje(a, enviar(a, f"{P}/iva", porcentaje="12.50"))
    with SessionLocal() as db:
        nuevo = db.scalar(select(PorcentajeIVA).where(PorcentajeIVA.porcentaje == 12.5))
        viejo = db.scalar(select(PorcentajeIVA).where(PorcentajeIVA.predeterminado.is_(True)))
        nid, vid = nuevo.id, viejo.id
    assert "No se puede desactivar" in _mensaje(a, enviar(a, f"{P}/iva/{vid}/activo"))
    enviar(a, f"{P}/iva/{nid}/predeterminado")
    enviar(a, f"{P}/iva/{vid}/activo")  # ya no es el predeterminado: ahora sí se puede desactivar
    with SessionLocal() as db:
        assert db.get(PorcentajeIVA, nid).predeterminado is True
        assert db.get(PorcentajeIVA, vid).predeterminado is False and db.get(PorcentajeIVA, vid).activo is False
        assert len([p for p in db.scalars(select(PorcentajeIVA)) if p.predeterminado]) == 1
        # dejar el sistema como estaba para las demás pruebas
        db.get(PorcentajeIVA, vid).predeterminado, db.get(PorcentajeIVA, vid).activo = True, True
        db.get(PorcentajeIVA, nid).predeterminado = False
        db.commit()


def test_valores_de_referencia_se_guardan_reemplazan_y_validan():
    a = entrar("administrador")
    cat = _cat("Vivienda")
    base = dict(anio="2027", categoria_id=str(cat.id))
    assert "guardado" in _mensaje(a, enviar(a, f"{P}/referencias", monto="5500.50", **base))
    enviar(a, f"{P}/referencias", monto="6000", **base)  # mismo año y categoría: reemplaza
    with SessionLocal() as db:
        filas = list(db.scalars(select(ValorReferencia).where(ValorReferencia.anio == 2027,
                                                              ValorReferencia.categoria_id == cat.id)))
        assert len(filas) == 1 and float(filas[0].monto) == 6000.0
        rid = filas[0].id
    for datos, esperado in [(dict(anio="1999", monto="1"), "entre 2000 y 2100"), (dict(anio="20x7", monto="1"), "entre 2000"),
                            (dict(anio="2027", monto="-5"), "monto válido"), (dict(anio="2027", monto="1.234"), "monto válido"),
                            (dict(anio="2027", monto="abc"), "monto válido")]:
        assert esperado in _mensaje(a, enviar(a, f"{P}/referencias", categoria_id=str(cat.id), **datos)), datos
    assert "categoría activa" in _mensaje(a, enviar(a, f"{P}/referencias", anio="2027", monto="1", categoria_id="999999"))
    assert "categoría activa" in _mensaje(a, enviar(a, f"{P}/referencias", anio="2027", monto="1", categoria_id="x"))
    assert "2027" in a.get(P).text and "6000.00" in a.get(P).text
    enviar(a, f"{P}/referencias/{rid}/eliminar")
    with SessionLocal() as db:
        assert db.get(ValorReferencia, rid) is None
