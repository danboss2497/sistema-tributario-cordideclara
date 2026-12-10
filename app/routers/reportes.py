"""Pantalla «Reportes» (RF-REP): ver y exportar. Solo consulta (también para el rol contribuyente); no usa la IA."""
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencias import Exportador, Reloj, exportador, reloj
from app.menu import contexto
from app.models.documento import ORIGENES
from app.models.usuario import Usuario
from app.modules.reportes import consultas, exportar
from app.modules.reportes.modelo import MESES, Filtros
from app.modules.usuarios import contribuyentes as svc_contrib
from app.security import auditoria, roles
from app.security.sesion import AccesoDenegado, usuario_actual
from app.templating import templates

router = APIRouter(prefix="/reportes")
RUTA = "/reportes"


def _preparar(db: Session, usuario: Usuario, tipo: str, contribuyente: str, anio: str, mes: str,
              origen: str) -> tuple[str, Filtros]:
    if not roles.puede_ver_pantalla(usuario.rol, RUTA):
        raise AccesoDenegado()
    f = consultas.leer_filtros(db, usuario, contribuyente, anio, mes, origen)
    if f is None:
        raise HTTPException(status_code=404, detail="Contribuyente no encontrado.")
    tipo = tipo if tipo in consultas.TIPOS_REPORTE else "gastos"
    if tipo == "referencia" and f.anio is None:      # los valores de referencia son anuales
        f = Filtros(f.contribuyente_id, consultas.anio_por_defecto(db, usuario), None, f.origen)
    return tipo, f


def _parametros(tipo: str, f: Filtros) -> str:
    """Los filtros ya validados, para los enlaces de exportación."""
    return urlencode({"tipo": tipo, "contribuyente": f.contribuyente_id or "", "anio": f.anio or "todos",
                      "mes": f.mes or "", "origen": f.origen})


@router.get("")
def pantalla(request: Request, tipo: str = "gastos", contribuyente: str = "", anio: str = "", mes: str = "",
             origen: str = "", usuario: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    tipo, f = _preparar(db, usuario, tipo, contribuyente, anio, mes, origen)
    anios = consultas.anios_con_datos(db, usuario)
    if f.anio and f.anio not in anios:
        anios = sorted([*anios, f.anio], reverse=True)
    ctx = contexto(request, usuario, RUTA, "Reportes", reporte=consultas.generar(db, usuario, tipo, f), tipo=tipo,
                   tipos_reporte=consultas.TIPOS_REPORTE, f=f, anios=anios, meses=MESES, origenes=ORIGENES,
                   contribuyentes=svc_contrib.listar(db, usuario), parametros=_parametros(tipo, f))
    return templates.TemplateResponse(request, "pantallas/reportes.html", ctx)


@router.get("/exportar/{formato}")
def descargar(formato: str, request: Request, tipo: str = "gastos", contribuyente: str = "", anio: str = "",
              mes: str = "", origen: str = "", usuario: Usuario = Depends(usuario_actual),
              db: Session = Depends(get_db), exportar_a: Exportador = Depends(exportador),
              hora: Reloj = Depends(reloj)):
    """RF-REP-05. El nombre del archivo se arma solo con valores ya validados."""
    if formato not in exportar.FORMATOS:
        raise HTTPException(status_code=404, detail="Formato no disponible (use xlsx, csv o pdf).")
    tipo, f = _preparar(db, usuario, tipo, contribuyente, anio, mes, origen)
    reporte = consultas.generar(db, usuario, tipo, f)
    reporte.generado = hora.ahora()
    contenido = exportar_a(reporte, formato)
    periodo = "todos" if f.anio is None else f"{f.anio}-{f.mes:02d}" if f.mes else str(f.anio)
    auditoria.registrar(db, request, usuario, "reporte.exportar", "reporte", f.contribuyente_id,
                        f"{consultas.TIPOS_REPORTE[tipo]} · {periodo} · {formato}")
    db.commit()
    return Response(contenido, media_type=exportar.FORMATOS[formato], headers={
        "Content-Disposition": f'attachment; filename="reporte_{tipo}_{periodo}.{formato}"',
        "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})
