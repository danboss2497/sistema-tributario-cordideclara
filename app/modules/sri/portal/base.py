"""Contrato de un adaptador del portal. El resto del sistema solo conoce esto, no a Playwright."""
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from typing import Protocol


@dataclass
class ComprobanteRemoto:
    """Un comprobante listado por el portal. Los archivos se piden solo si hacen falta (no se descarga lo repetido).

    Es «perezoso»: descargar_xml/descargar_ride solo funcionan mientras se recorre la búsqueda (antes de pedir el
    siguiente comprobante), porque el portal los entrega desde la página que se está mostrando."""
    clave_acceso: str
    fecha: date | None
    descargar_xml: Callable[[], bytes]
    descargar_ride: Callable[[], bytes | None]   # None si el comprobante no tiene PDF


class PortalSRI(Protocol):
    def __enter__(self) -> "PortalSRI": ...
    def __exit__(self, *exc) -> None: ...

    def iniciar_sesion(self, usuario: str, clave: str) -> None:
        """Lanza CredencialesInvalidas, CaptchaRequerido, CambioPortal o PortalNoDisponible."""

    def buscar(self, tipo: str, desde: date, hasta: date) -> Iterator[ComprobanteRemoto]:
        """tipo: compras | retenciones | notas_credito. Recorre todas las páginas del rango de fechas de emisión."""
