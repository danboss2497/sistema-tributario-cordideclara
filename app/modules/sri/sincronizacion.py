"""Servicio de sincronización con el SRI (RF-SRI-01 a 10): crea la bitácora, ejecuta con reintentos controlados,
detecta captcha/cambios del portal y carga lotes de XML. Funciona con CUALQUIER adaptador que cumpla `PortalSRI`.
"""
import io
import logging
import re
import threading
import time
import zipfile
import zlib
from datetime import date

from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models.contribuyente import Contribuyente
from app.models.documento import TIPOS_SYNC, ProgramacionSync, Sincronizacion
from app.models.usuario import ahora
from app.modules.documentos import servicio as docs
from app.modules.sri import clave_acceso as ca
from app.modules.sri import portal as portales
from app.modules.sri import servicio_web
from app.modules.sri.portal.errores import CambioPortal, ErrorPortal
from app.modules.usuarios import contribuyentes as svc_contrib
from app.security import auditoria
from app.security.cifrado import CifradoNoConfigurado

log = logging.getLogger("sri.sincronizacion")

LOTE_COMMIT = 25                    # cada cuántos comprobantes se guarda el avance (y se ve en la pantalla)
MAX_DETALLE_ERRORES = 50
MAX_ZIP_ENTRADAS = 5000
MAX_ZIP_TOTAL = 300 * 1024 * 1024
MAX_ARCHIVO = 10 * 1024 * 1024
_LOCK_PORTAL = threading.Lock()     # un solo recorrido del portal a la vez (no saturar ni parecer un ataque)
_LOCK_SERVICIO = threading.Lock()   # y una sola tanda de consultas al servicio web a la vez
MAX_CLAVES = 2000
_AJENO = "no pertenece a este contribuyente"


class FiltrosInvalidos(ValueError):
    pass


# ------------------------------------------------------------------ filtros (RF-SRI-03)
def calcular_rango(anio: int | None, mes: int | None, desde: date | None, hasta: date | None,
                   hoy: date | None = None) -> tuple[int, int | None, date, date]:
    """Año obligatorio; mes opcional (vacío = todo el año); rango de fechas opcional dentro de ese periodo."""
    hoy = hoy or date.today()
    if anio is None or not (2000 <= anio <= hoy.year + 1):
        raise FiltrosInvalidos(f"Elija un año entre 2000 y {hoy.year + 1}.")
    if mes is not None and not (1 <= mes <= 12):
        raise FiltrosInvalidos("El mes debe estar entre 1 y 12.")
    ini = date(anio, mes or 1, 1)
    fin = (date(anio + (mes == 12), (mes % 12) + 1, 1) if mes else date(anio + 1, 1, 1))
    fin = date.fromordinal(fin.toordinal() - 1)
    if desde is not None or hasta is not None:
        d, h = desde or ini, hasta or fin
        if d > h:
            raise FiltrosInvalidos("La fecha «desde» no puede ser posterior a la fecha «hasta».")
        if d < ini or h > fin:
            raise FiltrosInvalidos("El rango de fechas debe estar dentro del año y mes elegidos.")
        ini, fin = d, h
    return anio, mes, ini, fin


def crear_sincronizacion(db: Session, c: Contribuyente, usuario_id: int | None, tipo: str, anio: int | None,
                         mes: int | None, desde: date | None, hasta: date | None, *, disparador: str = "manual",
                         programacion_id: int | None = None, explicito: tuple[date, date] | None = None) -> Sincronizacion:
    if tipo not in TIPOS_SYNC:
        raise FiltrosInvalidos("Elija el tipo de documento a descargar.")
    if explicito is not None:               # sincronizaciones programadas: ventana calculada por el sistema
        ini, fin = explicito
        anio, mes = ini.year, None
    else:
        anio, mes, ini, fin = calcular_rango(anio, mes, desde, hasta)
    s = Sincronizacion(contribuyente_id=c.id, usuario_id=usuario_id, canal="portal", disparador=disparador,
                       tipo_documento=tipo, anio=anio, mes=mes, fecha_desde=ini, fecha_hasta=fin,
                       programacion_id=programacion_id, estado="en_cola")
    db.add(s)
    db.flush()
    auditoria.registrar(db, None, None, "sincronizacion.crear", "sincronizacion", s.id,
                        f"{TIPOS_SYNC[tipo]} {ini:%d/%m/%Y}–{fin:%d/%m/%Y} · {disparador}", usuario_id=usuario_id)
    return s


