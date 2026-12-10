"""Clasificación de gastos (RF-IA) y su revisión por el usuario.

Orden al clasificar un comprobante (nunca se llama a la IA si se puede evitar):
1. Si ya tiene clasificación y no se pidió reclasificar, no se hace nada (caché).
2. Una corrección manual, revisada o validada no se pisa sin confirmación.
3. Nota de crédito: hereda la categoría de su factura (RN-03).
4. Regla del proveedor del contribuyente (RF-IA-07).
5. IA (OpenAI), con límite de consumo, validación del JSON y reintento limitado.

Solo se clasifican facturas y notas de crédito de COMPRA. Las ventas y las retenciones no son un gasto.
Los registros anulados (RN-07) tampoco.
"""
import json
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal

from fastapi import Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import Secreto, settings
from app.models.contribuyente import Contribuyente
from app.models.documento import Documento, DocumentoItem
from app.models.ia import (Clasificacion, ClasificacionItem, ColaIA, HistorialClasificacion, ReglaProveedor)
from app.models.parametros import Categoria
from app.models.usuario import Usuario, ahora
from app.modules.ia import cliente, consumo, esquemas, privacidad
from app.modules.registro.validaciones import texto_seguro
from app.modules.usuarios import contribuyentes as svc_contrib
from app.security import auditoria
from app.security.cifrado import CifradoNoConfigurado, descifrar_texto

CENTAVO = Decimal("0.01")


class ErrorClasificacion(ValueError):
    """Acción no permitida (RN-04, categoría inválida...). El mensaje se muestra al usuario."""


class LimiteAlcanzado(Exception):
    """RF-IA-08: no se llama a la IA."""


class IAPospuesta(Exception):
    """Necesita la IA, pero ya falló en este lote: queda en cola."""


@dataclass
class Resultado:
    codigo: str      # clasificado | ya_clasificado | protegida | no_aplica | sin_factura | revision_manual
    mensaje: str


# ------------------------------------------------------------------ consultas
def clase_de_documento(doc: Documento) -> str | None:
    """'factura' o 'nota_credito' si se clasifica como gasto; None si no aplica."""
    es_gasto = doc.operacion == "compra" and doc.tipo in ("factura", "nota_credito")
    return doc.tipo if es_gasto and doc.anulado_en is None else None


def categorias_activas(db: Session) -> list[Categoria]:
    return list(db.scalars(select(Categoria).where(Categoria.activa.is_(True)).order_by(Categoria.orden, Categoria.id)))


def clasificacion_de(db: Session, doc_id: int) -> Clasificacion | None:
    return db.scalar(select(Clasificacion).where(Clasificacion.documento_id == doc_id)
                     .execution_options(populate_existing=True))


def items_clasificados(db: Session, doc_id: int) -> dict[int, ClasificacionItem]:
    filas = db.scalars(select(ClasificacionItem).where(ClasificacionItem.documento_id == doc_id)
                       .execution_options(populate_existing=True))
    return {f.documento_item_id: f for f in filas}


def historial(db: Session, doc_id: int) -> list[HistorialClasificacion]:
    return list(db.scalars(select(HistorialClasificacion).where(HistorialClasificacion.documento_id == doc_id)
                           .order_by(HistorialClasificacion.id.desc()).limit(50)))


def en_cola(db: Session, doc_id: int) -> ColaIA | None:
    return db.scalar(select(ColaIA).where(ColaIA.documento_id == doc_id).execution_options(populate_existing=True))


def protegida(doc: Documento, clas: Clasificacion | None) -> bool:
    """Decisiones de una persona: no se pisan sin confirmación."""
    return doc.estado == "validado" or (clas is not None and (clas.origen == "manual" or clas.estado == "revisado"))


