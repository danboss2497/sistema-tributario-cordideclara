"""RF-SEG-06: exportar o eliminar los datos y credenciales de un titular (contribuyente)."""
from datetime import datetime

from sqlalchemy.orm import Session

from app.models.contribuyente import Contribuyente
from app.models.usuario import ahora
from app.modules.documentos import servicio as docs
from app.modules.ocr import servicio as ocr
from app.modules.usuarios import contribuyentes as svc

ELIMINADO = "ELIMINADO"
NOMBRE_ELIMINADO = "[Datos eliminados a solicitud del titular]"


def _fecha(v: datetime | None) -> str | None:
    return v.isoformat(timespec="seconds") + "Z" if v else None


def exportar(c: Contribuyente, db: Session | None = None) -> dict:
    """Datos del titular en un diccionario JSON. NO incluye el valor de usuario/clave del SRI:
    solo indica si hay credenciales guardadas (los secretos nunca se muestran ni se descargan)."""
    return {
        "generado_en": _fecha(ahora()),
        "contribuyente": {
            "identificacion": c.identificacion, "nombre": c.nombre,
            "tipo": svc.TIPOS.get(c.tipo, c.tipo), "correo_titular": c.correo_titular,
            "activo": c.activo, "creado_en": _fecha(c.creado_en), "actualizado_en": _fecha(c.actualizado_en),
        },
        "credenciales_sri": {
            "guardadas": c.credencial is not None,
            "actualizadas_en": _fecha(c.credencial.actualizado_en) if c.credencial else None,
            "nota": "El usuario y la clave se conservan cifrados y no se incluyen en esta exportación.",
        },
        "consentimientos": [
            {"version_texto": x.version_texto, "aceptado_en": _fecha(x.aceptado_en), "revocado_en": _fecha(x.revocado_en)}
            for x in c.consentimientos
        ],
        **({"documentos": docs.resumen_para_exportar(db, c),
            "facturas_escaneadas": ocr.resumen_para_exportar(db, c)} if db is not None else {}),
    }


def eliminar_datos(db: Session, c: Contribuyente, quien_id: int) -> None:
    """Elimina credenciales y anonimiza al titular. El registro queda marcado como eliminado
    (RN-07) y la bitácora se conserva, pero sin datos personales."""
    svc.revocar_consentimiento(db, c)
    svc.eliminar_credenciales(db, c)
    docs.eliminar_de_titular(db, c, quien_id, NOMBRE_ELIMINADO)   # documentos: borrado lógico + archivos originales fuera
    ocr.borrar_de_titular(db, c, quien_id)                        # escaneos: archivos y datos leídos fuera
    c.identificacion = ELIMINADO
    c.nombre = NOMBRE_ELIMINADO
    c.correo_titular = None
    c.activo = False
    c.eliminado_en = ahora()
    c.eliminado_por = quien_id