def crear_carga_xml(db: Session, c: Contribuyente, usuario_id: int, total: int) -> Sincronizacion:
    s = Sincronizacion(contribuyente_id=c.id, usuario_id=usuario_id, canal="xml_manual", disparador="manual",
                       tipo_documento=None, estado="en_cola", encontrados=total)
    db.add(s)
    db.flush()
    auditoria.registrar(db, None, None, "sincronizacion.crear", "sincronizacion", s.id,
                        f"Carga manual de {total} archivo(s) XML", usuario_id=usuario_id)
    return s


def crear_descarga_claves(db: Session, c: Contribuyente, usuario_id: int, total: int) -> Sincronizacion:
    s = Sincronizacion(contribuyente_id=c.id, usuario_id=usuario_id, canal="claves", disparador="manual",
                       tipo_documento=None, estado="en_cola", encontrados=total)
    db.add(s)
    db.flush()
    auditoria.registrar(db, None, None, "sincronizacion.crear", "sincronizacion", s.id,
                        f"Descarga por {total} clave(s) de acceso", usuario_id=usuario_id)
    return s


# ------------------------------------------------------------------ utilidades
def sanear(texto: str, secretos: list[str]) -> str:
    """Nunca dejar credenciales en mensajes, bitácora ni logs (RF-SEG-02)."""
    for s in secretos:
        if s and len(s) >= 3:
            texto = texto.replace(s, "***")
    return texto


def _linea_error(s: Sincronizacion, texto: str) -> None:
    lineas = s.detalle_errores.splitlines() if s.detalle_errores else []
    if len(lineas) < MAX_DETALLE_ERRORES:
        lineas.append(texto[:300])
        s.detalle_errores = "\n".join(lineas)


def _resumen(s: Sincronizacion) -> str:
    partes = [f"{s.descargados} nuevo(s)", f"{s.duplicados} duplicado(s) omitido(s)"]
    if s.errores:
        partes.append(f"{s.errores} con error")
    texto = ", ".join(partes) + "."
    lineas = detalle_como_lista(s)
    if lineas and not s.descargados and not s.duplicados and all(_AJENO in x for x in lineas):
        texto += (" Ninguno es de este contribuyente: elija (o cree) el que tenga la misma cédula o RUC de la cuenta "
                  "del SRI.")
    return texto


def _cerrar(db: Session, s: Sincronizacion, estado: str, mensaje: str, codigo: str | None = None) -> None:
    s.estado, s.mensaje, s.codigo_error, s.finalizado_en = estado, mensaje[:500], codigo, ahora()
    auditoria.registrar(db, None, None, "sincronizacion.finalizar", "sincronizacion", s.id,
                        f"{estado}{' (' + codigo + ')' if codigo else ''}: {_resumen(s)}", usuario_id=s.usuario_id)
    if s.programacion_id:
        p = db.get(ProgramacionSync, s.programacion_id)
        if p is not None:
            p.ultimo_estado, p.ultima_ejecucion = estado, ahora()
            if estado == "requiere_intervencion":    # no insistir cada día con credenciales malas o captcha
                p.activa, p.pausada_motivo = False, (mensaje[:190] or "Requiere intervención")
    db.commit()


# ------------------------------------------------------------------ ejecución contra el portal
def es_asistida(s: Sincronizacion) -> bool:
    """Manual con navegador visible, o programada cuando el .env pide ver el navegador (SRI_HEADLESS=false)."""
    return s.disparador == "asistido" or (
        s.disparador == "programada" and not settings.SRI_HEADLESS and settings.SRI_PORTAL == "real")


