"""Adaptador del portal del SRI con Playwright (RF-SRI-01 a 04 y 07).

Todo lo que depende del aspecto del portal está en `selectores.py`; aquí solo está la mecánica. El adaptador:
- inicia sesión con las credenciales que recibe (nunca las guarda ni las escribe en mensajes de error);
- detecta captcha/verificaciones y se detiene (no los resuelve ni los evita): avisa para intervención manual;
- recorre mes por mes y página por página, filtrando por rango de fechas de emisión;
- descarga XML y, si existe, el RIDE (PDF) de cada comprobante.
"""
import re
import time
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit

from app.modules.sri import clave_acceso as ca
from app.modules.sri.portal.base import ComprobanteRemoto
from app.modules.sri.portal.errores import (CambioPortal, CaptchaRequerido, CredencialesInvalidas,
                                            NavegadorNoDisponible, PortalNoDisponible, SesionExpirada,
                                            VentanaCerrada)
from app.modules.sri.portal.selectores import MESES, Selectores

_CLAVE = re.compile(r"\d{49}")
_FECHA = re.compile(r"(\d{2})/(\d{2})/(\d{4})")
_VISTO = "data-cordideclara-visto"       # marca de los avisos que ya estaban antes de pulsar «Consultar»
MAX_RECHAZOS = 3      # «Captcha incorrecta» seguidos al pulsar la persona: más intentos no suelen servir
RECHAZO = ("El portal del SRI respondió «Captcha incorrecta». Pulse usted «Consultar» en esta ventana (no la cierre); "
           "el sistema continúa solo.")


def _ventana_cerrada(exc: BaseException) -> bool:
    """La ventana, la pestaña o el navegador se cerraron mientras el sistema la usaba (TargetClosedError)."""
    return type(exc).__name__ == "TargetClosedError" or "has been closed" in str(exc)


def meses_entre(desde: date, hasta: date) -> Iterator[tuple[int, int]]:
    a, m = desde.year, desde.month
    while (a, m) <= (hasta.year, hasta.month):
        yield a, m
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)