# ------------------------------------------------------------------ distribución de montos (RF-IA-04)
def _repartir(total: Decimal, pesos: list[Decimal]) -> list[Decimal]:
    """Reparte `total` en proporción a los pesos, al centavo y sin perder ni sobrar (mayor residuo)."""
    centavos = int((total / CENTAVO).to_integral_value(rounding=ROUND_HALF_UP))
    suma = sum(pesos, Decimal(0))
    if suma <= 0:
        pesos, suma = [Decimal(1)] + [Decimal(0)] * (len(pesos) - 1), Decimal(1)
    cuotas = [centavos * p / suma for p in pesos]
    partes = [int(c.to_integral_value(rounding=ROUND_FLOOR)) for c in cuotas]
    orden = sorted(range(len(pesos)), key=lambda i: (partes[i] - cuotas[i], i))
    for i in orden[:centavos - sum(partes)]:
        partes[i] += 1
    return [Decimal(p) * CENTAVO for p in partes]


def distribucion(doc: Documento) -> list[tuple[int | None, Decimal, Decimal]]:
    """[(categoria_id, base imponible, IVA)] cuyas sumas son EXACTAMENTE la base y el IVA del documento."""
    grupos: dict[int | None, list[Decimal]] = {}
    for it in doc.items:
        g = grupos.setdefault(it.categoria_id, [Decimal(0), Decimal(0)])
        g[0] += it.base_imponible or 0
        g[1] += it.iva_valor or 0
    if not grupos:
        return [(doc.categoria_id, doc.base_imponible, doc.iva)]
    claves = list(grupos)
    pesos_base = [max(Decimal(0), grupos[k][0]) for k in claves]
    pesos_iva = [max(Decimal(0), grupos[k][1]) for k in claves]
    bases = _repartir(doc.base_imponible, pesos_base)
    ivas = _repartir(doc.iva, pesos_iva if sum(pesos_iva) > 0 else pesos_base)
    return list(zip(claves, bases, ivas))


repartir = _repartir        # nombre público: lo usan también las notas de crédito y el registro manual


def _categoria_principal(items: list[DocumentoItem]) -> int | None:
    """La de mayor base imponible (a igualdad, la que aparece primero)."""
    suma: dict[int, Decimal] = {}
    for it in items:
        if it.categoria_id is not None:
            suma[it.categoria_id] = suma.get(it.categoria_id, Decimal(0)) + (it.base_imponible or 0)
    return max(suma, key=suma.get) if suma else None


# ------------------------------------------------------------------ guardar una clasificación
def _historia(db: Session, doc_id: int, accion: str, antes: tuple, categoria_id, origen: str, usuario_id,
              confianza=None, item_id: int | None = None) -> None:
    db.add(HistorialClasificacion(documento_id=doc_id, documento_item_id=item_id, accion=accion,
                                  categoria_anterior_id=antes[0], origen_anterior=antes[1],
                                  categoria_nueva_id=categoria_id, origen_nuevo=origen, confianza=confianza,
                                  usuario_id=usuario_id))


def _fila_documento(db: Session, doc: Documento) -> Clasificacion:
    clas = clasificacion_de(db, doc.id)
    if clas is None:
        clas = Clasificacion(documento_id=doc.id, origen="manual", estado="requiere_revision")
        db.add(clas)
    return clas


# ------------------------------------------------------------------ persona beneficiaria (Vivienda)
CATEGORIA_CON_BENEFICIARIO = "vivienda"


def pide_beneficiario(db: Session, doc: Documento) -> bool:
    """Una factura de compra con la categoría Vivienda (en el documento o en alguna línea)."""
    ids = {i for i in [doc.categoria_id, *(it.categoria_id for it in doc.items)] if i}
    if doc.tipo != "factura" or doc.operacion != "compra" or not ids:
        return False
    return any(n.strip().lower() == CATEGORIA_CON_BENEFICIARIO
               for n in db.scalars(select(Categoria.nombre).where(Categoria.id.in_(ids))))


def ajustar_beneficiario(db: Session, doc: Documento) -> None:
    """Al quedar en Vivienda se guarda como beneficiario al titular (supuesto; el usuario puede cambiarlo).
    Si deja de ser Vivienda, el dato ya no aplica y se quita."""
    if not pide_beneficiario(db, doc):
        doc.beneficiario = None
    elif not doc.beneficiario:
        doc.beneficiario = doc.contribuyente.nombre


