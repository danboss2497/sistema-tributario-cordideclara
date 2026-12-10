"""Importación de Excel en dos pasos: revisar (vista previa) y confirmar.

La vista previa hace la importación completa y la deshace (rollback): así aplica EXACTAMENTE las mismas reglas,
incluidas las que dependen de otras filas (duplicados, suma de notas de crédito). Al confirmar solo se importan los
comprobantes que se mostraron como válidos y que lo sigan siendo. El archivo espera cifrado y caduca.
"""
import secrets
from dataclasses import dataclass, field
from datetime import timedelta

from fastapi import Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.contribuyente import Contribuyente
from app.models.documento import Documento, ImportacionExcel
from app.models.usuario import Usuario, ahora
from app.modules.registro import excel, servicio
from app.modules.registro.formularios import DatosInvalidos, invalido, lineas_con_datos
from app.security import auditoria
from app.security.cifrado import cifrar_bytes, descifrar_bytes

CADUCIDAD = timedelta(hours=1)


class ImportacionNoDisponible(ValueError):
    pass


@dataclass
class Revision:
    """Resultado de un comprobante (una o varias filas)."""
    numero: str
    filas: list[int]
    total: str = ""
    errores: list[tuple[int, str, str]] = field(default_factory=list)   # (fila, columna, motivo)

    @property
    def valido(self) -> bool:
        return not self.errores


@dataclass
class Informe:
    token: str
    tipo: str
    contribuyente_id: int
    resultados: list[Revision]

    @property
    def validos(self) -> list[Revision]:
        return [r for r in self.resultados if r.valido]

    @property
    def rechazados(self) -> list[Revision]:
        return [r for r in self.resultados if not r.valido]


def _factura_modificada(db: Session, c: Contribuyente, grupo: excel.Grupo) -> Documento | None:
    numero = str(grupo.cabecera.get("numero_factura_modificada") or "").strip()
    if not numero:
        raise invalido("factura", "Indique la factura que modifica la nota de crédito.")
    facturas = servicio.ventas_con_numero(db, c.id, numero)
    if not facturas:
        raise invalido("factura", f"No hay una factura de venta vigente con el número {numero[:17]}.")
    if len(facturas) > 1:
        raise invalido("factura", f"Hay varias facturas con el número {numero[:17]}: ingrese esa nota a mano.")
    return facturas[0]


def _crear_grupo(db: Session, usuario: Usuario, c: Contribuyente, tipo: str, grupo: excel.Grupo,
                 request: Request | None) -> Documento:
    datos = servicio.leer_datos(db, tipo, grupo.cabecera, lineas_con_datos(grupo.lineas))
    factura = _factura_modificada(db, c, grupo) if tipo == "nota_credito" else None
    return servicio.crear(db, usuario, c, datos, via="excel", factura=factura, request=request)


def _errores_de(tipo: str, grupo: excel.Grupo, error: DatosInvalidos) -> list[tuple[int, str, str]]:
    # La línea N del comprobante es la N-ésima fila que trae detalle (las filas sin detalle no cuentan).
    con_detalle = [fila for fila, linea in zip(grupo.filas, grupo.lineas) if lineas_con_datos([linea])]
    salida = []
    for e in error.errores:
        # Sin línea concreta, el error es del comprobante: se señala su primera fila.
        fila = con_detalle[e.linea] if e.linea is not None and e.linea < len(con_detalle) else grupo.filas[0]
        salida.append((fila, excel.columna_de(tipo, e.campo), e.mensaje))
    return salida


