"""Adaptadores del portal del SRI. `crear_portal()` devuelve el que indica la configuración (SRI_PORTAL)."""
from app.config import BASE_DIR, settings
from app.modules.sri.portal import selectores
from app.modules.sri.portal.playwright_portal import PortalPlaywright


def crear_portal(*, asistido: bool = False, avisar=None) -> PortalPlaywright:
    """Adaptador Playwright con los selectores vigentes (real o simulado, más config/sri_selectores.json).

    `asistido`: ventana visible en la que la persona completa lo que el sistema no puede (inicio de sesión,
    verificaciones, el botón «Consultar»)."""
    headless = settings.SRI_HEADLESS and not asistido
    espera = settings.SRI_ESPERA_MANUAL_SEGUNDOS
    if asistido:
        espera = max(espera, settings.SRI_ASISTIDO_ESPERA_SEGUNDOS)
    carpeta = BASE_DIR / "diagnostico_sri"
    portal = PortalPlaywright(
        selectores.cargar(), headless=headless, timeout_s=settings.SRI_TIMEOUT_SEGUNDOS,
        espera_manual_s=espera, asistido=asistido, avisar=avisar,
        canal=None if headless or settings.SRI_NAVEGADOR == "chromium" else settings.SRI_NAVEGADOR,
        pausa_s=0 if settings.SRI_PORTAL == "simulado" else settings.SRI_PAUSA_SEGUNDOS,
        diagnostico_dir=carpeta if settings.SRI_DIAGNOSTICO else None,
        estructura_dir=carpeta if asistido else None)
    if asistido:
        portal.aviso_final_s = 5      # la ventana no se cierra «sola» sin decir antes el resultado
    return portal
