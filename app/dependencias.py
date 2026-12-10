"""Puertos (contratos) y proveedores inyectables con `Depends`.

Cada servicio externo o difícil de controlar en una prueba tiene un punto de reemplazo:

| Puerto            | Implementación real                         | Cómo se reemplaza en las pruebas                          |
|-------------------|---------------------------------------------|-----------------------------------------------------------|
| Reloj             | `RelojSistema` (hora local del servidor)    | `app.dependency_overrides[reloj] = lambda: RelojFijo(...)` |
| Exportador        | `app.modules.reportes.exportar.exportar`    | `app.dependency_overrides[exportador] = lambda: falso`     |
| Portal del SRI    | `app.modules.sri.portal.crear_portal()`     | `SRI_PORTAL=simulado` o `monkeypatch` de `crear_portal`    |
| Cliente de IA     | `app.modules.ia.cliente` (httpx)            | `cliente.TRANSPORTE = httpx.MockTransport(...)`            |
| Visión (OCR)      | `app.modules.ocr.vision` (httpx)            | mismo transporte simulado; sin clave nunca sale a la red   |

Las rutas reciben los puertos por parámetro (`Depends`), así que una prueba cambia el comportamiento sin tocar el
código de producción ni la red. Ver `tests/test_dependencias.py`.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Protocol

from app.modules.reportes import exportar as _exportar
from app.modules.reportes.modelo import Reporte


class Reloj(Protocol):
    def ahora(self) -> datetime: ...

    def hoy(self) -> date: ...


class RelojSistema:
    def ahora(self) -> datetime:
        return datetime.now()

    def hoy(self) -> date:
        return date.today()


class RelojFijo:
    """Para pruebas: siempre devuelve el mismo instante."""

    def __init__(self, instante: datetime):
        self.instante = instante

    def ahora(self) -> datetime:
        return self.instante

    def hoy(self) -> date:
        return self.instante.date()


class Exportador(Protocol):
    def __call__(self, reporte: Reporte, formato: str) -> bytes: ...


_RELOJ = RelojSistema()


def reloj() -> Reloj:
    return _RELOJ


def exportador() -> Exportador:
    return _exportar.exportar