def _procesar(db: Session, usuario: Usuario, c: Contribuyente, tipo: str, grupos: list[excel.Grupo],
              solo_filas: set[int] | None = None, request: Request | None = None,
              motivos: dict[int, list] | None = None) -> list[Revision]:
    """Crea lo válido (sin commit) e informa lo rechazado. `solo_filas` limita a lo que se mostró como válido;
    `motivos` son los errores de la revisión para lo que queda fuera (por primera fila del comprobante)."""
    resultados = []
    for grupo in grupos:
        r = Revision(grupo.numero or "(sin número)", grupo.filas)
        resultados.append(r)
        if solo_filas is not None and grupo.filas[0] not in solo_filas:
            r.errores = (motivos or {}).get(grupo.filas[0]) or [
                (grupo.filas[0], "-", "No era válido en la vista previa: no se importó.")]
        elif grupo.conflictos:
            r.errores = [(fila, excel.columna_de(tipo, campo), "No coincide con la primera fila del mismo comprobante.")
                         for fila, campo in grupo.conflictos]
        else:
            try:
                r.total = f"{_crear_grupo(db, usuario, c, tipo, grupo, request).total:.2f}"
            except DatosInvalidos as e:
                r.errores = _errores_de(tipo, grupo, e)
    return resultados


def _purgar(db: Session) -> None:
    db.execute(delete(ImportacionExcel).where(ImportacionExcel.creado_en < ahora() - CADUCIDAD))


def _ensayar(db: Session, usuario: Usuario, c: Contribuyente, tipo: str,
             grupos: list[excel.Grupo]) -> list[Revision]:
    """Importación de prueba: aplica todas las reglas y la deshace."""
    resultados = _procesar(db, usuario, c, tipo, grupos)
    db.rollback()
    db.refresh(usuario)
    db.refresh(c)
    return resultados


def revisar(db: Session, usuario: Usuario, c: Contribuyente, tipo: str, nombre: str, contenido: bytes) -> Informe:
    """Paso 1. Ensaya la importación y guarda el archivo (cifrado) para confirmar. Hace commit."""
    grupos = excel.agrupar(tipo, excel.leer(tipo, nombre, contenido))
    cifrado = cifrar_bytes(contenido)           # falla aquí, antes de tocar la base, si no hay clave de cifrado
    resultados = _ensayar(db, usuario, c, tipo, grupos)
    informe = Informe(secrets.token_urlsafe(32), tipo, c.id, resultados)
    _purgar(db)
    if informe.validos:
        db.add(ImportacionExcel(token=informe.token, usuario_id=usuario.id, contribuyente_id=c.id, tipo=tipo,
                                contenido_cifrado=cifrado,
                                filas_validas=",".join(str(r.filas[0]) for r in informe.validos)))
    db.commit()
    return informe


def pendiente(db: Session, usuario: Usuario, token: str) -> ImportacionExcel:
    """La importación en espera de ESTE usuario (la de otro no existe para él)."""
    p = db.scalar(select(ImportacionExcel).where(ImportacionExcel.token == token,
                                                 ImportacionExcel.usuario_id == usuario.id,
                                                 ImportacionExcel.creado_en >= ahora() - CADUCIDAD))
    if p is None:
        raise ImportacionNoDisponible("La importación ya se confirmó o caducó: vuelva a subir el archivo.")
    return p


def confirmar(db: Session, usuario: Usuario, c: Contribuyente, p: ImportacionExcel,
              request: Request | None = None) -> Informe:
    """Paso 2. Cada importación se confirma una sola vez. Hace commit."""
    tipo, token = p.tipo, p.token
    contenido = descifrar_bytes(p.contenido_cifrado)
    filas_validas = {int(x) for x in p.filas_validas.split(",") if x}
    grupos = excel.agrupar(tipo, excel.leer(tipo, "importacion.xlsx", contenido))
    motivos = {r.filas[0]: r.errores for r in _ensayar(db, usuario, c, tipo, grupos)}
    # Se reclama antes de importar: dos clics seguidos no importan dos veces.
    if db.execute(delete(ImportacionExcel).where(ImportacionExcel.id == p.id)).rowcount != 1:
        raise ImportacionNoDisponible("La importación ya se confirmó.")
    informe = Informe(token, tipo, c.id,
                      _procesar(db, usuario, c, tipo, grupos, filas_validas, request, motivos))
    auditoria.registrar(db, request, usuario, "registro.importar_excel", "contribuyente", c.id,
                        f"{tipo}: {len(informe.validos)} creado(s), {len(informe.rechazados)} rechazado(s)")
    db.commit()
    return informe
