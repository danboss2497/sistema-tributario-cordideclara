"""Topes de gasto de la visión: por lote, por día (todo el sistema) y los mensuales de la Fase 3 (RF-IA-08).

Cada intento de llamada queda en el consumo de IA (resultado que empieza por «ocr»). Se comprueba ANTES de llamar.
Los costos son estimaciones.
"""
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.escaneo import Escaneo
from app.models.ia import ConsumoIA
from app.models.usuario import ahora
from app.modules.ia import consumo
from app.modules.ia.servicio import LimiteAlcanzado


def consumo_del_dia(db: Session) -> tuple[int, Decimal]:
    inicio = ahora().replace(hour=0, minute=0, second=0, microsecond=0)       # día UTC, como el mes del consumo
    llamadas, costo = db.execute(select(func.count(), func.sum(ConsumoIA.costo_usd)).where(
        ConsumoIA.resultado.like("ocr%"), ConsumoIA.creado_en >= inicio)).one()
    return llamadas, Decimal(str(costo or 0))


def consumo_del_lote(db: Session, lote: str) -> tuple[int, Decimal]:
    llamadas, costo = db.execute(select(func.sum(Escaneo.llamadas_ia), func.sum(Escaneo.costo_ia_usd))
                                 .where(Escaneo.lote == lote)).one()
    return int(llamadas or 0), Decimal(str(costo or 0))


class Gasto:
    """Lleva la cuenta de las llamadas de UN escaneo. Hace commit: lo gastado no se pierde si algo falla después."""

    def __init__(self, db: Session, usuario_id: int, escaneo: Escaneo):
        self.db, self.usuario_id, self.escaneo = db, usuario_id, escaneo

    def exigir(self, tokens_entrada: int) -> None:
        """Lanza LimiteAlcanzado si la próxima llamada, en el peor caso, pasaría de un tope."""
        salida = settings.OCR_MAX_SALIDA_TOKENS
        peor = consumo.costo(settings.OPENAI_MODEL, tokens_entrada, salida)
        dia_llamadas, dia_costo = consumo_del_dia(self.db)
        lote_llamadas, lote_costo = consumo_del_lote(self.db, self.escaneo.lote)
        topes = (
            (lote_llamadas + 1 > settings.OCR_MAX_LLAMADAS_LOTE,
             f"máximo {settings.OCR_MAX_LLAMADAS_LOTE} llamadas por lote"),
            (lote_costo + peor > Decimal(str(settings.OCR_LIMITE_LOTE_USD)),
             f"US$ {settings.OCR_LIMITE_LOTE_USD:.3f} estimados por lote"),
            (dia_llamadas + 1 > settings.OCR_MAX_LLAMADAS_DIA, f"máximo {settings.OCR_MAX_LLAMADAS_DIA} llamadas al día"),
            (dia_costo + peor > Decimal(str(settings.OCR_LIMITE_DIARIO_USD)),
             f"US$ {settings.OCR_LIMITE_DIARIO_USD:.3f} estimados al día"),
        )
        alcanzado = next((texto for pasa, texto in topes if pasa), None)
        if alcanzado:
            raise LimiteAlcanzado(f"No se llamó a la IA: tope de gasto del OCR alcanzado ({alcanzado}).")
        if consumo.motivo_de_bloqueo(self.db, self.usuario_id, tokens_entrada, salida):
            raise LimiteAlcanzado("No se llamó a la IA: se alcanzó el límite mensual de consumo (estimado).")
        self.db.commit()                       # sin transacción abierta mientras se espera a la API

    def anotar(self, tokens_entrada: int, tokens_salida: int, resultado: str) -> None:
        consumo.registrar(self.db, self.usuario_id, None, settings.OPENAI_MODEL, tokens_entrada, tokens_salida,
                          resultado)
        self.escaneo.llamadas_ia = (self.escaneo.llamadas_ia or 0) + 1
        self.escaneo.costo_ia_usd = Decimal(str(self.escaneo.costo_ia_usd or 0)) + consumo.costo(
            settings.OPENAI_MODEL, tokens_entrada, tokens_salida)
        self.db.commit()