class PortalPlaywright:
    def __init__(self, sel: Selectores, *, headless: bool = True, timeout_s: float = 30, espera_manual_s: float = 0,
                 diagnostico_dir: Path | None = None, asistido: bool = False, avisar=None, canal: str | None = None,
                 pausa_s: float = 0, estructura_dir: Path | None = None):
        self.sel = sel
        self.headless = headless
        self.timeout_ms = int(timeout_s * 1000)
        self.espera_manual_s = espera_manual_s
        self.diagnostico_dir = diagnostico_dir
        self.asistido = asistido
        self.avisar = avisar
        self.canal = canal
        self.pausa_ms = int(pausa_s * 1000)
        self.estructura_dir = estructura_dir
        self._pw = self._browser = self._ctx = self.page = None
        self._error_http: int | None = None
        self.encontrados = 0
        self.aviso_final_s = 0.0       # modo asistido: segundos con el aviso «Listo» antes de cerrar la ventana

    # ------------------------------------------------------------ ciclo de vida
    def __enter__(self):
        from playwright.sync_api import Error as PWError
        from playwright.sync_api import sync_playwright
        try:
            self._pw = sync_playwright().start()
            self._browser = self._abrir_navegador(PWError)
        except Exception as e:  # navegador no instalado, sin permisos, etc.
            self._cerrar()
            if isinstance(e, PWError) or "playwright" in type(e).__module__:
                if self.canal:
                    raise NavegadorNoDisponible("No se pudo abrir Google Chrome ni Microsoft Edge. Instale uno de "
                                                "los dos o ponga SRI_NAVEGADOR=chromium en el .env.") from None
                raise NavegadorNoDisponible("No se pudo abrir el navegador de Playwright. Instálelo con: "
                                            "python -m playwright install chromium") from None
            raise
        self._ctx = self._browser.new_context(accept_downloads=True, locale="es-EC",
                                              viewport={"width": 1280, "height": 900})
        self._ctx.set_default_timeout(self.timeout_ms)
        self.page = self._ctx.new_page()
        self.page.on("response", self._respuesta)
        return self

    def _abrir_navegador(self, error_playwright):
        """El navegador instalado elegido y, si no abre, el otro (Chrome ↔ Edge)."""
        if not self.canal:
            return self._pw.chromium.launch(headless=self.headless)
        try:
            return self._pw.chromium.launch(headless=self.headless, channel=self.canal)
        except error_playwright:
            otro = "msedge" if self.canal == "chrome" else "chrome"
            return self._pw.chromium.launch(headless=self.headless, channel=otro)

    def __exit__(self, tipo, exc, tb):
        if exc is None and self.asistido and self.aviso_final_s > 0:
            try:
                self._mostrar(f"Listo: {self.encontrados} comprobante(s) encontrados. Vuelva a CordiDeclara para ver el "
                              f"resultado; esta ventana se cerrará en {self.aviso_final_s:g} s.")
                self.page.wait_for_timeout(int(self.aviso_final_s * 1000))
            except Exception:
                pass
        cerrada = exc is not None and _ventana_cerrada(exc)
        self._cerrar()
        if cerrada:
            raise VentanaCerrada("Se cerró la ventana del navegador antes de terminar. Vuelva a pulsar «Sincronizar "
                                 "ahora» y deje la ventana abierta hasta que diga «Listo».") from None

    def _cerrar(self):
        for obj, metodo in ((self._ctx, "close"), (self._browser, "close"), (self._pw, "stop")):
            try:
                if obj is not None:
                    getattr(obj, metodo)()
            except Exception:
                pass
        self._pw = self._browser = self._ctx = self.page = None

    # ------------------------------------------------------------ utilidades
    def _respuesta(self, r) -> None:
        """Recuerda si el portal respondió con un error de servidor (5xx) o límite de uso (429)."""
        try:
            if (r.status >= 500 or r.status == 429) and r.request.resource_type in ("document", "xhr", "fetch"):
                self._error_http = r.status
        except Exception:
            pass

    def _visible(self, selector: str) -> bool:
        from playwright.sync_api import Error as PWError
        try:
            loc = self.page.locator(selector)
            return loc.count() > 0 and loc.first.is_visible()
        except PWError:      # la página cambió mientras se consultaba
            return False

    def _esperar(self, condiciones: dict[str, str], segundos: float) -> str | None:
        """Espera hasta que alguno de los selectores sea visible; devuelve su nombre (o None si se agotó el tiempo)."""
        limite = time.monotonic() + segundos
        while True:
            for nombre, selector in condiciones.items():
                if self._visible(selector):
                    return nombre
            if self._error_http is not None:
                codigo, self._error_http = self._error_http, None
                raise PortalNoDisponible(f"El portal del SRI respondió con error {codigo}.")
            if time.monotonic() >= limite:
                return None
            self.page.wait_for_timeout(150)        # si la ventana se cerró, lanza TargetClosedError (ver __exit__)

    # ------------------------------------------------------------ respuesta de una consulta
    def _marcar_vistos(self) -> None:
        """Marca los avisos que ya están en pantalla: después de pulsar «Consultar» solo cuentan los nuevos.
        (El SRI deja visible el aviso anterior mientras procesa la consulta siguiente.)"""
        from playwright.sync_api import Error as PWError
        for selector in (self.sel.res_vacio, self.sel.captcha_rechazado):
            try:
                self.page.locator(selector).evaluate_all(f"els => els.forEach(e => e.setAttribute('{_VISTO}', ''))")
            except PWError:
                if self.page.is_closed():
                    raise

    def _aparece(self, selector: str) -> bool:
        """¿Hay un elemento visible de `selector` que no estaba antes de la última marca?"""
        from playwright.sync_api import Error as PWError
        try:
            return self.page.locator(selector).evaluate_all(
                f"els => els.some(e => !e.hasAttribute('{_VISTO}') && e.getClientRects().length > 0"
                " && getComputedStyle(e).visibility !== 'hidden')")
        except PWError:
            if self.page.is_closed():
                raise
            return False

    def _esperar_resultado(self, segundos: float) -> str | None:
        """Tras pulsar «Consultar»: «filas», «rechazado», «captcha», «vacio» o None (tiempo agotado).

        El rechazo se revisa ANTES que la tabla vacía: el SRI puede mostrar «Captcha incorrecta» y a la vez la tabla
        sin datos, y eso no significa que el mes no tenga comprobantes."""
        s = self.sel
        limite = time.monotonic() + max(0.0, segundos)
        while True:
            if self._visible(s.res_filas):
                return "filas"
            if self._aparece(s.captcha_rechazado):
                return "rechazado"
            if self._visible(s.captcha):
                return "captcha"
            if self._aparece(s.res_vacio):
                return "vacio"
            if self._error_http is not None:
                codigo, self._error_http = self._error_http, None
                raise PortalNoDisponible(f"El portal del SRI respondió con error {codigo}.")
            if time.monotonic() >= limite:
                return None
            self.page.wait_for_timeout(150)

    def _diagnostico(self, motivo: str) -> None:
        """Con SRI_DIAGNOSTICO=true guarda una captura para ajustar selectores (puede contener datos personales)."""
        if not self.diagnostico_dir:
            return
        try:
            self.diagnostico_dir.mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(self.diagnostico_dir / f"{datetime.now():%Y%m%d_%H%M%S}_{motivo}.png"),
                                 mask=[self.page.locator("input")])      # nunca el usuario ni la clave
        except Exception:
            pass

    def _estructura(self, motivo: str) -> None:
        """Guarda solo etiquetas e identificadores de la página (sin textos ni valores) para ajustar selectores."""
        if not self.estructura_dir:
            return
        try:
            lineas = self.page.evaluate(
                "() => Array.from(document.querySelectorAll('form,select,button,input,a[id],table,tbody[id],iframe'))"
                ".map(e => e.tagName.toLowerCase() + (e.id ? '#' + e.id.replace(/\\d{6,}/g, 'N') : ''))")
            self.estructura_dir.mkdir(parents=True, exist_ok=True)
            ruta = self.page.url.split("?")[0].split(";")[0]
            (self.estructura_dir / f"{datetime.now():%Y%m%d_%H%M%S}_{motivo}.txt").write_text(
                "\n".join([ruta, *lineas]), encoding="utf-8")
        except Exception:
            pass

    def _pedir(self, texto: str) -> None:
        """Dice en la ventana del navegador y en la bitácora qué tiene que hacer la persona."""
        if self.avisar:
            self.avisar(texto)
        self._mostrar(texto)

    def _mostrar(self, texto: str) -> None:
        """Franja amarilla fija al pie de la ventana del navegador (no toca la página del SRI)."""
        try:
            self.page.evaluate(
                "t => { let d = document.getElementById('aviso-sistema'); if (!d) { d = document.createElement('div');"
                " d.id = 'aviso-sistema'; d.style.cssText = 'position:fixed;left:0;right:0;bottom:0;z-index:2147483647;"
                "background:#fde68a;color:#111;padding:12px;font:16px sans-serif;text-align:center;pointer-events:none';"
                " document.body.appendChild(d); } d.textContent = t; }", texto)
        except Exception:
            pass

    def _pausa(self) -> None:
        if self.pausa_ms:
            self.page.wait_for_timeout(self.pausa_ms)

    def _sesion_iniciada(self, segundos: float) -> str | None:
        """Espera el resultado del inicio de sesión: «exito», «error», «captcha» o None.

        Además del selector de éxito, vale haber salido de la página de inicio de sesión hacia el mismo portal."""
        s = self.sel
        limite = time.monotonic() + segundos
        fuera_desde = None
        while True:
            r = self._esperar({"exito": s.login_exito, "error": s.login_error, "captcha": s.captcha}, 0)
            if r:
                return r
            url = urlsplit(self.page.url)
            if (s.url_login_patron and s.url_login_patron not in self.page.url and not self._visible(s.login_usuario)
                    and url.netloc == urlsplit(s.url_login).netloc):
                fuera_desde = fuera_desde or time.monotonic()
                if time.monotonic() - fuera_desde >= 3:
                    return "exito"
            else:
                fuera_desde = None
            if time.monotonic() >= limite:
                return None
            self.page.wait_for_timeout(200)

    def _login_a_mano(self, texto: str, fallo: str = "No se completó el inicio de sesión en la ventana a tiempo. "
                                                       "Vuelva a intentarlo.") -> None:
        self._pedir(texto)
        limite = time.monotonic() + self.espera_manual_s
        while time.monotonic() < limite:
            # un error de clave no corta la espera: la persona puede corregirla en la ventana
            if self._sesion_iniciada(min(5, self.espera_manual_s)) == "exito":
                return
            self.page.wait_for_timeout(500)
        self._estructura("login")
        raise CredencialesInvalidas(fallo)

    def _requerir(self, selector: str, nombre: str, segundos: float | None = None) -> None:
        if self._esperar({nombre: selector}, segundos if segundos is not None else self.timeout_ms / 1000) is None:
            self._diagnostico("cambio_portal")
            raise CambioPortal(f"No se encontró en el portal el elemento «{nombre}» ({selector}). "
                               "El portal pudo cambiar: ajuste ese selector (README: «Cómo ajustar los selectores»).")

    def _ir(self, url: str) -> None:
        from playwright.sync_api import Error as PWError
        try:
            r = self.page.goto(url, wait_until="domcontentloaded")
        except PWError:
            raise PortalNoDisponible("No se pudo abrir el portal del SRI (sin conexión o tiempo agotado).") from None
        if r is not None and (r.status >= 500 or r.status == 429):
            raise PortalNoDisponible(f"El portal del SRI respondió con error {r.status}.")

    def _revisar_sesion(self) -> None:
        patron = self.sel.url_login_patron
        if self._visible(self.sel.login_usuario) or (patron and patron in self.page.url):
            raise SesionExpirada("El portal cerró la sesión; se volverá a iniciar.")

    def _resolver_captcha(self, donde: str) -> None:
        """Si hay una espera manual configurada (y el navegador es visible), da tiempo a que la persona lo resuelva."""
        self._diagnostico("captcha")
        if self.espera_manual_s > 0:
            self._pedir(f"Resuelva usted la verificación {donde}. El sistema continúa solo.")
            limite = time.monotonic() + self.espera_manual_s
            while time.monotonic() < limite:
                if not self._visible(self.sel.captcha):
                    return
                self.page.wait_for_timeout(500)
        raise CaptchaRequerido(f"El portal del SRI pidió una verificación (captcha) {donde}. "
                               "Resuélvala manualmente: use SRI_HEADLESS=false y SRI_ESPERA_MANUAL_SEGUNDOS, "
                               "o inicie sesión en el portal desde su navegador y reintente.")

    # ------------------------------------------------------------ inicio de sesión (RF-SRI-01)
    def iniciar_sesion(self, usuario: str, clave: str) -> None:
        s = self.sel
        self._ir(s.url_login)
        cond = {"formulario": s.login_usuario, "exito": s.login_exito}
        r = self._esperar(cond, self.timeout_ms / 1000)
        if r is None:
            self._diagnostico("cambio_portal")
            raise CambioPortal(f"No apareció el formulario de inicio de sesión del portal ({s.login_usuario}). "
                               "El portal pudo cambiar: ajuste el selector «login_usuario».")
        if r == "exito":
            return
        if self.asistido and not (usuario and clave):
            return self._login_a_mano("Inicie sesión usted en esta ventana. El sistema continúa solo.")
        if self._visible(s.captcha) and not self.asistido:
            self._resolver_captcha("al iniciar sesión")
        self._requerir(s.login_clave, "login_clave")
        self.page.fill(s.login_usuario, usuario)
        self.page.fill(s.login_clave, clave)
        verificar = ("El sistema ya escribió su usuario y clave: resuelva usted la verificación y pulse el botón "
                     "para ingresar.")
        if self.asistido and self._visible(s.captcha):       # ni se toca la verificación ni se envía el formulario
            return self._login_a_mano(verificar)
        self._requerir(s.login_boton, "login_boton")
        self.page.click(s.login_boton)
        resultado = self._sesion_iniciada(30)
        if resultado == "captcha":
            if self.asistido:
                return self._login_a_mano("Resuelva usted la verificación para terminar de ingresar.")
            self._resolver_captcha("al iniciar sesión")
            resultado = self._sesion_iniciada(30)
        if resultado == "exito":
            return
        if resultado == "error" and self.asistido:
            # La persona corrige en la ventana; el sistema NO vuelve a enviar la clave guardada (no bloquea la cuenta).
            return self._login_a_mano(
                "El portal del SRI no aceptó el usuario o la clave guardados. Escriba usted los correctos en esta "
                "ventana y pulse para ingresar (no la cierre); el sistema continúa solo. Después actualice la clave "
                "en Contribuyentes.",
                "El portal del SRI no aceptó el usuario o la clave guardados y no se ingresó a tiempo en la ventana. "
                "Revise la clave del SRI en Contribuyentes (no se reintentó para no bloquear la cuenta).")
        if resultado == "error":
            raise CredencialesInvalidas("El portal del SRI rechazó el usuario o la clave. Actualice las credenciales "
                                        "del contribuyente (no se reintentó para no bloquear la cuenta).")
        self._diagnostico("login_incierto")
        if self.asistido:       # otra verificación o pantalla intermedia: la completa la persona
            return self._login_a_mano("Complete en esta ventana lo que pida el portal para entrar.")
        raise CambioPortal("Después de enviar el formulario no se pudo saber si el inicio de sesión funcionó "
                           "(ajuste «login_exito» o «login_error»).")

    # ------------------------------------------------------------ búsqueda (RF-SRI-02 y 03)
    def buscar(self, tipo: str, desde: date, hasta: date) -> Iterator[ComprobanteRemoto]:
        if tipo not in self.sel.etiquetas_tipo:
            raise ValueError(f"Tipo de documento no soportado: {tipo}")
        for anio, mes in meses_entre(desde, hasta):
            self._consultar(tipo, anio, mes)
            yield from self._recorrer(desde, hasta)

    def _opcion(self, selector: str, nombre: str, **criterio) -> None:
        from playwright.sync_api import Error as PWError
        self._requerir(selector, nombre)
        try:
            self.page.select_option(selector, **criterio)
        except PWError:
            self._diagnostico("cambio_portal")
            raise CambioPortal(f"El portal no tiene la opción {criterio} en «{nombre}» ({selector}). "
                               "Ajuste los selectores o las etiquetas del tipo de documento.") from None

    def _abrir_consulta(self) -> None:
        s = self.sel
        if not (self.asistido and self._visible(s.consulta_anio)):
            self._ir(s.url_recibidos)
        self._revisar_sesion()
        if not self.asistido or self._esperar({"formulario": s.consulta_anio}, self.timeout_ms / 1000):
            return
        self._estructura("menu")
        self._pedir("Abra usted: Facturación electrónica → Comprobantes electrónicos recibidos.")
        limite = time.monotonic() + self.espera_manual_s
        while time.monotonic() < limite:
            for pagina in reversed(self._ctx.pages):          # el menú puede abrir otra pestaña
                if pagina.locator(s.consulta_anio).count():
                    if pagina is not self.page:
                        self.page = pagina
                        pagina.on("response", self._respuesta)
                    return
            self.page.wait_for_timeout(500)
        raise CambioPortal("No se llegó a la pantalla de comprobantes recibidos. Revise «url_recibidos» o "
                           "«consulta_anio».")

    def _filtrar(self, tipo: str, anio: int, mes: int) -> None:
        s = self.sel
        self._opcion(s.consulta_anio, "consulta_anio", value=str(anio))
        if s.mes_por == "etiqueta":
            self._opcion(s.consulta_mes, "consulta_mes", label=MESES[mes - 1])
        else:
            self._opcion(s.consulta_mes, "consulta_mes", value=str(mes))
        self._opcion(s.consulta_dia, "consulta_dia", value=s.dia_todos)
        self._opcion(s.consulta_tipo, "consulta_tipo", label=s.etiquetas_tipo[tipo])
        if self._visible(s.captcha):
            self._resolver_captcha("al consultar")
        self._requerir(s.consulta_buscar, "consulta_buscar")
        self._error_http = None
        self._marcar_vistos()
        self.page.click(s.consulta_buscar)

    def _consultar(self, tipo: str, anio: int, mes: int) -> None:
        s = self.sel
        self._pausa()
        self._abrir_consulta()
        try:
            self._filtrar(tipo, anio, mes)
        except CambioPortal:
            if not self.asistido:
                raise
            self._estructura("filtros")
            self._consulta_a_mano(f"Elija usted {MESES[mes - 1]} {anio}, todos los días, tipo «{s.etiquetas_tipo[tipo]}» "
                                  "y pulse «Consultar».")
            return
        r = self._esperar_resultado(self.timeout_ms / 1000)
        if r == "captcha":
            self._resolver_captcha("al consultar")
            r = self._esperar_resultado(self.timeout_ms / 1000)
        if r == "rechazado":
            self._consulta_a_mano(RECHAZO)
            return
        if r == "vacio" and self.asistido:
            self._confirmar_vacio(anio, mes)
            return
        if r is None:
            self._revisar_sesion()
            self._diagnostico("cambio_portal")
            self._estructura("resultados")
            if self.asistido:
                self._consulta_a_mano("No aparecen resultados: pulse usted «Consultar» en esta ventana (no la cierre).")
                return
            raise CambioPortal("La consulta no mostró resultados ni el aviso de «sin datos». "
                               "Ajuste «res_filas» o «res_vacio».")

    def _consulta_a_mano(self, texto: str) -> str:
        """Con navegador visible, la persona pulsa «Consultar» y el sistema sigue con los resultados.

        Si el portal vuelve a responder «Captcha incorrecta», se le pide otra vez sin cerrar la ventana, hasta que se
        agote la espera. El sistema nunca resuelve ni elude la verificación."""
        self._diagnostico("captcha")
        if self.espera_manual_s > 0 and not self.headless or self.asistido:
            limite = time.monotonic() + self.espera_manual_s
            rechazos = 0
            while time.monotonic() < limite:
                self._marcar_vistos()
                self._pedir(texto)
                r = self._esperar_resultado(limite - time.monotonic())
                if r in ("filas", "vacio"):
                    return r
                if r == "captcha":
                    self._resolver_captcha("al consultar")
                    texto = "Gracias. Ahora pulse usted «Consultar» en esta ventana (no la cierre)."
                elif r == "rechazado":
                    rechazos += 1
                    if rechazos >= MAX_RECHAZOS:
                        self._estructura("resultados")
                        raise CaptchaRequerido(
                            f"El portal del SRI rechazó la consulta {rechazos} veces seguidas («Captcha incorrecta»), "
                            "también al pulsar usted «Consultar». La verificación del SRI no acepta esta ventana "
                            "controlada por el sistema. Use «Descargar por claves de acceso»: consulte en su navegador "
                            "de siempre, baje el reporte y súbalo aquí.")
                    texto = (f"El portal volvió a responder «Captcha incorrecta» ({rechazos + 1} veces). Espere unos "
                             "segundos, pulse «Consultar» otra vez y no cierre esta ventana; el sistema continúa solo.")
                else:
                    break
            self._estructura("resultados")
        raise CaptchaRequerido("El portal del SRI no aceptó la consulta (verificación/captcha) y no aparecieron "
                               "resultados. Puede usar «Descargar por claves de acceso»: baje el reporte desde su "
                               "navegador y súbalo.")

    def _confirmar_vacio(self, anio: int, mes: int) -> None:
        """Modo asistido: antes de dar un mes por vacío, la persona puede repetir la consulta (por si el portal
        respondió vacío sin decirlo). Si no hace nada, se sigue solo."""
        espera = min(10.0, self.espera_manual_s)
        if espera <= 0:
            return
        self._marcar_vistos()
        self._pedir(f"El portal no muestra comprobantes de {MESES[mes - 1].lower()} {anio}. Si esperaba alguno, pulse "
                    f"usted «Consultar» otra vez; si no, en {espera:g} s el sistema continúa solo.")
        if self._esperar_resultado(espera) == "rechazado":
            self._consulta_a_mano(RECHAZO)

    def _texto_clave(self, fila) -> str:
        return " ".join(fila.locator(self.sel.res_clave).all_inner_texts())

    def _recorrer(self, desde: date, hasta: date) -> Iterator[ComprobanteRemoto]:
        s, page = self.sel, self.page
        for _pagina in range(2000):
            if self._visible(s.res_vacio) and not self._visible(s.res_filas):
                return
            filas = page.locator(s.res_filas)
            n = filas.count()
            primera = ""
            for i in range(n):
                fila = filas.nth(i)
                m = _CLAVE.search(self._texto_clave(fila))
                if i == 0:
                    primera = fila.inner_text()
                if not m:
                    continue   # fila sin clave de 49 dígitos (por ejemplo, encabezados): se ignora
                try:
                    fecha = ca.validar(m.group(0)).fecha      # la clave empieza con la fecha de emisión
                except ca.ClaveInvalida:
                    fecha = None
                if fecha is None and fila.locator(s.res_fecha).count():
                    f = _FECHA.search(fila.locator(s.res_fecha).first.inner_text() or "")
                    if f:
                        fecha = date(int(f.group(3)), int(f.group(2)), int(f.group(1)))
                if fecha is not None and not (desde <= fecha <= hasta):
                    continue
                self.encontrados += 1
                yield ComprobanteRemoto(m.group(0), fecha, self._descargador(fila, m.group(0), s.res_xml, obligatorio=True),
                                        self._descargador(fila, m.group(0), s.res_pdf, obligatorio=False))
            siguiente = page.locator(s.res_siguiente)
            if siguiente.count() == 0 or not siguiente.first.is_visible():
                return
            self._error_http = None
            self._pausa()
            siguiente.first.click()
            antes = primera
            limite = time.monotonic() + self.timeout_ms / 1000
            while True:
                page.wait_for_timeout(150)
                actual = (page.locator(s.res_filas).first.inner_text() if self._visible(s.res_filas) else None)
                if actual is not None and actual != antes:
                    break
                if time.monotonic() > limite:
                    self._revisar_sesion()
                    raise CambioPortal("Al pasar a la página siguiente los resultados no cambiaron. "
                                       "Ajuste «res_siguiente».")
        raise CambioPortal("Se superó el máximo de páginas de resultados (2000).")

    # ------------------------------------------------------------ descarga (RF-SRI-04)
    def _descargador(self, fila, clave: str, selector: str, *, obligatorio: bool):
        from playwright.sync_api import Error as PWError

        def descargar() -> bytes | None:
            # Los comprobantes son «perezosos»: solo valen mientras la página siga mostrando su fila. Se comprueba
            # para no descargar por error el archivo de OTRO comprobante si se consumen fuera de orden.
            if clave not in self._texto_clave(fila):
                raise RuntimeError("El comprobante ya no está en la página: descargue cada uno mientras recorre los resultados.")
            enlace = fila.locator(selector)
            if enlace.count() == 0:
                if obligatorio:
                    self._diagnostico("cambio_portal")
                    raise CambioPortal(f"El comprobante no tiene el enlace de descarga del XML ({selector}). "
                                       "Ajuste «res_xml».")
                return None      # el RIDE (PDF) es opcional: no todos los comprobantes lo tienen
            self._pausa()
            try:
                with self.page.expect_download() as info:
                    enlace.first.click()
                d = info.value
                if d.failure():
                    raise PWError("descarga fallida")
                return Path(d.path()).read_bytes()
            except PWError:
                if self._visible(self.sel.captcha):
                    self._resolver_captcha("al descargar")
                self._revisar_sesion()
                if obligatorio:
                    raise PortalNoDisponible("No se pudo descargar el XML de un comprobante.") from None
                return None
        return descargar
