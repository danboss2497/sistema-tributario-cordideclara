"""RF-REG: alta, edición, anulación y adjuntos de los registros manuales, con sus reglas de negocio.

RN-01 sin duplicados · RN-02 lo del SRI prevalece (ver documentos.importar_xml) · RN-03 nota de crédito ligada a
su factura sin excederla · RN-05 periodo fiscal del comprobante · RN-07 nada se borra de la base.
Todo queda en la bitácora, sin nombres ni identificaciones de terceros. Ninguna función hace commit.
"""
from collections.abc import Mapping

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.contribuyente import Contribuyente
from app.models.documento import ORIGENES, TIPOS_DOCUMENTO, Documento, DocumentoItem
from app.models.usuario import Usuario, ahora
from app.modules.documentos import servicio as docs
from app.modules.documentos import totales
from app.modules.ia import servicio as ia
from app.modules.registro import adjuntos, formularios
from app.modules.registro import validaciones as v
from app.modules.registro.formularios import Comprobante, invalido
from app.modules.usuarios import parametros
from app.security import auditoria


class NoEditable(ValueError):
    """El documento no es un registro manual vigente. El mensaje se muestra al usuario."""


# ------------------------------------------------------------------ consultas
def tarifas_activas(db: Session) -> set:
    return {p.porcentaje for p in parametros.porcentajes_iva(db) if p.activo}


def _ventas_vigentes(contribuyente_id: int):
    """Facturas a las que se les puede asociar una nota de crédito de venta (de cualquier origen)."""
    return select(Documento).where(
        Documento.contribuyente_id == contribuyente_id, Documento.tipo == "factura", Documento.operacion == "venta",
        *Documento.vigentes()).order_by(Documento.fecha_emision.desc(), Documento.numero.desc())


def facturas_de_venta(db: Session, contribuyente_id: int) -> list[Documento]:
    """Las más recientes, para elegir en el formulario."""
    return list(db.scalars(_ventas_vigentes(contribuyente_id).limit(500)))


def ventas_con_numero(db: Session, contribuyente_id: int, numero: str) -> list[Documento]:
    return list(db.scalars(_ventas_vigentes(contribuyente_id).where(Documento.numero == numero)))


def recientes(db: Session, contribuyente_id: int, tipo: str, limite: int = 50) -> list[Documento]:
    """Registros manuales del contribuyente (incluidos los anulados)."""
    return list(db.scalars(select(Documento).where(
        Documento.contribuyente_id == contribuyente_id, Documento.tipo == tipo, Documento.origen == "manual",
        Documento.eliminado_en.is_(None)).order_by(Documento.id.desc()).limit(limite)))


def leer_datos(db: Session, tipo: str, datos: Mapping, lineas: list[Mapping]) -> Comprobante:
    return formularios.leer(tipo, datos, lineas, tarifas=tarifas_activas(db),
                            permitir_compras=settings.REG_PERMITIR_COMPRAS)


# ------------------------------------------------------------------ reglas
VENTA_A_SI_MISMO = "El cliente de una venta no puede ser el propio contribuyente."


def es_el_propio(c: Contribuyente, identificacion: str | None) -> bool:
    """¿Esa cédula o RUC es la del contribuyente? (la cédula y su RUC «…001» son la misma persona)."""
    return identificacion in v.identificaciones_equivalentes(c.identificacion)


def _emisor(c: Contribuyente, datos: Comprobante) -> str:
    """En una compra emite el proveedor; en ventas, notas de venta y retenciones emite el contribuyente."""
    es_compra_de_bienes = datos.tipo == "factura" and datos.operacion == "compra"
    return datos.identificacion if es_compra_de_bienes else c.identificacion


def _revisar_factura_de_la_nota(db: Session, c: Contribuyente, datos: Comprobante, factura: Documento | None,
                                nota_id: int | None) -> None:
    """RN-03: la factura existe, es del contribuyente, está vigente y las notas no la exceden."""
    if (factura is None or factura.contribuyente_id != c.id or factura.tipo != "factura"
            or factura.operacion != "venta" or not factura.vigente):
        raise invalido("factura", "Elija una factura de venta vigente de este contribuyente.")
    if datos.fecha < factura.fecha_emision:
        raise invalido("fecha", "La nota de crédito no puede ser anterior a su factura.")
    disponible = factura.total - totales.total_en_notas(db, factura.id, excluir_id=nota_id)
    if datos.total > disponible:
        raise invalido("total", f"Las notas de crédito superarían el total de la factura {factura.numero} "
                                f"(disponible: {disponible}).")