def guardar_beneficiario(db: Session, usuario: Usuario, doc: Documento, nombre: str,
                         request: Request | None = None) -> None:
    """No hace commit."""
    if not pide_beneficiario(db, doc):
        raise ErrorClasificacion("Solo los gastos de Vivienda llevan persona beneficiaria.")
    limpio = texto_seguro(nombre)[:300]
    if len(limpio) < 3:
        raise ErrorClasificacion("Escriba el nombre de la persona beneficiaria (al menos 3 letras).")
    doc.beneficiario = limpio
    auditoria.registrar(db, request, usuario, "documento.beneficiario", "documento", doc.id,
                        f"{doc.numero} · persona beneficiaria modificada")


def _filas_items(db: Session, doc: Documento) -> dict[int, ClasificacionItem]:
    """Una fila por cada línea del documento (crea las que falten, marcadas para revisión)."""
    filas = items_clasificados(db, doc.id)
    for it in doc.items:
        if it.id not in filas:
            filas[it.id] = ClasificacionItem(documento_id=doc.id, documento_item_id=it.id, origen="manual",
                                             categoria_id=it.categoria_id, requiere_revision=True)
            db.add(filas[it.id])
    return filas


def _aplicar(db: Session, doc: Documento, por_item: list[dict], *, origen: str, usuario_id: int | None,
             modelo: str | None = None, tokens: tuple[int, int] = (0, 0), accion: str = "clasificar") -> Clasificacion:
    """`por_item`: en el orden de doc.items: {categoria_id, confianza, justificacion, requiere_revision}."""
    previa = clasificacion_de(db, doc.id)
    antes = (previa.categoria_id, previa.origen) if previa else (None, None)
    filas = _filas_items(db, doc)
    for it, dato in zip(doc.items, por_item):
        f = filas[it.id]
        f.categoria_id, f.confianza = dato["categoria_id"], dato["confianza"]
        f.justificacion, f.origen = dato["justificacion"][:500], origen
        f.requiere_revision, f.usuario_id = dato["requiere_revision"], usuario_id
        it.categoria_id = dato["categoria_id"]

    doc.categoria_id = _categoria_principal(doc.items)
    ajustar_beneficiario(db, doc)
    revisar = any(d["requiere_revision"] for d in por_item)
    confianzas = [d["confianza"] for d in por_item if d["confianza"] is not None]
    distintas = {d["categoria_id"] for d in por_item}
    if len(distintas) > 1:
        nombres = db.scalars(select(Categoria.nombre).where(Categoria.id.in_([c for c in distintas if c]))
                             .order_by(Categoria.orden))
        justificacion = f"Factura mixta: {', '.join(nombres)}. Vea la distribución por ítem."
    else:
        mayor = max(range(len(por_item)), key=lambda i: doc.items[i].base_imponible or 0)
        justificacion = por_item[mayor]["justificacion"]

    clas = _fila_documento(db, doc)
    clas.categoria_id, clas.confianza = doc.categoria_id, min(confianzas) if confianzas else None
    clas.justificacion, clas.origen = justificacion[:500], origen
    clas.estado = "requiere_revision" if revisar else "clasificado"
    clas.usuario_id, clas.modelo, clas.tokens_entrada, clas.tokens_salida = usuario_id, modelo, *tokens
    clas.creado_en = ahora()
    doc.estado = "requiere_revision" if revisar else "clasificado"
    _historia(db, doc.id, accion, antes, doc.categoria_id, origen, usuario_id, clas.confianza)
    auditoria.registrar(db, None, None, "documento.clasificar", "documento", doc.id,
                        f"{doc.numero} · origen {origen} · {clas.estado}", usuario_id=usuario_id)
    return clas


def _revision_manual(db: Session, doc: Documento, usuario_id: int, motivo: str, tokens=(0, 0),
                     modelo: str | None = None) -> None:
    """RF-IA-03: sin respuesta utilizable. Queda marcado para que una persona asigne la categoría."""
    previa = clasificacion_de(db, doc.id)
    antes = (previa.categoria_id, previa.origen) if previa else (None, None)
    for f in _filas_items(db, doc).values():
        f.categoria_id, f.confianza, f.justificacion, f.requiere_revision = None, None, "", True
        f.origen = "ia"
    for it in doc.items:
        it.categoria_id = None
    doc.categoria_id, doc.estado = None, "requiere_revision"
    ajustar_beneficiario(db, doc)
    clas = _fila_documento(db, doc)
    clas.categoria_id, clas.confianza, clas.justificacion = None, None, motivo[:500]
    clas.origen, clas.estado, clas.usuario_id, clas.modelo = "ia", "revision_manual", usuario_id, modelo
    clas.tokens_entrada, clas.tokens_salida = tokens
    clas.creado_en = ahora()
    _historia(db, doc.id, "clasificar", antes, None, "ia", usuario_id)
    auditoria.registrar(db, None, None, "documento.clasificar", "documento", doc.id,
                        f"{doc.numero} · pendiente de revisión manual", usuario_id=usuario_id)


