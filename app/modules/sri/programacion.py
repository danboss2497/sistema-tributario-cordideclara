"""RF-SRI-08: sincronización periódica (diaria, semanal o mensual). Las horas son las del servidor (hora local).

Cada ejecución programada descarga los comprobantes desde el día 1 del mes anterior hasta hoy: así se recogen los
que el SRI publica con retraso. Lo ya descargado se omite por su clave de acceso, de modo que repetir no duplica.
"""
import re
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.contribuyente import Contribuyente
from app.models.documento import FRECUENCIAS, TIPOS_SYNC, ProgramacionSync
from app.modules.sri import sincronizacion as sync
from app.security import auditoria

PERIODICAS = ("diaria", "semanal", "mensual")
_HORA = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")


class ProgramacionInvalida(ValueError):
    pass


def validar_hora(texto: str | None) -> str:
    texto = (texto or "02:00").strip()
    if not _HORA.fullmatch(texto):
        raise ProgramacionInvalida("La hora debe tener el formato HH:MM (por ejemplo 02:00).")
    return texto


def calcular_proxima(frecuencia: str, hora: str, dia_semana: int | None, dia_mes: int | None,
                     despues_de: datetime) -> datetime:
    """Próxima ejecución ESTRICTAMENTE posterior a `despues_de`."""
    h, m = (int(x) for x in hora.split(":"))
    hoy = despues_de.replace(hour=h, minute=m, second=0, microsecond=0)
    if frecuencia == "diaria":
        return hoy if hoy > despues_de else hoy + timedelta(days=1)
    if frecuencia == "semanal":
        dias = ((dia_semana if dia_semana is not None else 0) - hoy.weekday()) % 7
        cand = hoy + timedelta(days=dias)
        return cand if cand > despues_de else cand + timedelta(days=7)
    if frecuencia == "mensual":
        dia = min(max(dia_mes or 1, 1), 28)
        cand = hoy.replace(day=dia)
        if cand > despues_de:
            return cand
        mes_sig = (cand.replace(day=1) + timedelta(days=32)).replace(day=dia)
        return mes_sig
    raise ProgramacionInvalida("Frecuencia no válida.")


def ventana(hoy: date) -> tuple[date, date]:
    primero_mes = hoy.replace(day=1)
    return (primero_mes - timedelta(days=1)).replace(day=1), hoy


def crear(db: Session, c: Contribuyente, usuario_id: int, tipo: str, frecuencia: str, hora: str | None,
          ahora_local: datetime | None = None) -> ProgramacionSync:
    ahora_local = ahora_local or datetime.now()
    if frecuencia not in PERIODICAS:
        raise ProgramacionInvalida(f"Elija una frecuencia: {', '.join(FRECUENCIAS[f] for f in PERIODICAS)}.")
    if tipo not in TIPOS_SYNC:
        raise ProgramacionInvalida("Elija el tipo de documento.")
    hora = validar_hora(hora)
    existente = db.scalar(select(ProgramacionSync).where(
        ProgramacionSync.contribuyente_id == c.id, ProgramacionSync.tipo_documento == tipo,
        ProgramacionSync.activa.is_(True)))
    if existente is not None:
        raise ProgramacionInvalida("Ya existe una programación activa para este contribuyente y tipo de documento. "
                                   "Elimínela o modifíquela antes de crear otra.")
    p = ProgramacionSync(contribuyente_id=c.id, usuario_id=usuario_id, tipo_documento=tipo, frecuencia=frecuencia,
                         hora=hora, dia_semana=ahora_local.weekday(), dia_mes=min(ahora_local.day, 28), activa=True)
    p.proxima_ejecucion = calcular_proxima(frecuencia, hora, p.dia_semana, p.dia_mes, ahora_local)
    db.add(p)
    db.flush()
    auditoria.registrar(db, None, None, "programacion_sri.crear", "programacion_sri", p.id,
                        f"{TIPOS_SYNC[tipo]} · {FRECUENCIAS[frecuencia]} a las {hora}", usuario_id=usuario_id)
    return p


def ejecutar_vencidas(db: Session, ahora_local: datetime | None = None) -> list[int]:
    """Crea (en cola) las sincronizaciones de las programaciones vencidas y fija su próxima fecha.
    Si el servidor estuvo apagado, se ejecuta UNA vez (no una por cada periodo perdido). Devuelve los ids a encolar."""
    ahora_local = ahora_local or datetime.now()
    ids = []
    vencidas = db.scalars(select(ProgramacionSync).where(ProgramacionSync.activa.is_(True),
                                                         ProgramacionSync.proxima_ejecucion <= ahora_local))
    for p in list(vencidas):
        c = db.get(Contribuyente, p.contribuyente_id)
        if c is None or c.eliminado_en is not None or not c.activo:
            p.activa, p.pausada_motivo = False, "El contribuyente está inactivo o fue eliminado."
            continue
        s = sync.crear_sincronizacion(db, c, p.usuario_id, p.tipo_documento, None, None, None, None,
                                      disparador="programada", programacion_id=p.id,
                                      explicito=ventana(ahora_local.date()))
        p.proxima_ejecucion = calcular_proxima(p.frecuencia, p.hora, p.dia_semana, p.dia_mes, ahora_local)
        ids.append(s.id)
    db.commit()
    return ids
