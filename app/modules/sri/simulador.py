"""Portal del SRI SIMULADO, solo para pruebas y demostraciones. NO es el SRI ni se conecta a él.

Imita el flujo que usa el adaptador: inicio de sesión → consulta de comprobantes recibidos (año, mes, día, tipo) →
tabla paginada con enlaces XML/PDF. Permite provocar los problemas que el sistema debe tolerar: captcha, credenciales
incorrectas, sesión que expira, errores 503 y cambios en el portal.

Uso manual:  python -m scripts.portal_simulado --ruc 1712345678001   (usuario «demo», clave «demo»)
"""
import html
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from app.modules.sri import ejemplos

TIPOS = {"compras": "Factura", "retenciones": "Comprobante de Retención", "notas_credito": "Nota de Crédito"}


@dataclass
class DocSimulado:
    clave: str
    tipo: str            # compras | retenciones | notas_credito
    fecha: date
    xml: bytes
    pdf: bytes | None = None


class SimuladorSRI:
    def __init__(self, documentos: list[DocSimulado], *, usuarios: dict[str, str] | None = None, por_pagina: int = 10,
                 captcha_login: bool = False, captcha_busqueda: bool = False, expirar_sesion_en_busqueda: int | None = None,
                 fallos_503: int = 0, portal_cambiado: bool = False, demora_s: float = 0.0, host: str = "127.0.0.1",
                 puerto: int = 0, captcha_rechazado: bool = False, rechazo_con_vacio: bool = False):
        self.documentos = documentos
        self.usuarios = usuarios if usuarios is not None else {"demo": "demo"}
        self.por_pagina = por_pagina
        self.captcha_login = captcha_login
        self.captcha_busqueda = captcha_busqueda
        self.expirar_sesion_en_busqueda = expirar_sesion_en_busqueda   # tras N consultas, cierra la sesión una vez
        self.fallos_503 = fallos_503                                    # las primeras N consultas devuelven 503
        self.portal_cambiado = portal_cambiado                          # el botón «Buscar» cambia de identificador
        self.demora_s = demora_s
        self.captcha_rechazado = captcha_rechazado                      # el reCAPTCHA invisible rechaza la consulta
        self.rechazo_con_vacio = rechazo_con_vacio                      # como el SRI real: rechazo + tabla vacía
        self.sesiones: set[str] = set()
        self.logins = self.busquedas = self.descargas = self.logins_fallidos = 0
        self._lock = threading.Lock()
        simulador = self

        class Manejador(BaseHTTPRequestHandler):
            def log_message(self, *a):   # silencioso
                pass

            def do_GET(self):
                simulador._atender(self, "GET")

            def do_POST(self):
                simulador._atender(self, "POST")

        self._servidor = ThreadingHTTPServer((host, puerto), Manejador)
        self._servidor.daemon_threads = True
        self._hilo: threading.Thread | None = None

    # ------------------------------------------------------------ ciclo de vida
    @property
    def url(self) -> str:
        h, p = self._servidor.server_address[:2]
        return f"http://{h}:{p}"

    def iniciar(self) -> "SimuladorSRI":
        self._hilo = threading.Thread(target=self._servidor.serve_forever, daemon=True, name="portal-simulado")
        self._hilo.start()
        return self

    def detener(self) -> None:
        self._servidor.shutdown()
        self._servidor.server_close()

    def __enter__(self):
        return self.iniciar()

    def __exit__(self, *exc):
        self.detener()

    def resolver_captcha(self) -> None:
        """Simula que la persona resolvió el captcha."""
        self.captcha_login = self.captcha_busqueda = False

    # ------------------------------------------------------------ HTTP
    def _responder(self, m, codigo: int, cuerpo: bytes | str, tipo="text/html; charset=utf-8", extra=None):
        if isinstance(cuerpo, str):
            cuerpo = cuerpo.encode("utf-8")
        m.send_response(codigo)
        m.send_header("Content-Type", tipo)
        m.send_header("Content-Length", str(len(cuerpo)))
        for k, v in (extra or {}).items():
            m.send_header(k, v)
        m.end_headers()
        m.wfile.write(cuerpo)

    def _redirigir(self, m, destino: str, extra=None):
        self._responder(m, 303, b"", extra={"Location": destino, **(extra or {})})

    def _sesion(self, m) -> str | None:
        for parte in (m.headers.get("Cookie") or "").split(";"):
            k, _, v = parte.strip().partition("=")
            if k == "sid" and v in self.sesiones:
                return v
        return None

    def _atender(self, m, metodo: str):
        if self.demora_s:
            time.sleep(self.demora_s)
        u = urlparse(m.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/login" and metodo == "GET":
                return self._login(m)
            if u.path == "/login" and metodo == "POST":
                n = int(m.headers.get("Content-Length") or 0)
                return self._login_post(m, {k: v[0] for k, v in parse_qs(m.rfile.read(n).decode()).items()})
            if u.path == "/captcha-estado":
                return self._responder(m, 200, "pendiente" if (self.captcha_login or self.captcha_busqueda) else "resuelto",
                                       "text/plain")
            if u.path == "/inicio":
                return self._inicio(m)
            if u.path == "/recibidos":
                return self._recibidos(m, q)
            if u.path.startswith("/descargar/"):
                return self._descargar(m, u.path)
            if u.path == "/":
                return self._redirigir(m, "/login")
            self._responder(m, 404, "No encontrado")
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _pagina(self, titulo: str, cuerpo: str) -> str:
        return (f"<!doctype html><html lang='es'><head><meta charset='utf-8'><title>{titulo} · SRI simulado</title></head>"
                f"<body style='font-family:sans-serif;margin:2rem'><p style='background:#fef3c7;padding:.5rem'>"
                f"PORTAL SIMULADO para pruebas — no es el SRI.</p><h1>{titulo}</h1>{cuerpo}</body></html>")

    def _captcha_html(self) -> str:
        return ("<div id='captcha' class='g-recaptcha' style='border:1px solid #888;padding:1rem;width:300px'>"
                "Verificación: no soy un robot (simulado)</div>"
                "<script>(function c(){fetch('/captcha-estado').then(function(r){return r.text()}).then(function(t){"
                "var e=document.getElementById('captcha');if(t==='resuelto'){if(e)e.remove();}else{setTimeout(c,300);}});})();"
                "</script>")

    def _login(self, m, error: bool = False):
        cuerpo = ("<form method='post' action='/login'><label>Usuario <input id='usuario' name='usuario'></label><br>"
                  "<label>Clave <input id='password' name='password' type='password'></label><br>"
                  + (self._captcha_html() if self.captcha_login else "")
                  + "<button id='btn-login' type='submit'>Ingresar</button></form>"
                  + ("<p id='error-login' style='color:#b91c1c'>Usuario o clave incorrectos.</p>" if error else ""))
        self._responder(m, 200, self._pagina("Iniciar sesión", cuerpo))

    def _login_post(self, m, datos: dict):
        with self._lock:
            ok = self.usuarios.get(datos.get("usuario", "")) == datos.get("password") and not self.captcha_login
            if not ok and self.captcha_login:
                return self._login(m)
            if not ok:
                self.logins_fallidos += 1
                return self._login(m, error=True)
            self.logins += 1
            sid = secrets.token_hex(8)
            self.sesiones.add(sid)
        self._redirigir(m, "/inicio", {"Set-Cookie": f"sid={sid}; Path=/; HttpOnly"})

    def _inicio(self, m):
        if not self._sesion(m):
            return self._redirigir(m, "/login")
        self._responder(m, 200, self._pagina("Inicio", "<p id='bienvenida'>Bienvenido al portal simulado.</p>"
                                                       "<a href='/recibidos'>Comprobantes recibidos</a>"))

    def _filtrar(self, q: dict) -> list[DocSimulado]:
        try:
            anio, mes, dia = int(q.get("anio", 0)), int(q.get("mes", 0)), int(q.get("dia", 0))
        except ValueError:
            return []
        tipo = q.get("tipo", "")
        return [d for d in self.documentos if d.tipo == tipo and d.fecha.year == anio
                and (mes == 0 or d.fecha.month == mes) and (dia == 0 or d.fecha.day == dia)]

    def _recibidos(self, m, q: dict):
        sid = self._sesion(m)
        if not sid:
            return self._redirigir(m, "/login")
        if q.get("buscar") or q.get("pagina"):
            with self._lock:
                self.busquedas += 1
                n = self.busquedas
            if n <= self.fallos_503:
                return self._responder(m, 503, "Servicio no disponible")
            if self.expirar_sesion_en_busqueda and n == self.expirar_sesion_en_busqueda:
                self.sesiones.discard(sid)
                return self._redirigir(m, "/login")
        anio = html.escape(q.get("anio", "2026"))
        selectores = ("<form method='get' action='/recibidos'>"
                      "<label>Año <select id='anio' name='anio'>"
                      + "".join(f"<option value='{a}' {'selected' if str(a) == anio else ''}>{a}</option>" for a in range(2030, 2018, -1))
                      + "</select></label> <label>Mes <select id='mes' name='mes'><option value='0'>Todos</option>"
                      + "".join(f"<option value='{i}' {'selected' if str(i) == q.get('mes') else ''}>{i}</option>" for i in range(1, 13))
                      + "</select></label> <label>Día <select id='dia' name='dia'><option value='0'>Todos</option>"
                      + "".join(f"<option value='{i}'>{i}</option>" for i in range(1, 32))
                      + "</select></label> <label>Tipo <select id='tipo' name='tipo'>"
                      + "".join(f"<option value='{k}' {'selected' if k == q.get('tipo') else ''}>{v}</option>" for k, v in TIPOS.items())
                      + "</select></label> <input type='hidden' name='buscar' value='1'>"
                      + (self._captcha_html() if self.captcha_busqueda else "")
                      + f"<button id='{'btn-consultar' if self.portal_cambiado else 'btn-buscar'}' type='submit'>Buscar</button></form>")
        cuerpo = selectores
        if q.get("buscar") and self.captcha_rechazado:
            cuerpo += "<p id='captcha-rechazado'>Captcha incorrecta</p>"
            if self.rechazo_con_vacio:
                cuerpo += "<p id='sin-resultados'>No existen datos para la consulta.</p>"
        elif q.get("buscar") and not self.captcha_busqueda:
            docs = self._filtrar(q)
            if not docs:
                cuerpo += "<p id='sin-resultados'>No existen datos para la consulta.</p>"
            else:
                pagina = max(1, int(q.get("pagina", 1)) if q.get("pagina", "1").isdigit() else 1)
                trozo = docs[(pagina - 1) * self.por_pagina: pagina * self.por_pagina]
                cuerpo += ("<table id='tabla-resultados' border='1'><thead><tr><th>#</th><th>Clave de acceso</th><th>Emisor</th>"
                           "<th>Fecha</th><th>Archivos</th></tr></thead><tbody>")
                for i, d in enumerate(trozo, (pagina - 1) * self.por_pagina + 1):
                    pdf = f" <a class='pdf' href='/descargar/pdf/{d.clave}'>PDF</a>" if d.pdf else ""
                    cuerpo += (f"<tr><td>{i}</td><td class='clave'>{d.clave}</td><td>{TIPOS[d.tipo]}</td>"
                               f"<td class='fecha'>{d.fecha:%d/%m/%Y}</td>"
                               f"<td><a class='xml' href='/descargar/xml/{d.clave}'>XML</a>{pdf}</td></tr>")
                cuerpo += "</tbody></table>"
                if pagina * self.por_pagina < len(docs):
                    sig = {**q, "pagina": str(pagina + 1)}
                    href = "/recibidos?" + "&".join(f"{k}={html.escape(v)}" for k, v in sig.items())
                    cuerpo += f"<p><a id='siguiente' href='{href}'>Siguiente</a></p>"
        self._responder(m, 200, self._pagina("Comprobantes recibidos", cuerpo))

    def _descargar(self, m, ruta: str):
        if not self._sesion(m):
            return self._redirigir(m, "/login")
        _, _, formato, clave = ruta.split("/", 3)
        doc = next((d for d in self.documentos if d.clave == clave), None)
        contenido = None if doc is None else (doc.xml if formato == "xml" else doc.pdf)
        if contenido is None:
            return self._responder(m, 404, "No encontrado")
        with self._lock:
            self.descargas += 1
        tipo = "text/xml" if formato == "xml" else "application/pdf"
        self._responder(m, 200, contenido, tipo, {"Content-Disposition": f'attachment; filename="{clave}.{formato}"'})


# ---------------------------------------------------------------------------- datos de demostración
def documentos_demo(ruc_contribuyente: str, nombre: str = "Contribuyente de Prueba", cantidad: int = 30,
                    anio: int = 2026, mes: int = 11, con_ride: bool = True) -> list[DocSimulado]:
    """Facturas de compra de proveedores inventados (y, si cantidad ≥ 6, algunas retenciones y notas de crédito)."""
    proveedores = [("1790012345001", "Supermercados La Estrella S.A."), ("1791234567001", "Farmacias Cruz Azul S.A."),
                   ("1792345678001", "Librería Central Cía. Ltda."), ("1793456789001", "Hotel Mirador S.A."),
                   ("1794567890001", "Ferretería El Tornillo")]
    docs: list[DocSimulado] = []
    facturas = []
    for i in range(1, cantidad + 1):
        ruc, razon = proveedores[i % len(proveedores)]
        fecha = date(anio, mes, min(28, 1 + (i * 3) % 28))
        lineas = [(f"Producto {i}-A", 1 + i % 3, f"{2 + (i % 7)}.50", 15 if i % 4 else 0),
                  (f"Producto {i}-B", 1, f"{1 + (i % 5)}.25", 0)]
        sec = 1000 + i
        clave, xml = ejemplos.factura(emisor_ruc=ruc, emisor_nombre=razon, comprador_id=ruc_contribuyente,
                                      comprador_nombre=nombre, fecha=fecha, secuencial=sec, lineas=lineas,
                                      estab="001", pto="002")
        pdf = ejemplos.ride_pdf([razon, f"Factura 001-002-{sec:09d}", clave]) if con_ride and i % 3 else None
        docs.append(DocSimulado(clave, "compras", fecha, xml, pdf))
        facturas.append((ruc, razon, f"001-002-{sec:09d}", fecha))
    if cantidad >= 6:
        ruc, razon, numero, fecha_f = facturas[0]
        clave, xml = ejemplos.nota_credito(emisor_ruc=ruc, emisor_nombre=razon, comprador_id=ruc_contribuyente,
                                           comprador_nombre=nombre, fecha=date(anio, mes, 28), secuencial=77,
                                           num_doc_modificado=numero, fecha_modificado=fecha_f,
                                           lineas=[("Producto 1-A (devuelto)", 1, "2.50", 15)], estab="001", pto="002")
        docs.append(DocSimulado(clave, "notas_credito", date(anio, mes, 28), xml, None))
        ruc, razon, numero, fecha_f = facturas[1]
        clave, xml = ejemplos.retencion(emisor_ruc=ruc, emisor_nombre=razon, sujeto_id=ruc_contribuyente,
                                        sujeto_nombre=nombre, fecha=date(anio, mes, 20), secuencial=55,
                                        num_doc_sustento=numero, fecha_sustento=fecha_f,
                                        retenciones=[("1", "312", "100.00", "1.75"), ("2", "725", "15.00", "30")],
                                        estab="001", pto="002")
        docs.append(DocSimulado(clave, "retenciones", date(anio, mes, 20), xml, None))
    return docs