# ------------------------------------------------------------------ herencia (RN-03) y reglas (RF-IA-07)
def _datos_heredados(db: Session, nota: Documento, factura: Documento) -> list[dict] | None:
    filas = items_clasificados(db, factura.id)
    principal = clasificacion_de(db, factura.id)
    if principal is None or principal.categoria_id is None:
        return None
    por_clave = {}
    for it in factura.items:
        f = filas.get(it.id)
        if f and f.categoria_id:
            por_clave.setdefault((it.descripcion or "").strip().lower(), f)
    out = []
    for it in nota.items:
        f = por_clave.get((it.descripcion or "").strip().lower())
        revisar = f.requiere_revision if f else principal.estado == "requiere_revision"
        out.append({"categoria_id": f.categoria_id if f else principal.categoria_id,
                    "confianza": f.confianza if f else principal.confianza,
                    "justificacion": f"Heredada de la factura {factura.numero}.", "requiere_revision": revisar})
    return out


def heredar(db: Session, nota: Documento, usuario_id: int | None) -> bool:
    factura = db.get(Documento, nota.factura_relacionada_id) if nota.factura_relacionada_id else None
    if factura is None or not factura.vigente or factura.contribuyente_id != nota.contribuyente_id:
        return False
    datos = _datos_heredados(db, nota, factura)
    if not datos or not nota.items:
        return False
    _aplicar(db, nota, datos, origen="factura", usuario_id=usuario_id)
    return True


def _propagar_a_notas(db: Session, factura: Documento, usuario_id: int | None) -> None:
    """Al cambiar la categoría de una factura, sus notas de crédito la siguen (salvo las decididas por una persona)."""
    if factura.tipo != "factura":
        return
    db.flush()
    notas = db.scalars(select(Documento).where(Documento.factura_relacionada_id == factura.id,
                                               *Documento.vigentes(), Documento.operacion == "compra"))
    for n in notas:
        if not protegida(n, clasificacion_de(db, n.id)):
            heredar(db, n, usuario_id)


def regla_para(db: Session, doc: Documento) -> ReglaProveedor | None:
    return db.scalar(select(ReglaProveedor).join(Categoria, ReglaProveedor.categoria_id == Categoria.id).where(
        ReglaProveedor.contribuyente_id == doc.contribuyente_id, ReglaProveedor.proveedor_ruc == doc.emisor_ruc,
        ReglaProveedor.activa.is_(True), ReglaProveedor.eliminado_en.is_(None), Categoria.activa.is_(True)))


def guardar_regla(db: Session, doc: Documento, categoria_id: int, usuario: Usuario,
                  request: Request | None = None) -> ReglaProveedor:
    r = db.scalar(select(ReglaProveedor).where(ReglaProveedor.contribuyente_id == doc.contribuyente_id,
                                               ReglaProveedor.proveedor_ruc == doc.emisor_ruc))
    if r is None:
        r = ReglaProveedor(contribuyente_id=doc.contribuyente_id, proveedor_ruc=doc.emisor_ruc,
                           proveedor_nombre=doc.emisor_razon_social, categoria_id=categoria_id,
                           creado_por=usuario.id)
        db.add(r)
    r.categoria_id, r.proveedor_nombre, r.activa = categoria_id, doc.emisor_razon_social, True
    r.eliminado_en = r.eliminado_por = None
    db.flush()
    auditoria.registrar(db, request, usuario, "ia.regla_guardar", "regla_proveedor", r.id,
                        f"Contribuyente {doc.contribuyente_id}")
    return r


