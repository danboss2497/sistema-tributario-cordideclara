"""Menú lateral y contexto común de las pantallas (filtrado por rol: RF-USR-05)."""
from fastapi import Request

from app.models.usuario import Usuario
from app.security import roles

# (ruta, plantilla, título, icono)
MENU = [
    ("/panel", "panel", "Panel", "▦"),
    ("/contribuyentes", "contribuyentes", "Contribuyentes", "☺"),
    ("/sincronizacion-sri", "sincronizacion", "Sincronización SRI", "⟳"),
    ("/documentos", "documentos", "Documentos", "▤"),
    ("/facturas-escaneadas", "escaneadas", "Facturas escaneadas", "⎙"),
    ("/registro-manual", "registro_manual", "Registro manual", "✎"),
    ("/reportes", "reportes", "Reportes", "▥"),
    ("/configuracion", "configuracion", "Configuración", "⚙"),
]


def menu_para(usuario: Usuario) -> list[tuple]:
    return [m for m in MENU if roles.puede_ver_pantalla(usuario.rol, m[0])]


def contexto(request: Request, usuario: Usuario, ruta_actual: str, titulo: str, demo: bool = False, **extra) -> dict:
    return {"usuario": usuario, "menu": menu_para(usuario), "ruta_actual": ruta_actual, "titulo": titulo,
            "demo": demo, "rol_etiqueta": roles.ETIQUETAS.get(usuario.rol, usuario.rol),
            "puede_modificar": roles.puede_modificar(usuario.rol), "es_admin": usuario.rol == roles.ADMIN, **extra}
