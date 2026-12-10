"""RF-IA-08: tokens y costo ESTIMADO por usuario y mes, con límites que se comprueban ANTES de cada llamada."""
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.ia import ConsumoIA
from app.models.usuario import Usuario, ahora

MILLON = Decimal(1_000_000)


def periodo_actual() -> str:
    return ahora().strftime("%Y-%m")  # UTC


def _par(entrada: str, salida: str) -> tuple[Decimal, Decimal] | None:
    try:
        e, s = Decimal(entrada.strip()), Decimal(salida.strip())
    except InvalidOperation:
        return None
    return (e, s) if e.is_finite() and s.is_finite() and e >= 0 and s >= 0 else None


def precios(modelo: str) -> tuple[Decimal, Decimal, bool]:
    """(USD por millón de entrada, de salida, ¿está configurado?). Sin precio: valores altos, por prudencia."""
    for trozo in settings.IA_PRECIOS.split(","):
        campos = trozo.split(":")
        if len(campos) == 3 and campos[0].strip() == modelo:
            par = _par(campos[1], campos[2])
            if par:
                return (*par, True)
    campos = settings.IA_PRECIO_DESCONOCIDO.split(":")
    par = _par(*campos) if len(campos) == 2 else None
    return (*(par or (Decimal(5), Decimal(15))), False)


def costo(modelo: str, tokens_entrada: int, tokens_salida: int) -> Decimal:
    pe, ps, _ = precios(modelo)
    return ((pe * tokens_entrada + ps * tokens_salida) / MILLON).quantize(Decimal("0.00000001"))


def registrar(db: Session, usuario_id: int, documento_id: int | None, modelo: str, tokens_entrada: int,
              tokens_salida: int, resultado: str = "ok") -> None:
    db.add(ConsumoIA(usuario_id=usuario_id, documento_id=documento_id, periodo=periodo_actual(), modelo=modelo,
                     tokens_entrada=tokens_entrada, tokens_salida=tokens_salida,
                     costo_usd=costo(modelo, tokens_entrada, tokens_salida), resultado=resultado))


def gastado(db: Session, usuario_id: int | None = None, periodo: str | None = None) -> Decimal:
    q = select(func.sum(ConsumoIA.costo_usd)).where(ConsumoIA.periodo == (periodo or periodo_actual()))
    if usuario_id is not None:
        q = q.where(ConsumoIA.usuario_id == usuario_id)
    return Decimal(str(db.scalar(q) or 0))


def motivo_de_bloqueo(db: Session, usuario_id: int, tokens_entrada_max: int, tokens_salida_max: int) -> str | None:
    """Si la próxima llamada, en el peor caso, pasaría de un límite, devuelve el mensaje; si no, None."""
    peor = costo(settings.OPENAI_MODEL, tokens_entrada_max, tokens_salida_max)
    if gastado(db, usuario_id) + peor > Decimal(str(settings.IA_LIMITE_MENSUAL_USD)):
        return (f"Se alcanzó su límite mensual de consumo de IA (US$ {settings.IA_LIMITE_MENSUAL_USD:.2f}, estimado). "
                "El documento queda en cola: podrá clasificarlo el próximo mes, si el administrador sube el límite, "
                "o asignar la categoría a mano.")
    if gastado(db) + peor > Decimal(str(settings.IA_LIMITE_GLOBAL_MENSUAL_USD)):
        return (f"Se alcanzó el límite mensual de IA de todo el sistema (US$ {settings.IA_LIMITE_GLOBAL_MENSUAL_USD:.2f}, "
                "estimado). El documento queda en cola; puede asignar la categoría a mano.")
    return None


def resumen(db: Session, usuario: Usuario | None) -> list:
    """Filas (periodo, usuario_id, modelo, llamadas, entrada, salida, costo). usuario=None: todos."""
    q = select(ConsumoIA.periodo, ConsumoIA.usuario_id, ConsumoIA.modelo, func.count(),
               func.sum(ConsumoIA.tokens_entrada), func.sum(ConsumoIA.tokens_salida), func.sum(ConsumoIA.costo_usd))
    if usuario is not None:
        q = q.where(ConsumoIA.usuario_id == usuario.id)
    q = q.group_by(ConsumoIA.periodo, ConsumoIA.usuario_id, ConsumoIA.modelo)
    return list(db.execute(q.order_by(ConsumoIA.periodo.desc(), ConsumoIA.usuario_id).limit(200)))