def reglas_visibles(db: Session, usuario: Usuario):
    ids = svc_contrib.visibles(db, usuario).with_only_columns(Contribuyente.id)
    return select(ReglaProveedor).where(ReglaProveedor.contribuyente_id.in_(ids), ReglaProveedor.eliminado_en.is_(None))


def obtener_regla(db: Session, usuario: Usuario, regla_id: int) -> ReglaProveedor | None:
    return db.scalar(reglas_visibles(db, usuario).where(ReglaProveedor.id == regla_id))


def cambiar_regla(db: Session, usuario: Usuario, r: ReglaProveedor, accion: str,
                  request: Request | None = None) -> None:
    if accion == "eliminar":                     # borrado lógico (RN-07)
        r.eliminado_en, r.eliminado_por, r.activa = ahora(), usuario.id, False
    else:
        r.activa = accion == "activar"
    auditoria.registrar(db, request, usuario, f"ia.regla_{accion}", "regla_proveedor", r.id,
                        f"Contribuyente {r.contribuyente_id}")


# ------------------------------------------------------------------ clasificar
def clave_para(usuario: Usuario) -> str:
    """OPENAI_API_KEY del .env; si no existe, el token cifrado del usuario (Fase 1). Nunca se muestra."""
    if settings.OPENAI_API_KEY:
        return Secreto(settings.OPENAI_API_KEY)
    if usuario.openai_token_cifrado:
        if usuario.openai_token_validado is None:   # RF-USR-04
            raise cliente.ErrorIA("sin_clave", "Su token de OpenAI aún no está verificado: pulse «Probar conexión» "
                                               "en Configuración.")
        try:
            return Secreto(descifrar_texto(usuario.openai_token_cifrado))
        except CifradoNoConfigurado:
            raise cliente.ErrorIA("sin_clave", "No se pudo descifrar su token de OpenAI. Guárdelo de nuevo en "
                                               "Configuración.") from None
    raise cliente.ErrorIA("sin_clave", "No hay clave de OpenAI: agregue OPENAI_API_KEY en el archivo .env (y reinicie) "
                                       "o guarde su token en Configuración.")


def _consultar_ia(db: Session, usuario: Usuario, doc: Documento, al_intentar):
    """Devuelve (por_item | None si no hubo respuesta válida, motivo, tokens)."""
    clave = clave_para(usuario)
    categorias = categorias_activas(db)
    if not categorias:
        raise cliente.ErrorIA("sin_categorias", "No hay categorías activas: revise Configuración → Parámetros.")
    nombres = [c.nombre for c in categorias]
    id_de = {c.nombre: c.id for c in categorias}
    esquema = esquemas.esquema_json(nombres)
    umbral = Decimal(str(settings.IA_UMBRAL_CONFIANZA))
    a_revisar = {n.strip().casefold() for n in settings.IA_CATEGORIAS_REVISION.split(";") if n.strip()}
    por_item: list[dict] = []
    entrada = salida = 0
    motivo = ""
    lineas = list(doc.items)
    paso = settings.IA_ITEMS_POR_PETICION
    for inicio in range(0, len(lineas), paso):
        grupo = lineas[inicio:inicio + paso]
        carga = privacidad.construir_carga(doc, grupo, doc.emisor_actividad)
        max_salida = settings.IA_MAX_SALIDA_TOKENS   # con margen: los modelos que «razonan» gastan salida
        cuerpo = cliente.construir_peticion(carga, esquema, max_salida)
        respuestas = None
        for _ in range(settings.IA_MAX_INTENTOS_RESPUESTA):
            estimado_entrada = len(json.dumps(cuerpo, ensure_ascii=False)) // 3 + 50
            bloqueo = consumo.motivo_de_bloqueo(db, usuario.id, estimado_entrada, max_salida)
            if bloqueo:
                raise LimiteAlcanzado(bloqueo)
            db.commit()                                  # sin transacción abierta mientras se espera a la API
            r = cliente.llamar(clave, cuerpo, al_intentar)
            entrada, salida = entrada + r.tokens_entrada, salida + r.tokens_salida
            try:
                if r.texto is None:
                    raise esquemas.RespuestaInvalida("La IA rechazó la petición o la respuesta llegó incompleta.")
                respuestas = esquemas.validar(r.texto, nombres, len(grupo))
            except esquemas.RespuestaInvalida as e:
                motivo = str(e)
            consumo.registrar(db, usuario.id, doc.id, settings.OPENAI_MODEL, r.tokens_entrada, r.tokens_salida,
                              "ok" if respuestas is not None else "respuesta_invalida")
            db.commit()                                  # lo consumido se guarda aunque algo falle después
            if respuestas is not None:
                break
        if respuestas is None:
            return None, motivo, (entrada, salida)
        for resp in respuestas:
            confianza = Decimal(str(resp.confianza)).quantize(Decimal("0.001"), rounding=ROUND_FLOOR)
            por_item.append({"categoria_id": id_de[resp.categoria], "confianza": confianza,
                             "justificacion": resp.justificacion,
                             "requiere_revision": confianza < umbral or resp.categoria.casefold() in a_revisar})
    return por_item, "", (entrada, salida)


