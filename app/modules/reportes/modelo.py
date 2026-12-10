"""Un reporte es una lista de secciones (tablas). La pantalla y las tres exportaciones leen lo mismo."""
from dataclasses import dataclass, field
from datetime import date, datetime

MESES = ("Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre",
         "Noviembre", "Diciembre")


@dataclass(frozen=True)
class Filtros:
    contribuyente_id: int | None = None
    anio: int | None = None          # None = todos los años
    mes: int | None = None           # solo con año
    origen: str = ""

    def en_periodo(self, anio: int, mes: int) -> bool:
        return (self.anio is None or anio == self.anio) and (self.mes is None or mes == self.mes)

    def fecha_en_periodo(self, fecha: date) -> bool:
        return self.en_periodo(fecha.year, fecha.month)

    @property
    def periodo(self) -> str:
        if self.anio is None:
            return "Todos los años"
        return f"{MESES[self.mes - 1]} {self.anio}" if self.mes else f"Año {self.anio}"


@dataclass
class Seccion:
    titulo: str
    columnas: list[tuple[str, str]]                       # (encabezado, texto | dinero | entero | porcentaje)
    filas: list[list] = field(default_factory=list)
    total: list | None = None                             # fila final; None en las celdas que no se suman
    vacio: str = "No hay datos con estos filtros."
    enlaces: list[str] = field(default_factory=list)      # solo pantalla: a dónde lleva cada fila


@dataclass
class Reporte:
    clave: str
    titulo: str
    subtitulo: str                                        # filtros aplicados
    secciones: list[Seccion] = field(default_factory=list)
    notas: list[str] = field(default_factory=list)
    generado: datetime | None = None                      # lo fija la ruta con el reloj inyectado