def ejecutar(sync_id: int, fabrica_portal=None, dormir=time.sleep) -> None:
    """Corre una sincronización en cola. Seguro para llamar desde un hilo; usa su propia sesión de base de datos."""
    with _LOCK_PORTAL, SessionLocal() as db:
        s = db.get(Sincronizacion, sync_id)
        if s is None or s.estado != "en_cola" or s.canal != "portal":
            return
        c = db.get(Contribuyente, s.contribuyente_id)
        s.estado, s.iniciado_en = "en_curso", ahora()
        db.commit()
        asistido = es_asistida(s)

        def avisar(texto: str) -> None:            # se ve en la bitácora mientras espera a la persona
            s.mensaje = f"Esperando su acción en la ventana del navegador: {texto}"[:500]
            db.commit()

        fabrica = fabrica_portal or (
            (lambda: portales.crear_portal(asistido=True, avisar=avisar)) if asistido else portales.crear_portal)
        try:
            _correr(db, s, c, fabrica, dormir)
        except Exception:                      # error de programación o de base: no dejar la bitácora «en curso»
            log.exception("Error inesperado en la sincronización %s", sync_id)
            db.rollback()
            s = db.get(Sincronizacion, sync_id)
            _cerrar(db, s, "fallida", "Error inesperado al sincronizar. Revise el registro del servidor.", "otro")


def _correr(db: Session, s: Sincronizacion, c: Contribuyente, fabrica, dormir) -> None:
    if c is None or c.eliminado_en is not None or not c.activo:
        return _cerrar(db, s, "fallida", "El contribuyente está inactivo o fue eliminado.", "sin_credenciales")
    try:
        usuario_sri, clave_sri = svc_contrib.leer_credenciales(c)
    except LookupError:
        if es_asistida(s):
            usuario_sri = clave_sri = ""          # la persona inicia sesión en la ventana: no se guarda nada
        else:
            return _cerrar(db, s, "requiere_intervencion", "El contribuyente no tiene credenciales del SRI guardadas "
                       "con consentimiento vigente. Regístrelas en Contribuyentes.", "sin_credenciales")
    except CifradoNoConfigurado as e:
        return _cerrar(db, s, "fallida", str(e), "cifrado")
    secretos = [usuario_sri, clave_sri]
    vistos: set[str] = set()                   # claves ya tratadas en esta ejecución (los reintentos no recuentan)
    maximo = max(1, settings.SRI_MAX_INTENTOS)
    for intento in range(1, maximo + 1):
        s.intentos = intento
        db.commit()
        try:
            with fabrica() as portal:
                portal.iniciar_sesion(usuario_sri, clave_sri)
                _procesar(db, s, c, portal, vistos)
            db.commit()
            return _cerrar(db, s, "completada_con_errores" if s.errores else "completada", _resumen(s))
        except ErrorPortal as e:
            db.commit()                         # conserva el avance ya guardado
            texto = sanear(str(e), secretos)
            if e.reintentable and intento < maximo:
                pausa = settings.SRI_REINTENTO_SEGUNDOS * (2 ** (intento - 1))
                s.mensaje = f"Intento {intento} de {maximo} fallido: {texto} Reintentando en {pausa:g} s…"[:500]
                db.commit()
                dormir(pausa)
                continue
            if e.reintentable:
                texto += f" Se agotaron los {maximo} intentos; vuelva a intentarlo más tarde."
            return _cerrar(db, s, "requiere_intervencion" if e.requiere_intervencion else "fallida",
                           f"{texto} {_resumen(s)}", e.codigo)
        except Exception as e:                 # p. ej. un fallo del adaptador: el mensaje se limpia de secretos
            db.rollback()
            s = db.get(Sincronizacion, s.id)
            log.error("Fallo no previsto del adaptador en la sincronización %s: %s", s.id, sanear(repr(e), secretos))
            return _cerrar(db, s, "fallida", "Error inesperado al hablar con el portal. "
                           + sanear(f"{type(e).__name__}", secretos), "otro")


def _procesar(db: Session, s: Sincronizacion, c: Contribuyente, portal, vistos: set[str]) -> None:
    pendientes = ilegibles = 0
    for comp in portal.buscar(s.tipo_documento, s.fecha_desde, s.fecha_hasta):
        if comp.clave_acceso in vistos:
            continue                            # ya tratado en un intento anterior de esta misma ejecución
        vistos.add(comp.clave_acceso)
        s.encontrados += 1
        if docs.claves_existentes(db, c.id, [comp.clave_acceso]):       # RF-SRI-06: no se descarga lo repetido
            s.duplicados += 1
        else:
            try:
                xml = comp.descargar_xml()
                ride = comp.descargar_ride()
            except ErrorPortal:
                vistos.discard(comp.clave_acceso)  # se volverá a intentar en el siguiente intento
                s.encontrados -= 1
                raise
            r = docs.importar_xml(db, c, xml, ride, usuario_id=s.usuario_id, via="portal", sincronizacion_id=s.id)
            db.commit()     # antes de volver a esperar al portal: SQLite admite un solo escritor a la vez
            if r.estado == "nuevo":
                s.descargados += 1
            elif r.estado == "duplicado":
                s.duplicados += 1
            else:
                s.errores += 1
                _linea_error(s, f"…{comp.clave_acceso[-12:]}: {r.mensaje}")
                ilegibles += _AJENO not in r.mensaje       # un contribuyente equivocado no es un cambio del portal
                if ilegibles >= 10 and s.descargados + s.duplicados == 0:
                    raise CambioPortal("Los comprobantes descargados no se pueden leer como XML del SRI "
                                       "(¿cambió el enlace de descarga del portal?). Revise «res_xml» en los selectores.")
        pendientes += 1
        if pendientes >= LOTE_COMMIT:
            db.commit()
            pendientes = 0
    db.commit()