def clasificar(db: Session, usuario: Usuario, doc: Documento, *, forzar: bool = False,
               sobrescribir_manual: bool = False, ia_disponible: bool = True,
               al_intentar: Callable[[], None] | None = None) -> Resultado:
    """Clasifica un documento que `usuario` ya puede ver. Hace commit. Puede lanzar cliente.ErrorIA,
    LimiteAlcanzado o IAPospuesta."""
    clase = clase_de_documento(doc)
    if clase is None:
        return Resultado("no_aplica", "Solo se clasifican las facturas y notas de crédito de compra.")
    clas = clasificacion_de(db, doc.id)
    if clas is not None and not forzar:
        return Resultado("ya_clasificado", "Ya estaba clasificado (no se volvió a consultar a la IA).")
    if protegida(doc, clas) and not sobrescribir_manual:
        return Resultado("protegida", "No se sobrescribió: tiene una decisión de un usuario. "
                                      "Para reemplazarla marque la confirmación.")

    if clase == "nota_credito":
        if heredar(db, doc, usuario.id):
            db.commit()
            return Resultado("clasificado", "La nota de crédito heredó la categoría de su factura.")
        return Resultado("sin_factura", "La nota de crédito se clasificará cuando su factura tenga categoría "
                                        "(o asígnela a mano).")

    regla = regla_para(db, doc)
    if regla is not None and doc.items:
        dato = {"categoria_id": regla.categoria_id, "confianza": None, "requiere_revision": False,
                "justificacion": "Regla guardada para este proveedor."}
        _aplicar(db, doc, [dato] * len(doc.items), origen="regla", usuario_id=usuario.id)
        regla.usos += 1
        _propagar_a_notas(db, doc, usuario.id)
        db.commit()
        return Resultado("clasificado", "Clasificado con la regla del proveedor (sin consultar a la IA).")

    if not doc.items:
        _revision_manual(db, doc, usuario.id, "El documento no tiene ítems que enviar a la IA.")
        db.commit()
        return Resultado("revision_manual", "El documento no tiene ítems: asigne la categoría a mano.")
    if not ia_disponible:
        raise IAPospuesta()

    antes = (doc.estado, (clas.actualizado_en, clas.origen, clas.estado) if clas else None)
    por_item, motivo, tokens = _consultar_ia(db, usuario, doc, al_intentar)

    # Mientras la IA respondía, una persona pudo corregir o eliminar el documento: su decisión manda.
    db.refresh(doc)
    nueva = clasificacion_de(db, doc.id)
    despues = (doc.estado, (nueva.actualizado_en, nueva.origen, nueva.estado) if nueva else None)
    if not doc.vigente or antes != despues:
        return Resultado("protegida", "El documento cambió mientras se clasificaba: se conservó lo que había.")

    if por_item is None:
        if clas is not None and clas.categoria_id is not None:
            return Resultado("protegida", f"{motivo} Se conservó la clasificación anterior.")
        _revision_manual(db, doc, usuario.id, motivo, tokens, settings.OPENAI_MODEL)
        db.commit()
        return Resultado("revision_manual", f"{motivo} Queda pendiente de revisión manual.")
    _aplicar(db, doc, por_item, origen="ia", usuario_id=usuario.id, modelo=settings.OPENAI_MODEL, tokens=tokens)
    _propagar_a_notas(db, doc, usuario.id)
    db.commit()
    if doc.estado == "requiere_revision":
        return Resultado("clasificado", "Clasificado, pero requiere revisión (baja confianza o categoría sujeta a revisión).")
    return Resultado("clasificado", "Clasificado por la IA.")