def _revisar_duplicado(db: Session, c: Contribuyente, datos: Comprobante, emisor: str, doc_id: int | None) -> None:
    """RN-01: misma clave de acceso, o mismo tipo + emisor + número + fecha (los eliminados no cuentan)."""
    previo, coincide = docs.repetido(db, c.id, tipo=datos.tipo, emisor=emisor, numero=datos.numero, fecha=datos.fecha,
                                     clave=datos.clave, excluir_id=doc_id)
    if previo is None:
        return
    if coincide == "numero":
        raise invalido("numero", f"Ya está registrado el comprobante {datos.numero} del {datos.fecha:%d/%m/%Y} "
                                 f"(origen {ORIGENES.get(previo.origen)}). No se admiten duplicados.")
    raise invalido("clave_acceso", "Ya hay un comprobante con esa clave de acceso.")


def reutilizable_con_clave(db: Session, c: Contribuyente, clave: str | None, doc_id: int | None) -> Documento | None:
    """La clave es única en la base, también entre los eliminados. Un registro manual o escaneado eliminado se puede
    volver a ingresar (se reutiliza la fila); uno del SRI se recupera cargando su XML."""
    previo = docs.eliminado_con_clave(db, c.id, clave)
    if previo is None:
        return None
    if previo.origen == "sri":
        raise invalido("clave_acceso", "Ese comprobante vino del SRI y fue eliminado: vuelva a cargar su XML.")
    if doc_id is not None:
        raise invalido("clave_acceso", "Esa clave pertenece a un registro eliminado: déjela vacía.")
    return previo


def _revisar(db: Session, c: Contribuyente, datos: Comprobante, factura: Documento | None,
             doc_id: int | None) -> Documento | None:
    """Aplica las reglas. Devuelve el registro manual eliminado que se debe reutilizar, si lo hay."""
    emisor = _emisor(c, datos)
    if datos.tipo == "factura" and datos.operacion == "venta" and es_el_propio(c, datos.identificacion):
        raise invalido("identificacion", VENTA_A_SI_MISMO)
    if datos.tipo == "nota_credito":
        _revisar_factura_de_la_nota(db, c, datos, factura, doc_id)
    if datos.clave and not v.clave_describe(datos.clave, datos.tipo, emisor, datos.numero, datos.fecha):
        raise invalido("clave_acceso", "La clave de acceso no coincide con el tipo, RUC emisor, número o fecha.")
    _revisar_duplicado(db, c, datos, emisor, doc_id)
    return reutilizable_con_clave(db, c, datos.clave, doc_id)


def _volcar(c: Contribuyente, doc: Documento, datos: Comprobante, factura: Documento | None) -> None:
    doc.tipo, doc.numero, doc.fecha_emision, doc.clave_acceso = datos.tipo, datos.numero, datos.fecha, datos.clave
    doc.base_imponible, doc.iva, doc.total = datos.base, datos.iva, datos.total
    doc.ice, doc.propina, doc.emisor_actividad = datos.ice, datos.propina, datos.actividad
    doc.periodo_fiscal = datos.periodo_fiscal
    if datos.tipo == "nota_credito":
        doc.operacion, doc.motivo = "venta", datos.motivo
        doc.contraparte_tipo_id = factura.contraparte_tipo_id
        doc.receptor_identificacion, doc.receptor_nombre = factura.receptor_identificacion, factura.receptor_nombre
        doc.factura_relacionada_id, doc.cod_doc_modificado = factura.id, "01"
        doc.numero_modificado, doc.fecha_modificado = factura.numero, factura.fecha_emision
    else:
        doc.operacion, doc.contraparte_tipo_id = datos.operacion, datos.tipo_id
        if datos.tipo == "factura" and datos.operacion == "compra":
            doc.receptor_identificacion, doc.receptor_nombre = c.identificacion, c.nombre
        else:
            doc.receptor_identificacion, doc.receptor_nombre = datos.identificacion, datos.nombre
    es_compra_de_bienes = datos.tipo == "factura" and datos.operacion == "compra"
    doc.emisor_ruc = _emisor(c, datos)
    doc.emisor_razon_social = datos.nombre if es_compra_de_bienes else c.nombre


def _lineas(datos: Comprobante) -> list[DocumentoItem]:
    return [DocumentoItem(**it) for it in datos.items]