# ------------------------------------------------------------------ carga manual de XML / ZIP (lote)
def expandir_archivos(entradas: list[tuple[str, bytes]]) -> tuple[list[tuple[str, bytes, bytes | None]], list[str]]:
    """Devuelve ([(nombre, xml, pdf|None)], avisos). Descomprime los .zip y empareja cada XML con el PDF del mismo nombre."""
    planos: list[tuple[str, bytes]] = []
    avisos: list[str] = []
    total = 0
    for nombre, datos in entradas:
        if nombre.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(datos)) as z:
                    infos = [i for i in z.infolist() if not i.is_dir()]
                    if len(infos) > MAX_ZIP_ENTRADAS:
                        avisos.append(f"{nombre}: demasiados archivos (máximo {MAX_ZIP_ENTRADAS}).")
                        continue
                    for i in infos:
                        total += i.file_size
                        if i.file_size > MAX_ARCHIVO or total > MAX_ZIP_TOTAL:
                            avisos.append(f"{nombre}/{i.filename}: supera el tamaño permitido; se omitió.")
                            continue
                        planos.append((i.filename.rsplit("/", 1)[-1], z.read(i)))
            except zipfile.BadZipFile:
                avisos.append(f"{nombre}: no es un ZIP válido.")
            except (RuntimeError, NotImplementedError, zlib.error, OSError, EOFError):
                avisos.append(f"{nombre}: no se pudo abrir (¿tiene contraseña o está dañado?).")
        else:
            planos.append((nombre, datos))
    pdfs = {re.sub(r"\.pdf$", "", n, flags=re.I).lower(): d for n, d in planos if n.lower().endswith(".pdf")}
    xmls = [(n, d) for n, d in planos if n.lower().endswith(".xml")]
    usados = set()
    salida = []
    for n, d in xmls:
        stem = re.sub(r"\.xml$", "", n, flags=re.I).lower()
        if stem in pdfs:
            usados.add(stem)
        salida.append((n, d, pdfs.get(stem)))
    otros = len(planos) - len(xmls) - len(pdfs)
    if otros:
        avisos.append(f"{otros} archivo(s) que no son XML ni PDF fueron ignorados.")
    sueltos = len(set(pdfs) - usados)
    if sueltos:
        avisos.append(f"{sueltos} PDF sin XML con el mismo nombre fueron ignorados.")
    return salida, avisos


def importar_lote(sync_id: int, items: list[tuple[str, bytes, bytes | None]], avisos: list[str] | None = None) -> None:
    """Procesa en segundo plano un lote de XML (500 o más) guardando el avance cada LOTE_COMMIT comprobantes."""
    with SessionLocal() as db:
        s = db.get(Sincronizacion, sync_id)
        if s is None or s.estado != "en_cola":
            return
        c = db.get(Contribuyente, s.contribuyente_id)
        s.estado, s.iniciado_en, s.encontrados, s.intentos = "en_curso", ahora(), len(items), 1
        for a in avisos or []:
            _linea_error(s, a)
        db.commit()
        try:
            for i, (nombre, xml, pdf) in enumerate(items, 1):
                r = docs.importar_xml(db, c, xml, pdf, usuario_id=s.usuario_id, via="xml_manual", sincronizacion_id=s.id)
                if r.estado == "nuevo":
                    s.descargados += 1
                elif r.estado == "duplicado":
                    s.duplicados += 1
                else:
                    s.errores += 1
                    _linea_error(s, f"{nombre}: {r.mensaje}")
                if i % LOTE_COMMIT == 0:
                    db.commit()
            db.commit()
            sin_xml = not items
            _cerrar(db, s, "fallida" if sin_xml else ("completada_con_errores" if s.errores else "completada"),
                    "No se recibió ningún archivo XML." if sin_xml else _resumen(s), "sin_archivos" if sin_xml else None)
        except CifradoNoConfigurado as e:
            db.rollback()
            _cerrar(db, db.get(Sincronizacion, sync_id), "fallida", str(e), "cifrado")
        except Exception:
            log.exception("Error inesperado en la carga de XML %s", sync_id)
            db.rollback()
            _cerrar(db, db.get(Sincronizacion, sync_id), "fallida", "Error inesperado al importar. Revise el registro del servidor.", "otro")


