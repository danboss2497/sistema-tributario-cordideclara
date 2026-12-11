"""RF-USR-02 y RF-USR-03: contribuyentes por usuario y credenciales del SRI (cifradas, con consentimiento)."""
import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.contribuyente import Consentimiento, Contribuyente, CredencialSRI
from app.models.usuario import Usuario, ahora
from app.modules.usuarios import consentimiento as texto_consent
from app.security import roles
from app.security.cifrado import cifrar_texto, descifrar_texto
from app.validacion import normalizar_correo

TIPOS = {"natural": "Persona natural", "juridica": "Persona jurídica"}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
MAX_CRED = 100


# ------------------------------------------------------------------ consultas con alcance por rol
def visibles(db: Session, usuario: Usuario):
    """Contribuyentes (no eliminados) que el usuario puede ver, según su rol."""
    q = select(Contribuyente).where(Contribuyente.eliminado_en.is_(None))
    if usuario.rol == roles.CONTADOR:
        q = q.where(Contribuyente.usuario_id == usuario.id)
    elif usuario.rol == roles.CONTRIBUYENTE:
        q = q.where(Contribuyente.correo_titular == usuario.correo)
    return q  # administrador: todos


def listar(db: Session, usuario: Usuario) -> list[Contribuyente]:
    return list(db.scalars(visibles(db, usuario).order_by(Contribuyente.nombre)))


def obtener(db: Session, usuario: Usuario, cid: int) -> Contribuyente | None:
    return db.scalar(visibles(db, usuario).where(Contribuyente.id == cid))


# ------------------------------------------------------------------ validación (RF-USR-02)
@dataclass
class DatosContribuyente:
    identificacion: str = ""
    nombre: str = ""
    tipo: str = ""
    correo_titular: str | None = None
    activo: bool = True
    errores: dict[str, str] = field(default_factory=dict)


def validar(identificacion: str, nombre: str, tipo: str, correo_titular: str, activo: bool) -> DatosContribuyente:
    d = DatosContribuyente(activo=activo)
    d.identificacion = (identificacion or "").strip()
    d.nombre = re.sub(r"\s+", " ", (nombre or "").strip())
    d.tipo = (tipo or "").strip()

    if not d.identificacion.isascii() or not d.identificacion.isdigit() or len(d.identificacion) not in (10, 13):
        d.errores["identificacion"] = "Ingrese una cédula de 10 dígitos o un RUC de 13 dígitos (solo números)."
    elif not (1 <= int(d.identificacion[:2]) <= 24 or d.identificacion[:2] == "30"):
        d.errores["identificacion"] = "Los dos primeros dígitos deben ser una provincia válida (01 a 24)."
    elif len(d.identificacion) == 13 and d.identificacion.endswith("000"):
        d.errores["identificacion"] = "Un RUC no puede terminar en 000 (el establecimiento empieza en 001)."

    if len(d.nombre) < 3 or len(d.nombre) > 200:
        d.errores["nombre"] = "Ingrese los nombres o la razón social (entre 3 y 200 caracteres)."
    elif _CONTROL.search(d.nombre):
        d.errores["nombre"] = "El nombre contiene caracteres no permitidos."

    if d.tipo not in TIPOS:
        d.errores["tipo"] = "Seleccione el tipo de contribuyente."
    elif len(d.identificacion) == 10 and d.tipo == "juridica":
        d.errores["tipo"] = "Una cédula (10 dígitos) corresponde a una persona natural."

    correo = (correo_titular or "").strip()
    if correo:
        c, err = normalizar_correo(correo)
        if err:
            d.errores["correo_titular"] = err
        else:
            d.correo_titular = c
    return d


def identificacion_repetida(db: Session, usuario_id: int, identificacion: str, excluir_id: int | None = None) -> bool:
    q = select(Contribuyente.id).where(Contribuyente.usuario_id == usuario_id,
                                       Contribuyente.identificacion == identificacion,
                                       Contribuyente.eliminado_en.is_(None))
    if excluir_id:
        q = q.where(Contribuyente.id != excluir_id)
    return db.scalar(q) is not None


