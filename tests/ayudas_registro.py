"""Ayudas de las pruebas del registro manual: formularios, archivos de ejemplo y consultas."""
import io
import itertools

from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.database import SessionLocal
from app.models.auditoria import Auditoria
from app.models.documento import Documento
from app.modules.registro import excel
from tests.ayudas import token

CEDULA = "1710034065"                 # cédula con dígito verificador correcto
CLIENTE = ("1790012345001", "Cliente Ejemplo S.A.")
PDF = b"%PDF-1.4\n% respaldo de prueba SECRETO-DE-PRUEBA\n%%EOF"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 40
_sec = itertools.count(1)


def numero() -> str:
    return f"001-001-{next(_sec):09d}"


def factura_form(cid: int, **cambios) -> dict:
    """Dos líneas: 100 al 15 % y 20 al 0 % → IVA 15, total 135."""
    d = {"tipo": "factura", "contribuyente_id": str(cid), "operacion": "venta", "tipo_identificacion": "ruc",
         "identificacion": CLIENTE[0], "nombre": CLIENTE[1], "fecha": "2026-11-03", "numero": numero(),
         "clave_acceso": "", "iva": "15.00", "total": "135.00", "linea_descripcion": ["Asesoría", "Libro técnico"],
         "linea_cantidad": ["1", "2"], "linea_base_imponible": ["100.00", "20.00"], "linea_tarifa_iva": ["15", "0"]}
    d.update(cambios)
    return d


def nota_form(cid: int, factura_id: int, base: str = "10.00", **cambios) -> dict:
    from decimal import Decimal
    iva = (Decimal(base) * 15 / 100).quantize(Decimal("0.01"))
    d = {"tipo": "nota_credito", "contribuyente_id": str(cid), "factura_id": str(factura_id), "fecha": "2026-11-10",
         "numero": numero(), "clave_acceso": "", "motivo": "Devolución parcial", "iva": str(iva),
         "total": str(Decimal(base) + iva), "linea_descripcion": ["Devolución"], "linea_cantidad": ["1"],
         "linea_base_imponible": [base], "linea_tarifa_iva": ["15"]}
    d.update(cambios)
    return d


def retencion_form(cid: int, **cambios) -> dict:
    d = {"tipo": "retencion", "contribuyente_id": str(cid), "tipo_identificacion": "ruc",
         "identificacion": "1790012345001", "nombre": "Proveedor Retenido S.A.", "fecha": "2026-11-12",
         "numero": numero(), "periodo_fiscal": "10/2026", "clave_acceso": "", "linea_impuesto": ["renta", "iva"],
         "linea_codigo": ["312", "725"], "linea_porcentaje": ["1.75", "30"], "linea_base_imponible": ["100.00", "15.00"],
         "linea_valor_retenido": ["1.75", "4.50"], "linea_sustento_numero": ["001-002-000000123"] * 2,
         "linea_sustento_fecha": ["2026-10-28"] * 2}
    d.update(cambios)
    return d


def post(c, ruta: str, datos: dict | None = None, **kwargs):
    return c.post(ruta, data={**(datos or {}), "csrf": token(c)}, **kwargs)


def guardar(c, datos: dict, **kwargs) -> int:
    """Alta correcta por formulario; devuelve el id del documento."""
    r = post(c, "/registro-manual", datos, **kwargs)
    assert r.status_code == 303, _errores(r.text)
    return int(r.headers["location"].rsplit("/", 1)[1])


def rechazado(c, datos: dict, texto: str, ruta: str = "/registro-manual", **kwargs) -> None:
    r = post(c, ruta, datos, **kwargs)
    assert r.status_code == 400, f"{r.status_code}: se esperaba un rechazo con «{texto}»"
    assert texto in _errores(r.text), _errores(r.text)


def _errores(html: str) -> str:
    inicio = html.find("No se guardó")
    return html[inicio:html.find("</div>", inicio)] if inicio >= 0 else html[:2000]


def documentos(cid: int) -> list[Documento]:
    with SessionLocal() as db:
        return list(db.scalars(select(Documento).where(Documento.contribuyente_id == cid)
                               .options(selectinload(Documento.items)).order_by(Documento.id)))


def bitacora(doc_id: int) -> list[Auditoria]:
    with SessionLocal() as db:
        return list(db.scalars(select(Auditoria).where(Auditoria.entidad == "documento",
                                                       Auditoria.entidad_id == str(doc_id)).order_by(Auditoria.id)))


def libro(tipo: str, *filas: dict, encabezado: list[str] | None = None) -> bytes:
    """Un .xlsx con la hoja «Datos»; cada fila es {columna: valor}."""
    columnas = encabezado or list(excel.PLANTILLAS[tipo].columnas)
    wb = Workbook()
    hoja = wb.active
    hoja.title = excel.HOJA
    hoja.append(columnas)
    for fila in filas:
        hoja.append([fila.get(c) for c in columnas])
    salida = io.BytesIO()
    wb.save(salida)
    return salida.getvalue()


def fila_factura(**cambios) -> dict:
    d = {"numero": numero(), "fecha": "03/11/2026", "tipo_operacion": "venta", "tipo_identificacion": "ruc",
         "identificacion": CLIENTE[0], "nombre": CLIENTE[1], "descripcion": "Servicio", "cantidad": 1,
         "base_imponible": 100, "tarifa_iva": 15, "iva": 15, "total": 115}
    d.update(cambios)
    return d


def subir(c, cid: int, tipo: str, contenido: bytes, nombre: str = "datos.xlsx"):
    return post(c, "/registro-manual/importar", {"tipo": tipo, "contribuyente_id": str(cid)},
                files={"archivo": (nombre, contenido)})


def token_de_importacion(html: str) -> str:
    import re
    return re.search(r'name="token" value="([^"]+)"', html).group(1)