# ------------------------------------------------------------------ auditoría (antes / después)
_PERSONALES = ("identificacion", "nombre", "motivo", "detalle")   # solo se anota que cambiaron, no su valor


def contraparte_de(doc: Documento) -> tuple[str | None, str | None]:
    """(identificación, nombre) del cliente o proveedor, tal como se ingresan en el formulario."""
    if doc.operacion == "compra" and doc.tipo == "factura":
        return doc.emisor_ruc, doc.emisor_razon_social
    return doc.receptor_identificacion, doc.receptor_nombre


def _foto(doc: Documento) -> dict:
    identificacion, nombre = contraparte_de(doc)
    return {"numero": doc.numero, "fecha": doc.fecha_emision, "base": f"{doc.base_imponible:.2f}",
            "iva": f"{doc.iva:.2f}", "total": f"{doc.total:.2f}", "ice": f"{doc.ice or 0:.2f}",
            "propina": f"{doc.propina or 0:.2f}", "periodo": doc.periodo_fiscal,
            "factura": doc.numero_modificado, "con_clave": bool(doc.clave_acceso), "identificacion": identificacion,
            "nombre": nombre, "motivo": doc.motivo, "detalle": _huella_lineas(doc.items)}


def _huella_lineas(items: list[DocumentoItem]) -> tuple:
    """Lo que define cada línea (si cambia en una compra, hay que volver a clasificar)."""
    return tuple((i.descripcion, f"{i.base_imponible or 0:.2f}", f"{i.iva_porcentaje or 0:.2f}", i.codigo_retencion,
                  f"{i.valor_retenido or 0:.2f}", i.doc_sustento_numero) for i in items)


def _actualizar_lineas(db: Session, doc: Documento, datos: Comprobante, cambia_emisor: bool) -> None:
    """Si las líneas siguen siendo las mismas se actualizan en su sitio (se conserva la clasificación)."""
    nuevas = _lineas(datos)
    if not cambia_emisor and _huella_lineas(doc.items) == _huella_lineas(nuevas):
        for actual, valores in zip(doc.items, datos.items):
            # Solo lo que trae este tipo de comprobante: una retención no tiene cantidad ni IVA por línea.
            for columna, valor in valores.items():
                setattr(actual, columna, valor)
        return
    ia.reiniciar_documento(db, doc)         # cambió lo que se clasifica: la categoría se vuelve a pedir
    doc.estado = "pendiente_clasificacion"
    db.flush()
    doc.items = nuevas


def _diferencias(antes: dict, despues: dict) -> str:
    cambios = [f"{k} modificado" if k in _PERSONALES else f"{k}: {antes[k]} → {despues[k]}"
               for k in antes if antes[k] != despues[k]]
    return "; ".join(cambios) or "sin cambios"


def _auditar(db: Session, request: Request | None, usuario: Usuario, accion: str, doc: Documento,
             detalle: str) -> None:
    auditoria.registrar(db, request, usuario, f"registro.{accion}", "documento", doc.id,
                        f"{TIPOS_DOCUMENTO[doc.tipo]} {doc.numero} · {detalle}")


# ------------------------------------------------------------------ alta (RF-REG-01/02/03)
def crear(db: Session, usuario: Usuario, c: Contribuyente, datos: Comprobante, *, via: str,
          factura: Documento | None = None, request: Request | None = None) -> Documento:
    if not c.activo or c.eliminado_en is not None:
        raise invalido("contribuyente", "El contribuyente está inactivo.")
    doc = _revisar(db, c, datos, factura, None)
    if doc is None:
        doc = Documento(contribuyente_id=c.id)
    else:                                   # se vuelve a ingresar un registro manual que se había eliminado
        ia.reiniciar_documento(db, doc)
        doc.eliminado_en = doc.eliminado_por = doc.anulado_en = doc.anulado_por = doc.anulacion_motivo = None
    _volcar(c, doc, datos, factura)
    doc.items = _lineas(datos)
    doc.origen, doc.via, doc.estado = "manual", via, "pendiente_clasificacion"
    doc.registro_manual_en, doc.creado_por = ahora(), usuario.id
    db.add(doc)
    db.flush()
    if doc.tipo == "factura":
        docs.vincular_nota_credito(db, doc)      # notas que llegaron antes que su factura
    _auditar(db, request, usuario, "crear", doc,
             f"{doc.operacion} · total {doc.total:.2f} · IVA {doc.iva:.2f} · vía {via}")
    return doc