# ------------------------------------------------------------------ revisión por el usuario (RF-IA-05/06, RN-04)
def _categoria_valida(db: Session, categoria_id: int | None) -> Categoria:
    cat = db.get(Categoria, categoria_id) if categoria_id else None
    if cat is None or not cat.activa:
        raise ErrorClasificacion("Seleccione una categoría activa.")
    return cat


def _exigir_clasificable(doc: Documento) -> None:
    if clase_de_documento(doc) is None:
        raise ErrorClasificacion("Solo se clasifican las facturas y notas de crédito de compra.")


def _cerrar_cola(db: Session, doc_id: int) -> None:
    c = en_cola(db, doc_id)
    if c is not None and c.estado in ("pendiente", "error"):
        c.estado, c.codigo_error, c.mensaje = "clasificado", None, "Categoría asignada por un usuario."


def corregir_documento(db: Session, usuario: Usuario, doc: Documento, categoria_id: int | None, *,
                       recordar: bool = False, request: Request | None = None) -> None:
    """RF-IA-06: la categoría elegida se aplica al documento y a todas sus líneas. No hace commit."""
    _exigir_clasificable(doc)
    cat = _categoria_valida(db, categoria_id)
    previa = clasificacion_de(db, doc.id)
    antes = (previa.categoria_id, previa.origen) if previa else (None, None)
    for it in doc.items:
        it.categoria_id = cat.id
    for f in _filas_items(db, doc).values():
        f.categoria_id, f.confianza, f.justificacion = cat.id, None, "Asignada por un usuario."
        f.origen, f.requiere_revision, f.usuario_id = "manual", False, usuario.id
    doc.categoria_id, doc.estado = cat.id, "clasificado"
    ajustar_beneficiario(db, doc)
    clas = _fila_documento(db, doc)
    clas.categoria_id, clas.confianza, clas.justificacion = cat.id, None, "Asignada por un usuario."
    clas.origen, clas.estado, clas.usuario_id, clas.modelo = "manual", "revisado", usuario.id, None
    clas.actualizado_en = ahora()
    _historia(db, doc.id, "corregir", antes, cat.id, "manual", usuario.id)
    auditoria.registrar(db, request, usuario, "documento.corregir_categoria", "documento", doc.id,
                        f"{doc.numero} · documento completo")
    if recordar and doc.tipo == "factura":
        guardar_regla(db, doc, cat.id, usuario, request)
    _cerrar_cola(db, doc.id)
    _propagar_a_notas(db, doc, usuario.id)


def corregir_item(db: Session, usuario: Usuario, doc: Documento, item_id: int, categoria_id: int | None,
                  request: Request | None = None) -> None:
    """RF-IA-04/06: cambia la categoría de UNA línea y recalcula la principal. No hace commit."""
    _exigir_clasificable(doc)
    item = next((i for i in doc.items if i.id == item_id), None)
    if item is None:
        raise ErrorClasificacion("Ese ítem no pertenece al documento.")
    cat = _categoria_valida(db, categoria_id)
    filas = _filas_items(db, doc)
    f = filas[item.id]
    antes = (f.categoria_id, f.origen)
    item.categoria_id = f.categoria_id = cat.id
    f.confianza, f.justificacion = None, "Asignada por un usuario."
    f.origen, f.requiere_revision, f.usuario_id = "manual", False, usuario.id
    pendientes = any(x.requiere_revision or x.categoria_id is None for x in filas.values())
    doc.categoria_id = _categoria_principal(doc.items)
    ajustar_beneficiario(db, doc)
    doc.estado = "requiere_revision" if pendientes else "clasificado"
    clas = _fila_documento(db, doc)
    clas.categoria_id, clas.origen, clas.usuario_id = doc.categoria_id, "manual", usuario.id
    clas.estado = "requiere_revision" if pendientes else "revisado"
    confianzas = [x.confianza for x in filas.values() if x.confianza is not None]
    clas.confianza = min(confianzas) if confianzas else None
    clas.justificacion = "Con ítems corregidos por un usuario."
    clas.actualizado_en = ahora()
    _historia(db, doc.id, "corregir", antes, cat.id, "manual", usuario.id, item_id=item.id)
    auditoria.registrar(db, request, usuario, "documento.corregir_categoria", "documento", doc.id,
                        f"{doc.numero} · un ítem")
    _cerrar_cola(db, doc.id)
    _propagar_a_notas(db, doc, usuario.id)


