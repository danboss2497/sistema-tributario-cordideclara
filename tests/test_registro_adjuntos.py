"""RF-REG-06: respaldo PDF o imagen (extensión y firma), tamaño, cifrado, nombre aleatorio y descarga con permiso."""
import pytest

from app.config import BASE_DIR, settings
from app.database import SessionLocal
from app.models.documento import Documento
from app.modules.registro import adjuntos
from app.security import archivos
from tests.ayudas import nuevo_cliente, ver
from tests.ayudas_ia import doc, escenario
from tests.ayudas_registro import PDF, PNG, bitacora, documentos, factura_form, guardar, post, rechazado


def _subir(c, did, nombre, contenido):
    r = post(c, f"/registro-manual/{did}/adjunto", files={"adjunto": (nombre, contenido)})
    assert r.status_code == 303
    return ver(c, r.headers["location"])


def test_adjuntar_al_crear_cifrado_con_nombre_aleatorio_y_fuera_de_static():
    c, cid, _ = escenario()
    did = guardar(c, factura_form(cid), files={"adjunto": ("factura de Juan.pdf", PDF)})
    d = doc(did)
    assert d.adjunto_tipo == "pdf" and d.adjunto_archivo.endswith(".enc") and "Juan" not in d.adjunto_archivo
    ruta = (settings.FILES_DIR / d.adjunto_archivo).resolve()
    assert ruta.exists() and (BASE_DIR / "app" / "static").resolve() not in ruta.parents
    assert b"SECRETO-DE-PRUEBA" not in ruta.read_bytes()          # cifrado en reposo
    r = c.get(f"/documentos/{did}/adjunto")
    assert r.content == PDF and r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == f'attachment; filename="respaldo_{d.numero}.pdf"'
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "Descargar respaldo (PDF)" in ver(c, f"/documentos/{did}")
    assert bitacora(did)[-1].accion == "registro.adjuntar" and "Juan" not in bitacora(did)[-1].detalle


def test_reemplazar_el_respaldo_borra_el_anterior():
    c, cid, _ = escenario()
    did = guardar(c, factura_form(cid), files={"adjunto": ("a.pdf", PDF)})
    anterior = settings.FILES_DIR / doc(did).adjunto_archivo
    assert "guardado" in _subir(c, did, "foto.PNG", PNG)
    assert doc(did).adjunto_tipo == "png" and not anterior.exists()
    assert c.get(f"/documentos/{did}/adjunto").content == PNG
    assert "guardado" in _subir(c, did, "foto.jpeg", b"\xff\xd8\xff\xe0datos")
    assert doc(did).adjunto_tipo == "jpg"


@pytest.mark.parametrize("nombre,contenido,mensaje", [
    ("falso.pdf", b"MZ\x90\x00 ejecutable", "no corresponde"), ("imagen.png", PDF, "no corresponde"),
    ("script.exe", PDF, "debe ser un PDF"), ("sin_extension", PDF, "debe ser un PDF"),
    ("pagina.html", b"<script>", "debe ser un PDF"), ("vacio.pdf", b"", "vacío")])
def test_adjuntos_invalidos_no_se_guardan(nombre, contenido, mensaje):
    c, cid, _ = escenario()
    did = guardar(c, factura_form(cid))
    antes = set(settings.FILES_DIR.glob("*"))
    assert mensaje in _subir(c, did, nombre, contenido)
    assert doc(did).adjunto_archivo is None and set(settings.FILES_DIR.glob("*")) == antes


def test_tamano_maximo_configurable(monkeypatch):
    monkeypatch.setattr(settings, "REG_ADJUNTO_MAX_MB", 0.001)       # ~1 KB
    c, cid, _ = escenario()
    grande = PDF + b"0" * 2000
    rechazado(c, factura_form(cid), "tamaño máximo", files={"adjunto": ("a.pdf", grande)})
    assert documentos(cid) == []                                     # si el adjunto falla, no se crea nada
    did = guardar(c, factura_form(cid))
    assert "tamaño máximo" in _subir(c, did, "a.pdf", grande)


def test_la_descarga_exige_sesion_y_permiso():
    c, cid, _ = escenario()
    did = guardar(c, factura_form(cid), files={"adjunto": ("a.pdf", PDF)})
    sin = guardar(c, factura_form(cid))
    intruso, _, _ = escenario()
    assert intruso.get(f"/documentos/{did}/adjunto").status_code == 404
    assert nuevo_cliente().get(f"/documentos/{did}/adjunto").status_code == 303
    assert c.get(f"/documentos/{sin}/adjunto").status_code == 404
    post(c, f"/registro-manual/{did}/eliminar")
    assert c.get(f"/documentos/{did}/adjunto").status_code == 404
    assert (settings.FILES_DIR / doc(did).adjunto_archivo).exists()      # borrado lógico: se conserva


def test_sin_salir_de_la_carpeta_de_archivos():
    c, cid, _ = escenario()
    did = guardar(c, factura_form(cid), files={"adjunto": ("../../app/static/x.pdf", PDF)})
    assert "/" not in doc(did).adjunto_archivo and not (BASE_DIR / "app" / "static" / "x.pdf").exists()
    for ruta in ("..%2F..%2F.env", "../../.env"):
        assert c.get(f"/documentos/{ruta}/adjunto").status_code in (404, 422)
    with SessionLocal() as db:                                    # aunque la base fuera manipulada
        db.get(Documento, did).adjunto_archivo = "../../.env"
        db.commit()
    assert c.get(f"/documentos/{did}/adjunto").status_code == 500
    with pytest.raises(ValueError):
        archivos.leer_descifrado("../fuera.enc")
    adjuntos.borrar("../fuera.enc")                               # no falla ni borra nada fuera


def test_solo_los_registros_manuales_vigentes_admiten_respaldo():
    from tests.ayudas_ia import nueva_factura
    c, cid, ruc = escenario()
    sri, _ = nueva_factura(c, cid, ruc)
    assert "Solo se pueden modificar" in _subir(c, sri, "a.pdf", PDF)
    manual = guardar(c, factura_form(cid))
    post(c, f"/registro-manual/{manual}/anular", {"motivo": "prueba de anulación"})
    assert "anulado" in _subir(c, manual, "a.pdf", PDF)
    assert doc(sri).adjunto_archivo is None and doc(manual).adjunto_archivo is None
