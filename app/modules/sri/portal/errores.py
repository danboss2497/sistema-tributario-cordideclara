"""Errores del portal del SRI. Cada uno dice si conviene reintentar o si hace falta que intervenga una persona (RF-SRI-07).

Los mensajes son para el usuario final y NUNCA incluyen credenciales.
"""


class ErrorPortal(Exception):
    codigo = "otro"
    reintentable = False
    requiere_intervencion = False


class PortalNoDisponible(ErrorPortal):
    """Tiempo agotado, error de red o respuesta 5xx/429: suele resolverse esperando."""
    codigo = "portal_no_disponible"
    reintentable = True


class SesionExpirada(ErrorPortal):
    """El portal cerró la sesión durante la descarga: se vuelve a iniciar sesión y se continúa."""
    codigo = "sesion_expirada"
    reintentable = True


class CredencialesInvalidas(ErrorPortal):
    """No se reintenta: repetir un usuario/clave incorrectos puede bloquear la cuenta del SRI."""
    codigo = "credenciales"
    requiere_intervencion = True


class CaptchaRequerido(ErrorPortal):
    """El portal pide una verificación humana. El sistema NO intenta resolverla ni eludirla."""
    codigo = "captcha"
    requiere_intervencion = True


class CambioPortal(ErrorPortal):
    """No se encontró un elemento esperado: el portal cambió y hay que ajustar los selectores."""
    codigo = "cambio_portal"
    requiere_intervencion = True


class NavegadorNoDisponible(ErrorPortal):
    codigo = "navegador"
    requiere_intervencion = True


class VentanaCerrada(ErrorPortal):
    """La persona (o el sistema) cerró la ventana del navegador asistido antes de terminar."""
    codigo = "ventana_cerrada"
    requiere_intervencion = True