# ------------------------------------------------------------------ consentimiento y credenciales (RF-USR-03)
def consentimiento_activo(c: Contribuyente) -> Consentimiento | None:
    activos = [x for x in c.consentimientos if x.revocado_en is None]
    return activos[-1] if activos else None


def estado_credenciales(c: Contribuyente) -> tuple[str, str]:
    """(texto, clase CSS) para la tabla: Configuradas / Pendientes / Sin consentimiento."""
    if c.credencial is not None and consentimiento_activo(c) is not None:
        return "Configuradas", "ok"
    if consentimiento_activo(c) is not None:
        return "Pendientes", "av"
    return "Sin consentimiento", "er"


def registrar_consentimiento(db: Session, c: Contribuyente, usuario: Usuario) -> Consentimiento:
    cons = Consentimiento(contribuyente_id=c.id, registrado_por=usuario.id,
                          version_texto=texto_consent.VERSION, huella_texto=texto_consent.HUELLA)
    db.add(cons)
    db.flush()
    db.refresh(c)
    return cons


def validar_credenciales(usuario_sri: str, clave_sri: str) -> dict[str, str]:
    errores = {}
    if not (3 <= len(usuario_sri) <= MAX_CRED) or _CONTROL.search(usuario_sri):
        errores["usuario_sri"] = f"Ingrese el usuario del SRI (entre 3 y {MAX_CRED} caracteres)."
    elif usuario_sri.isdigit() and len(usuario_sri) not in (10, 13):
        # el SRI identifica con cédula (10 dígitos) o RUC (13); con otro largo responde «Usuario no encontrado»
        errores["usuario_sri"] = (f"El usuario del SRI tiene {len(usuario_sri)} dígitos: debe ser la cédula (10 dígitos) "
                                  "o el RUC (13 dígitos), sin espacios ni guiones.")
    if not (1 <= len(clave_sri) <= MAX_CRED) or _CONTROL.search(clave_sri):
        errores["clave_sri"] = f"Ingrese la clave del SRI (hasta {MAX_CRED} caracteres)."
    return errores


def guardar_credenciales(db: Session, c: Contribuyente, usuario_sri: str, clave_sri: str) -> None:
    """Cifra y guarda. Quien llama debe haber comprobado que existe consentimiento activo."""
    if consentimiento_activo(c) is None:
        raise PermissionError("No hay consentimiento del titular.")
    if c.credencial is None:
        c.credencial = CredencialSRI(usuario_cifrado=cifrar_texto(usuario_sri), clave_cifrada=cifrar_texto(clave_sri))
    else:
        c.credencial.usuario_cifrado = cifrar_texto(usuario_sri)
        c.credencial.clave_cifrada = cifrar_texto(clave_sri)
        c.credencial.actualizado_en = ahora()


def leer_credenciales(c: Contribuyente) -> tuple[str, str]:
    """Uso interno futuro (módulo SRI). Nunca debe enviarse a plantillas ni a logs."""
    if c.credencial is None or consentimiento_activo(c) is None:
        raise LookupError("El contribuyente no tiene credenciales con consentimiento vigente.")
    return descifrar_texto(c.credencial.usuario_cifrado), descifrar_texto(c.credencial.clave_cifrada)


def eliminar_credenciales(db: Session, c: Contribuyente) -> bool:
    if c.credencial is None:
        return False
    db.delete(c.credencial)
    c.credencial = None
    return True


def revocar_consentimiento(db: Session, c: Contribuyente) -> bool:
    """Revoca el consentimiento vigente y elimina las credenciales (sin consentimiento no se conservan)."""
    cons = consentimiento_activo(c)
    if cons is None:
        return False
    cons.revocado_en = ahora()
    eliminar_credenciales(db, c)
    return True
