"""Direcciones y selectores CSS del portal del SRI, todos en UN solo lugar para ajustarlos fácilmente.

⚠ Los valores de `PORTAL_REAL` son una SUPOSICIÓN razonable basada en cómo se ve el portal «SRI en línea», pero
NO se verificaron contra el portal real (hacerlo exige un usuario y clave reales que solo el titular debe usar).
Si el portal cambia o un selector no coincide, la sincronización se detiene con el aviso «El portal cambió» y se corrige
SIN tocar el código: cree el archivo `config/sri_selectores.json` solo con los campos que quiera cambiar, p. ej.

    {"login_usuario": "#miCampoUsuario", "consulta_buscar": "button#consultar"}

(ver README, sección «Cómo ajustar los selectores»).
"""
import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from app.config import settings

MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre",
         "Noviembre", "Diciembre"]


@dataclass
class Selectores:
    # --- direcciones
    url_login: str = "https://srienlinea.sri.gob.ec/sri-en-linea/contribuyente/perfil"
    # La dirección .jsf directa devuelve al inicio de sesión: se entra por el enlace del menú del portal.
    url_recibidos: str = ("https://srienlinea.sri.gob.ec/tuportal-internet/accederAplicacion.jspa?"
                          "redireccion=57&idGrupo=55")
    url_login_patron: str = "auth/realms"          # si la página actual contiene esto, la sesión se perdió
    # --- inicio de sesión
    login_usuario: str = "#usuario"
    login_clave: str = "#password"
    login_boton: str = "#kc-login"
    login_exito: str = "#mainMenu, a:has-text('Cerrar sesión'), a:has-text('Salir')"   # visible solo con sesión iniciada
    login_error: str = "#kc-error-message, .alert-error, .kc-feedback-text"          # credenciales rechazadas
    # Solo verificaciones que la persona ve: el sello del reCAPTCHA invisible no cuenta.
    captcha: str = ("iframe[src*='recaptcha'][src*='bframe'], "
                    "iframe[src*='recaptcha'][src*='anchor']:not([src*='size=invisible']), "
                    "#captcha, .captcha, iframe[src*='hcaptcha']")
    # aviso del portal cuando el reCAPTCHA invisible rechaza la consulta
    captcha_rechazado: str = ":text('Captcha incorrecta'), :text('No se pudo validar el captcha')"
    # --- consulta de comprobantes recibidos
    consulta_anio: str = "select[id$='ano']"
    consulta_mes: str = "select[id$='mes']"
    consulta_dia: str = "select[id$='dia']"
    consulta_tipo: str = "select[id$='cmbTipoComprobante']"
    consulta_buscar: str = "button[id$='btnBuscar'], button:has-text('Consultar')"
    # texto visible de cada opción del selector «Tipo de comprobante»
    etiquetas_tipo: dict = field(default_factory=lambda: {
        "compras": "Factura", "retenciones": "Comprobante de Retención", "notas_credito": "Notas de Crédito"})
    mes_por: str = "valor"        # «valor» (1..12) o «etiqueta» (Enero..Diciembre) al elegir el mes
    dia_todos: str = "0"          # valor de la opción «Todos» del día
    # --- resultados (tabla)
    res_filas: str = "tbody[id$='tablaCompRecibidos_data'] > tr:not(.ui-datatable-empty-message)"
    res_vacio: str = ".ui-datatable-empty-message, :text('No existen datos')"
    res_clave: str = "td"                   # celdas donde buscar la clave de acceso (49 dígitos)
    res_fecha: str = "td:nth-child(6)"      # respaldo: la fecha se toma de la clave de acceso
    res_xml: str = "a[id$='lnkXml']"
    res_pdf: str = "a[id$='lnkPdf']"
    res_siguiente: str = ".ui-paginator-next:not(.ui-state-disabled)"


# Portal de práctica (app/modules/sri/simulador.py): no es el SRI.
def _simulado(base: str) -> Selectores:
    base = base.rstrip("/")
    return Selectores(
        url_login=f"{base}/login", url_recibidos=f"{base}/recibidos", url_login_patron="/login",
        login_usuario="#usuario", login_clave="#password", login_boton="#btn-login",
        login_exito="#bienvenida", login_error="#error-login", captcha="#captcha",
        consulta_anio="#anio", consulta_mes="#mes", consulta_dia="#dia", consulta_tipo="#tipo",
        consulta_buscar="#btn-buscar", captcha_rechazado="#captcha-rechazado",
        etiquetas_tipo={"compras": "Factura", "retenciones": "Comprobante de Retención",
                        "notas_credito": "Nota de Crédito"},
        mes_por="valor", dia_todos="0",
        res_filas="#tabla-resultados tbody tr", res_vacio="#sin-resultados", res_clave="td.clave",
        res_fecha="td.fecha", res_xml="a.xml", res_pdf="a.pdf", res_siguiente="a#siguiente")


def cargar(archivo: Path | None = None) -> Selectores:
    """Selectores según SRI_PORTAL (real | simulado) más los cambios de config/sri_selectores.json (si existe)."""
    sel = _simulado(settings.SRI_SIMULADOR_URL) if settings.SRI_PORTAL == "simulado" else Selectores()
    archivo = archivo if archivo is not None else settings.SRI_SELECTORES_ARCHIVO
    if archivo and Path(archivo).exists():
        try:
            cambios = json.loads(Path(archivo).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise ValueError(f"No se pudo leer {archivo}: {e}") from None
        if not isinstance(cambios, dict):
            raise ValueError(f"{archivo} debe contener un objeto JSON con los selectores a cambiar.")
        validos = {f.name for f in fields(Selectores)}
        desconocidos = sorted(set(cambios) - validos)
        if desconocidos:
            raise ValueError(f"Selectores desconocidos en {archivo}: {', '.join(desconocidos)}. "
                             f"Válidos: {', '.join(sorted(validos))}.")
        for k, v in cambios.items():
            if k == "etiquetas_tipo":
                if not isinstance(v, dict):
                    raise ValueError("etiquetas_tipo debe ser un objeto JSON.")
                sel.etiquetas_tipo = {**sel.etiquetas_tipo, **v}
            elif not isinstance(v, str):
                raise ValueError(f"El selector «{k}» debe ser un texto.")
            else:
                setattr(sel, k, v)
    return sel


def como_diccionario(sel: Selectores) -> dict:
    return asdict(sel)
