"""Panel (RF-REP-06) y la página de «Acceso denegado». Las demás pantallas tienen sus propios routers."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.menu import contexto
from app.models.contribuyente import Contribuyente
from app.models.documento import ORIGENES, Documento
from app.models.escaneo import Escaneo
from app.models.ia import ColaIA
from app.models.usuario import Usuario
from app.modules.documentos import totales
from app.modules.ia import consumo
from app.modules.reportes import consultas, panel as graficos_panel
from app.modules.reportes.modelo import Filtros
from app.modules.usuarios import contribuyentes as svc_contrib
from app.security import roles
from app.security.sesion import AccesoDenegado, usuario_actual
from app.templating import templates

router = APIRouter()


def respuesta_denegada(request: Request):
    from fastapi.responses import RedirectResponse
    usuario = getattr(request.state, "usuario", None)
    if usuario is None:
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(request, "pantallas/acceso_denegado.html",
                                      contexto(request, usuario, "", "Acceso denegado"), status_code=403)


@router.get("/panel", include_in_schema=False)
def panel(request: Request, origen: str = "", contribuyente: str = "", anio: str = "",
          usuario: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    """Gráficos del gasto (RF-REP-06), estado de la clasificación (RF-IA), gasto por categoría (RF-DOC-05) y ventas y
    retenciones registradas (RF-REG). El origen y el contribuyente filtran todo; el año, los gráficos."""
    if not roles.puede_ver_pantalla(usuario.rol, "/panel"):
        raise AccesoDenegado()
    ids = svc_contrib.visibles(db, usuario).with_only_columns(Contribuyente.id)
    propios = (*Documento.vigentes(), Documento.contribuyente_id.in_(ids))

    def contar(*condiciones) -> int:
        return db.scalar(select(func.count()).select_from(Documento).where(*propios, *condiciones)) or 0

    en_error = db.scalar(select(func.count()).select_from(ColaIA).join(Documento, ColaIA.documento_id == Documento.id)
                         .where(*propios, ColaIA.estado == "error")) or 0
    origen = origen if origen in ORIGENES else ""
    # Un contribuyente que el usuario no puede ver simplemente no filtra (nunca se muestran datos ajenos).
    f = (consultas.leer_filtros(db, usuario, contribuyente, anio, "", origen)
         or consultas.leer_filtros(db, usuario, "", anio, "", origen))
    if f.anio is None:
        f = Filtros(f.contribuyente_id, consultas.anio_por_defecto(db, usuario), None, f.origen)
    cid = f.contribuyente_id
    gasto, notas_sueltas = totales.gasto_por_categoria(db, usuario, origen, cid)   # RF-DOC-05 / RN-03
    ventas, ventas_sueltas = totales.ventas_registradas(db, usuario, origen, cid)
    anios = sorted({*consultas.anios_con_datos(db, usuario), f.anio}, reverse=True)
    escaneos_por_revisar = db.scalar(select(func.count()).select_from(Escaneo).where(
        Escaneo.contribuyente_id.in_(ids), Escaneo.estado == "por_revisar", Escaneo.eliminado_en.is_(None))) or 0
    ctx = contexto(request, usuario, "/panel", "Panel", escaneos_por_revisar=escaneos_por_revisar, gasto=gasto,
                   notas_sueltas=notas_sueltas, graficos=graficos_panel.datos(db, usuario, f), anios=anios,
                   contribuyente_id=cid, contribuyentes=svc_contrib.listar(db, usuario),
                   ventas=ventas, ventas_sueltas=ventas_sueltas, origen=origen, origenes=ORIGENES,
                   retenciones=totales.retenciones_de_compra(db, usuario, origen, cid),
                   por_clasificar=contar(Documento.estado == "pendiente_clasificacion", Documento.operacion == "compra",
                                         Documento.tipo.in_(("factura", "nota_credito"))),
                   por_revisar=contar(Documento.estado == "requiere_revision"), en_error=en_error,
                   gasto_ia=consumo.gastado(db, usuario.id), limite_ia=settings.IA_LIMITE_MENSUAL_USD)
    return templates.TemplateResponse(request, "pantallas/panel.html", ctx)
