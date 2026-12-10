from decimal import Decimal

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.config import BASE_DIR, settings
from app.security.csrf import token_csrf

templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))
templates.env.globals["csrf_token"] = token_csrf
templates.env.globals["app_name"] = settings.APP_NAME


def flash(request: Request, tipo: str, texto: str) -> None:
    """Mensaje de una sola vez para la próxima pantalla (tipo: ok | error | info)."""
    request.session.setdefault("flash", []).append([tipo, texto])


def mensajes(request: Request) -> list:
    return request.session.pop("flash", [])


templates.env.globals["mensajes"] = mensajes


def dinero(valor) -> str:
    """$ 1.234,56 (formato ecuatoriano: punto de miles, coma decimal); negativos como «- $ 30,00»."""
    if valor is None:
        return "—"
    v = Decimal(valor)
    texto = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"- $ {texto}" if v < 0 else f"$ {texto}"


def porcentaje(valor) -> str:
    """1,75 % (coma decimal)."""
    return "—" if valor is None else f"{Decimal(valor):.2f} %".replace(".", ",")


def fecha_hora(valor) -> str:
    return valor.strftime("%Y-%m-%d %H:%M") if valor else "—"


templates.env.filters["dinero"] = dinero
templates.env.filters["fecha_hora"] = fecha_hora
templates.env.filters["porcentaje"] = porcentaje


def urlencode_dict(d: dict) -> str:
    """Convierte filtros en «a=1&b=2&» (con & final) para armar enlaces de paginación."""
    from urllib.parse import urlencode
    return urlencode({k: str(v) for k, v in d.items()}) + "&" if d else ""


templates.env.filters["urlencode_dict"] = urlencode_dict
