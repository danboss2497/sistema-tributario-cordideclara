"""RF-USR-05: roles y qué pantallas puede usar cada uno."""
ADMIN = "administrador"
CONTADOR = "contador"
CONTRIBUYENTE = "contribuyente"  # solo consulta
ROLES = (ADMIN, CONTADOR, CONTRIBUYENTE)
ETIQUETAS = {ADMIN: "Administrador", CONTADOR: "Contador / operador", CONTRIBUYENTE: "Contribuyente (solo consulta)"}

# Pantallas (prefijo de ruta) que puede abrir el rol "contribuyente". Admin y contador ven todo el menú.
RUTAS_CONTRIBUYENTE = ("/panel", "/contribuyentes", "/documentos", "/reportes")


def puede_ver_pantalla(rol: str, ruta: str) -> bool:
    if rol in (ADMIN, CONTADOR):
        return True
    return rol == CONTRIBUYENTE and ruta.startswith(RUTAS_CONTRIBUYENTE)


def puede_modificar(rol: str) -> bool:
    """El contribuyente es de solo consulta: no crea, edita ni elimina nada."""
    return rol in (ADMIN, CONTADOR)