def confirmar(db: Session, usuario: Usuario, doc: Documento, request: Request | None = None) -> None:
    """El usuario revisó la clasificación propuesta y la da por correcta (condición de la RN-04). No hace commit."""
    _exigir_clasificable(doc)
    clas = clasificacion_de(db, doc.id)
    filas = items_clasificados(db, doc.id)
    if (clas is None or clas.categoria_id is None
            or any(i.id not in filas or filas[i.id].categoria_id is None for i in doc.items)):
        raise ErrorClasificacion("Falta la categoría: asígnela a mano.")
    for f in filas.values():
        f.requiere_revision, f.usuario_id = False, usuario.id
    clas.estado, clas.usuario_id, clas.actualizado_en = "revisado", usuario.id, ahora()
    if doc.estado != "validado":
        doc.estado = "clasificado"
    _historia(db, doc.id, "confirmar", (clas.categoria_id, clas.origen), clas.categoria_id, clas.origen,
              usuario.id, clas.confianza)
    auditoria.registrar(db, request, usuario, "documento.confirmar_categoria", "documento", doc.id, doc.numero)
    _propagar_a_notas(db, doc, usuario.id)


def validar(db: Session, usuario: Usuario, doc: Documento, request: Request | None = None) -> None:
    """RF-DOC-04 / RN-04: único camino a «Validado». Una baja confianza exige antes la revisión de un usuario."""
    _exigir_clasificable(doc)
    clas = clasificacion_de(db, doc.id)
    if clas is None:
        raise ErrorClasificacion("No se puede validar: primero hay que clasificar el documento.")
    if (clas.estado in ("requiere_revision", "revision_manual") or doc.estado == "requiere_revision"
            or any(f.requiere_revision for f in items_clasificados(db, doc.id).values())):
        raise ErrorClasificacion("No se puede validar: la clasificación requiere revisión. "
                                 "Confirme la categoría o corríjala primero.")
    if doc.estado == "validado":
        return
    if doc.estado != "clasificado":
        raise ErrorClasificacion("No se puede validar un documento sin clasificar.")
    doc.estado = "validado"
    _historia(db, doc.id, "validar", (clas.categoria_id, clas.origen), clas.categoria_id, clas.origen, usuario.id)
    auditoria.registrar(db, request, usuario, "documento.validar", "documento", doc.id, doc.numero)


# ------------------------------------------------------------------ mantenimiento
def reiniciar_documento(db: Session, doc: Documento) -> None:
    """Se vuelve a importar un documento eliminado: sus líneas son nuevas, así que la clasificación se descarta
    (el historial se conserva)."""
    db.execute(delete(ClasificacionItem).where(ClasificacionItem.documento_id == doc.id))
    db.execute(delete(Clasificacion).where(Clasificacion.documento_id == doc.id))
    db.execute(delete(ColaIA).where(ColaIA.documento_id == doc.id))
    doc.categoria_id = None


def borrar_de_titular(db: Session, c: Contribuyente) -> None:
    """RF-SEG-06: quita las reglas (revelan dónde compra) y los textos que pudieran describir sus compras."""
    ids = select(Documento.id).where(Documento.contribuyente_id == c.id)
    db.execute(delete(ReglaProveedor).where(ReglaProveedor.contribuyente_id == c.id))
    db.execute(delete(ColaIA).where(ColaIA.documento_id.in_(ids)))
    for modelo in (Clasificacion, ClasificacionItem):
        for f in db.scalars(select(modelo).where(modelo.documento_id.in_(ids))):
            f.justificacion = ""