# ------------------------------------------------------------------ descarga por clave de acceso (servicio web)
def _consultar_con_reintentos(cliente, clave: str, dormir) -> bytes:
    maximo = max(1, settings.SRI_MAX_INTENTOS)
    for intento in range(1, maximo + 1):
        try:
            return servicio_web.descargar_xml(cliente, clave)
        except servicio_web.ServicioNoDisponible:
            if intento == maximo:
                raise
            dormir(settings.SRI_REINTENTO_SEGUNDOS * (2 ** (intento - 1)))


def importar_claves(sync_id: int, claves: list[str], dormir=time.sleep) -> None:
    """Baja del servicio oficial el XML de cada clave y lo importa. Solo lectura en el SRI y sin credenciales."""
    with _LOCK_SERVICIO, SessionLocal() as db:
        s = db.get(Sincronizacion, sync_id)
        if s is None or s.estado != "en_cola" or s.canal != "claves":
            return
        c = db.get(Contribuyente, s.contribuyente_id)
        s.estado, s.iniciado_en, s.encontrados, s.intentos = "en_curso", ahora(), len(claves), 1
        db.commit()
        try:
            ya = docs.claves_existentes(db, c.id, claves)          # RF-SRI-06: no se pide lo que ya se tiene
            consultas = 0
            with servicio_web.crear_cliente() as cliente:
                for i, clave in enumerate(claves, 1):
                    error = None
                    if clave in ya:
                        s.duplicados += 1
                    elif ca.validar(clave).codigo_tipo not in ca.CODIGOS_TIPO:
                        error = "tipo de comprobante no admitido (solo facturas, notas de crédito y retenciones)."
                    else:
                        if consultas:
                            dormir(settings.SRI_WS_PAUSA_SEGUNDOS)
                        consultas += 1
                        try:
                            xml = _consultar_con_reintentos(cliente, clave, dormir)
                        except servicio_web.ServicioNoDisponible as e:
                            db.commit()
                            return _cerrar(db, s, "fallida", f"{e} Vuelva a cargar el mismo reporte más tarde: lo ya "
                                           f"guardado no se duplica. {_resumen(s)}", "portal_no_disponible")
                        except servicio_web.ErrorServicio as e:
                            error = str(e)
                        else:
                            res = docs.importar_xml(db, c, xml, None, usuario_id=s.usuario_id, via="portal",
                                                    sincronizacion_id=s.id)
                            db.commit()     # no dejar la base tomada durante la espera de la siguiente clave
                            if res.estado == "nuevo":
                                s.descargados += 1
                            elif res.estado == "duplicado":
                                s.duplicados += 1
                            else:
                                error = res.mensaje
                    if error:
                        s.errores += 1
                        _linea_error(s, f"…{clave[-12:]}: {error}")
                    if i % LOTE_COMMIT == 0:
                        db.commit()
            db.commit()
            _cerrar(db, s, "completada_con_errores" if s.errores else "completada", _resumen(s))
        except CifradoNoConfigurado as e:
            db.rollback()
            _cerrar(db, db.get(Sincronizacion, sync_id), "fallida", str(e), "cifrado")
        except Exception:
            log.exception("Error inesperado en la descarga por claves %s", sync_id)
            db.rollback()
            _cerrar(db, db.get(Sincronizacion, sync_id), "fallida",
                    "Error inesperado al descargar. Revise el registro del servidor.", "otro")


def detalle_como_lista(s: Sincronizacion) -> list[str]:
    return s.detalle_errores.splitlines() if s.detalle_errores else []