# ------------------------------------------------------------------ cambios (RF-REG-05, RN-07)
def exigir_manual(doc: Documento) -> None:
    if doc.origen != "manual":
        raise NoEditable("Solo se pueden modificar los registros ingresados a mano.")


def exigir_editable(db: Session, doc: Documento) -> None:
    exigir_manual(doc)
    if doc.anulado_en is not None:
        raise NoEditable("El registro está anulado: ya no se puede modificar.")
    entrada = ia.en_cola(db, doc.id)
    if entrada is not None and entrada.estado == "en_proceso":
        raise NoEditable("El documento se está clasificando: espere un momento.")


def _revisar_factura_con_notas(db: Session, doc: Documento, datos: Comprobante) -> None:
    """RN-03: si ya tiene notas de crédito, la edición no puede dejarlas incoherentes."""
    if doc.tipo != "factura" or not totales.notas_vigentes(db, doc.id):
        return
    if datos.numero != doc.numero or datos.identificacion != contraparte_de(doc)[0]:
        raise invalido("numero", "La factura tiene notas de crédito: no se puede cambiar su número ni el cliente.")
    if datos.total < totales.total_en_notas(db, doc.id):
        raise invalido("total", "El total no puede ser menor que la suma de sus notas de crédito.")
    primera = min(n.fecha_emision for n in docs.notas_de_credito(db, doc) if n.vigente)
    if datos.fecha > primera:
        raise invalido("fecha", "La factura no puede ser posterior a sus notas de crédito.")


def editar(db: Session, usuario: Usuario, doc: Documento, datos: Comprobante, *, factura: Documento | None = None,
           request: Request | None = None) -> None:
    exigir_editable(db, doc)
    if doc.tipo == "factura" and datos.operacion != doc.operacion:
        raise invalido("operacion", "No se puede cambiar el tipo de operación: elimine el registro e ingréselo de nuevo.")
    c = doc.contribuyente
    _revisar_factura_con_notas(db, doc, datos)
    _revisar(db, c, datos, factura, doc.id)
    antes = _foto(doc)
    _actualizar_lineas(db, doc, datos, _emisor(c, datos) != doc.emisor_ruc)
    _volcar(c, doc, datos, factura)
    db.flush()
    if doc.tipo == "factura":
        docs.vincular_nota_credito(db, doc)
    _auditar(db, request, usuario, "editar", doc, _diferencias(antes, _foto(doc)))


def anular(db: Session, usuario: Usuario, doc: Documento, motivo: str, request: Request | None = None) -> None:
    """El registro se conserva y se muestra como anulado; deja de contar en los totales."""
    exigir_editable(db, doc)
    marcar_anulado(db, usuario, doc, motivo)
    _auditar(db, request, usuario, "anular", doc, f"estado: vigente → anulado · total {doc.total:.2f}")


def marcar_anulado(db: Session, usuario: Usuario, doc: Documento, motivo: str) -> None:
    """Lo común a anular un registro manual o escaneado (RN-03 y RN-07). Quien llama comprueba el origen y audita."""
    docs.exigir_sin_notas(db, doc)
    try:
        doc.anulacion_motivo = v.texto(motivo, minimo=3, maximo=300)
    except v.ValorInvalido as e:
        raise invalido("motivo_anulacion", f"Motivo de anulación: {e}") from None
    doc.anulado_en, doc.anulado_por = ahora(), usuario.id
    entrada = ia.en_cola(db, doc.id)
    if entrada is not None:
        db.delete(entrada)


def eliminar(db: Session, usuario: Usuario, doc: Documento, request: Request | None = None) -> None:
    exigir_manual(doc)
    docs.eliminar(db, usuario, doc, request)


def adjuntar(db: Session, usuario: Usuario, doc: Documento, nombre_original: str, contenido: bytes,
             request: Request | None = None) -> str | None:
    """RF-REG-06. Devuelve el archivo anterior (quien llama lo borra DESPUÉS del commit)."""
    exigir_editable(db, doc)
    anterior = doc.adjunto_archivo
    doc.adjunto_archivo, doc.adjunto_tipo = adjuntos.guardar(nombre_original, contenido)
    _auditar(db, request, usuario, "adjuntar", doc,
             f"respaldo {'reemplazado' if anterior else 'agregado'} ({doc.adjunto_tipo}, {len(contenido)} bytes)")
    return anterior
