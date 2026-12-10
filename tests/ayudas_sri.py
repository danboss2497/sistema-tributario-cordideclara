"""Ayudas de las pruebas del módulo SRI: contribuyentes con credenciales, XML de ejemplo y un portal falso."""
import itertools
import re
from datetime import date

from app.database import SessionLocal
from app.models.contribuyente import Contribuyente
from app.modules.sri import ejemplos
from app.modules.sri.portal.base import ComprobanteRemoto
from tests.ayudas import crear_contribuyente, enviar, ruc_nuevo

USUARIO_SRI = "usuario.sri.prueba"
CLAVE_SRI = "ClaveSriPrueba#2026"
_sec = itertools.count(1)
PROVEEDOR = ("1790012345001", "Supermercados La Estrella S.A.")


def contribuyente_con_credenciales(cliente, ruc: str | None = None, nombre: str = "Comercial Andina S.A.") -> tuple[int, str]:
    """Crea un contribuyente (con consentimiento y credenciales del SRI) y devuelve (id, RUC)."""
    ruc = ruc or ruc_nuevo()
    cid = crear_contribuyente(cliente, identificacion=ruc, nombre=nombre, tipo="natural" if len(ruc) == 10 else "juridica")
    r = enviar(cliente, f"/contribuyentes/{cid}/credenciales", acepta_consentimiento="on",
               usuario_sri=USUARIO_SRI, clave_sri=CLAVE_SRI)
    assert r.status_code == 303
    return cid, ruc


def factura(ruc_comprador: str, *, fecha: date = date(2026, 11, 3), secuencial: int | None = None,
            proveedor=PROVEEDOR, lineas=None, con_sobre=True) -> tuple[str, bytes]:
    sec = secuencial or next(_sec) + 100000
    return ejemplos.factura(emisor_ruc=proveedor[0], emisor_nombre=proveedor[1], comprador_id=ruc_comprador,
                            comprador_nombre="Comercial Andina S.A.", fecha=fecha, secuencial=sec, estab="001",
                            pto="002", lineas=lineas or [("Arroz 1 kg", 2, "1.25", 0), ("Aceite 1 L", 1, "3.50", 15)],
                            con_sobre=con_sobre)


def nota_credito(ruc_comprador: str, num_doc_modificado: str, *, fecha=date(2026, 11, 10),
                 fecha_modificado=date(2026, 11, 3), proveedor=PROVEEDOR, secuencial: int | None = None):
    sec = secuencial or next(_sec) + 200000
    return ejemplos.nota_credito(emisor_ruc=proveedor[0], emisor_nombre=proveedor[1], comprador_id=ruc_comprador,
                                 comprador_nombre="Comercial Andina S.A.", fecha=fecha, secuencial=sec,
                                 num_doc_modificado=num_doc_modificado, fecha_modificado=fecha_modificado,
                                 lineas=[("Aceite 1 L", 1, "3.50", 15)], estab="001", pto="002")


def retencion(ruc_sujeto: str, num_sustento: str, *, fecha=date(2026, 11, 12), version="2.0.0", proveedor=PROVEEDOR):
    sec = next(_sec) + 300000
    return ejemplos.retencion(emisor_ruc=proveedor[0], emisor_nombre=proveedor[1], sujeto_id=ruc_sujeto,
                              sujeto_nombre="Comercial Andina S.A.", fecha=fecha, secuencial=sec,
                              num_doc_sustento=num_sustento, fecha_sustento=date(2026, 11, 3),
                              retenciones=[("1", "312", "100.00", "1.75"), ("2", "725", "15.00", "30")],
                              estab="001", pto="002", version=version)


def numero_de(clave: str) -> str:
    return f"{clave[24:27]}-{clave[27:30]}-{clave[30:39]}"


def ids_documentos(cid: int) -> list[int]:
    from sqlalchemy import select
    from app.models.documento import Documento
    with SessionLocal() as db:
        return list(db.scalars(select(Documento.id).where(Documento.contribuyente_id == cid)))


def contribuyente(cid: int) -> Contribuyente:
    with SessionLocal() as db:
        return db.get(Contribuyente, cid)


# --------------------------------------------------------------------------- portal falso
class Estado:
    """Lo que pasó en el portal falso y los errores que debe lanzar (en orden)."""
    def __init__(self, comprobantes=(), errores_login=(), errores_busqueda=()):
        self.comprobantes = list(comprobantes)      # (clave, tipo, fecha, xml, pdf|None)
        self.errores_login = list(errores_login)
        self.errores_busqueda = list(errores_busqueda)   # (después_de_n_items, excepción)
        self.sesiones = 0
        self.busquedas = 0
        self.descargas_xml = 0
        self.descargas_ride = 0
        self.credenciales_recibidas: list[tuple[str, str]] = []


class PortalFalso:
    def __init__(self, estado: Estado):
        self.e = estado

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def iniciar_sesion(self, usuario, clave):
        self.e.sesiones += 1
        self.e.credenciales_recibidas.append((usuario, clave))
        if self.e.errores_login:
            raise self.e.errores_login.pop(0)

    def buscar(self, tipo, desde, hasta):
        self.e.busquedas += 1
        falla = self.e.errores_busqueda.pop(0) if self.e.errores_busqueda else None
        n = 0
        for clave, t, fecha, xml, pdf in self.e.comprobantes:
            if t != tipo or not (desde <= fecha <= hasta):
                continue
            if falla and n >= falla[0]:
                raise falla[1]
            n += 1
            yield ComprobanteRemoto(clave, fecha, self._xml(xml), self._ride(pdf))
        if falla and falla[0] >= n:
            raise falla[1]

    def _xml(self, xml):
        def f():
            self.e.descargas_xml += 1
            return xml
        return f

    def _ride(self, pdf):
        def f():
            if pdf is not None:
                self.e.descargas_ride += 1
            return pdf
        return f


def fabrica(estado: Estado):
    return lambda: PortalFalso(estado)


def sync(cid: int, tipo="compras", anio=2026, mes=11) -> int:
    """Crea una sincronización en cola (como lo hace la pantalla) y devuelve su id."""
    from app.modules.sri import sincronizacion
    with SessionLocal() as db:
        c = db.get(Contribuyente, cid)
        s = sincronizacion.crear_sincronizacion(db, c, None, tipo, anio, mes, None, None)
        db.commit()
        return s.id


def ver_sync(sid: int):
    from app.models.documento import Sincronizacion
    with SessionLocal() as db:
        return db.get(Sincronizacion, sid)


def solo_digitos(t: str) -> str:
    return re.sub(r"\D", "", t)
