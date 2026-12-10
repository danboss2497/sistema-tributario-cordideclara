"""Prueba de carga (RNF §6.3: lotes de al menos 500 comprobantes sin interrumpir la operación).

    python -m scripts.prueba_de_carga            # 500 comprobantes por cada vía
    python -m scripts.prueba_de_carga 100        # otra cantidad

Usa una base TEMPORAL (no toca sus datos) y el SRI y OpenAI están SIMULADOS: no sale a Internet ni gasta crédito.
Levanta el servidor real, carga por «Cargar XML», por ZIP y por claves de acceso, clasifica con la cola de IA y,
mientras tanto, sigue usando la aplicación para medir cuánto tarda en responder.
"""
import io
import json
import os
import re
import secrets
import socket
import sys
import tempfile
import threading
import time
import zipfile
from datetime import date
from xml.sax.saxutils import escape

from cryptography.fernet import Fernet

_TMP = tempfile.mkdtemp(prefix="carga_")
os.environ.update({                                  # antes de importar la aplicación
    "DATABASE_URL": f"sqlite:///{_TMP}/carga.db", "FILES_DIR": f"{_TMP}/archivos", "BACKUP_DIR": f"{_TMP}/respaldos",
    "SECRET_KEY": secrets.token_urlsafe(48), "ENCRYPTION_KEY": Fernet.generate_key().decode(),
    "RESPALDO_CADA_HORAS": "0", "SRI_PLANIFICADOR": "false", "SRI_TRABAJOS": "hilo", "IA_TRABAJOS": "hilo",
    "OPENAI_API_KEY": "sk-simulada-no-sirve", "SRI_WS_PAUSA_SEGUNDOS": "0",
})

import httpx                                          # noqa: E402
import uvicorn                                        # noqa: E402
from sqlalchemy import func, select                   # noqa: E402

from app.database import SessionLocal                 # noqa: E402
from app.main import app                              # noqa: E402
from app.models.documento import Documento, Sincronizacion   # noqa: E402
from app.models.ia import ConsumoIA                   # noqa: E402
from app.modules.ia import cliente as cliente_ia      # noqa: E402
from app.modules.sri import ejemplos, servicio_web    # noqa: E402

RUC = "1790012345001"
CLIENTE = "1791234567001"
CONTRASENA = "Clave#Segura2026"


def _memoria_mb() -> float:
    """Máximo de memoria usado por este proceso (servidor y generador de datos juntos)."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Contadores(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "a", "b", "c", "d", "e", "f")]
        c = Contadores()
        c.cb = ctypes.sizeof(c)
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        leer = ctypes.WinDLL("psapi").GetProcessMemoryInfo
        leer.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        leer(kernel.GetCurrentProcess(), ctypes.byref(c), c.cb)
        return c.PeakWorkingSetSize / 1024 / 1024
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def _facturas(cantidad: int, inicio: int) -> list[tuple[str, bytes]]:
    return [ejemplos.factura(emisor_ruc=RUC, emisor_nombre="Supermercados La Estrella S.A.", comprador_id=CLIENTE,
                             comprador_nombre="Comercial de Carga", fecha=date(2026, 11, 3), secuencial=inicio + i,
                             lineas=[("Arroz 1 kg", 2, "1.25", 0), ("Aceite 1 L", 1, "3.50", 15)], con_sobre=False)
            for i in range(cantidad)]


def _ia_simulada(peticion: httpx.Request) -> httpx.Response:
    cuerpo = json.loads(peticion.content)
    categoria = cuerpo["text"]["format"]["schema"]["properties"]["items"]["items"]["properties"]["categoria"]["enum"][0]
    items = [{"n": i["n"], "categoria": categoria, "confianza": 0.95, "justificacion": "Simulada."}
             for i in json.loads(cuerpo["input"])["items"]]
    return httpx.Response(200, json={"status": "completed", "usage": {"input_tokens": 600, "output_tokens": 120},
                                     "output": [{"type": "message", "content": [
                                         {"type": "output_text", "text": json.dumps({"items": items})}]}]})


def _sri_simulado(xml_por_clave: dict[str, bytes]) -> None:
    def atender(peticion: httpx.Request) -> httpx.Response:
        clave = peticion.content.decode().split("<claveAccesoComprobante>")[1][:49]
        interior = (f"<autorizaciones><autorizacion><estado>AUTORIZADO</estado><numeroAutorizacion>{clave}"
                    f"</numeroAutorizacion><comprobante>{escape(xml_por_clave[clave].decode())}</comprobante>"
                    "</autorizacion></autorizaciones>")
        return httpx.Response(200, text=(
            '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>'
            f"<RespuestaAutorizacionComprobante>{interior}</RespuestaAutorizacionComprobante>"
            "</soap:Body></soap:Envelope>"))
    servicio_web.crear_cliente = lambda: httpx.Client(transport=httpx.MockTransport(atender))


def _servidor() -> tuple[uvicorn.Server, str]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]
    servidor = uvicorn.Server(uvicorn.Config(app, port=puerto, log_level="warning"))
    threading.Thread(target=servidor.run, daemon=True).start()
    while not servidor.started:
        time.sleep(0.05)
    return servidor, f"http://127.0.0.1:{puerto}"


def _csrf(c: httpx.Client, ruta: str) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', c.get(ruta).text).group(1)


class Uso:
    """Mientras corre un trabajo, otra persona sigue entrando (escribe en la bitácora) y mirando pantallas."""

    def __init__(self, base: str):
        self.base, self.tiempos, self.fallos = base, [], 0
        self._parar = threading.Event()
        self._hilo = threading.Thread(target=self._bucle, daemon=True)

    def _bucle(self) -> None:
        while not self._parar.is_set():
            inicio = time.monotonic()
            try:
                with httpx.Client(base_url=self.base, timeout=60) as c:
                    r = c.post("/login", data={"correo": "carga@ejemplo.com", "contrasena": CONTRASENA,
                                               "csrf": _csrf(c, "/login")})
                    if r.status_code != 303 or c.get("/panel").status_code != 200:
                        self.fallos += 1
            except Exception:                          # cualquier fallo cuenta como interrupción
                self.fallos += 1
            self.tiempos.append(time.monotonic() - inicio)
            self._parar.wait(0.3)

    def __enter__(self):
        self._hilo.start()
        return self

    def __exit__(self, *exc):
        self._parar.set()
        self._hilo.join(timeout=90)

    def resumen(self) -> str:
        ordenados = sorted(self.tiempos) or [0]
        return (f"{len(self.tiempos)} ingresos durante el proceso, {self.fallos} fallos, "
                f"mediana {ordenados[len(ordenados) // 2]:.2f} s, peor {ordenados[-1]:.2f} s")


def _esperar_sincronizacion() -> Sincronizacion:
    while True:
        with SessionLocal() as db:
            s = db.scalar(select(Sincronizacion).order_by(Sincronizacion.id.desc()))
        if s.estado not in ("en_cola", "en_curso"):
            return s
        time.sleep(0.2)


def _medir_carga(base: str, nombre: str, enviar) -> bool:
    inicio = time.monotonic()
    with Uso(base) as uso:
        r = enviar()
        recibido = time.monotonic() - inicio
        assert r.status_code == 303, f"{r.status_code} {r.text[:200]}"
        s = _esperar_sincronizacion()
    total = time.monotonic() - inicio
    print(f"\n{nombre}\n  respuesta de la pantalla: {recibido:.1f} s · terminado en {total:.1f} s "
          f"({s.descargados / total:.0f} por segundo)\n  {s.estado}: {s.descargados} guardados, {s.duplicados} "
          f"duplicados, {s.errores} errores\n  {uso.resumen()}")
    return s.estado == "completada" and uso.fallos == 0


def _contar(*condiciones) -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(Documento).where(*condiciones))


def main(cantidad: int) -> int:
    cliente_ia.TRANSPORTE = httpx.MockTransport(_ia_simulada)
    servidor, base = _servidor()
    c = httpx.Client(base_url=base, timeout=300)
    c.post("/registro", data={"nombre": "Prueba de carga", "correo": "carga@ejemplo.com", "contrasena": CONTRASENA,
                              "confirmar": CONTRASENA, "csrf": _csrf(c, "/registro")})
    c.post("/contribuyentes", data={"identificacion": CLIENTE, "nombre": "Comercial de Carga", "tipo": "juridica",
                                    "activo": "on", "csrf": _csrf(c, "/contribuyentes/nuevo")})
    token = _csrf(c, "/sincronizacion-sri")
    datos = {"csrf": token, "contribuyente_id": "1"}
    bien = []

    sueltos = [("archivos", (f"{clave}.xml", xml)) for clave, xml in _facturas(cantidad, 1)]
    bien.append(_medir_carga(base, f"1) Cargar XML: {cantidad} archivos",
                             lambda: c.post("/sincronizacion-sri/xml", data=datos, files=sueltos)))

    paquete = io.BytesIO()
    with zipfile.ZipFile(paquete, "w", zipfile.ZIP_DEFLATED) as z:
        for clave, xml in _facturas(cantidad, 100_001):
            z.writestr(f"{clave}.xml", xml)
    bien.append(_medir_carga(base, f"2) Cargar un ZIP con {cantidad} XML", lambda: c.post(
        "/sincronizacion-sri/xml", data=datos, files=[("archivos", ("lote.zip", paquete.getvalue()))])))

    por_clave = dict(_facturas(cantidad, 200_001))
    _sri_simulado(por_clave)
    bien.append(_medir_carga(base, f"3) Descargar por claves de acceso: {cantidad} claves (SRI simulado)", lambda: c.post(
        "/sincronizacion-sri/claves", data={**datos, "claves": "\n".join(por_clave)})))
    print(f"  con el SRI real se suma la pausa de cortesía (0,5 s por clave ≈ {cantidad * 0.5 / 60:.0f} min) "
          "y lo que tarde el SRI")

    inicio, lotes = time.monotonic(), 0
    clasificados = Documento.estado == "clasificado"
    with Uso(base) as uso:
        while _contar(clasificados) < cantidad:
            antes = _contar(clasificados)
            c.post("/ia/clasificar-pendientes", data={"csrf": _csrf(c, "/panel")})
            lotes += 1
            limite = time.monotonic() + 60
            while _contar(clasificados) < antes + 20 and time.monotonic() < limite:
                time.sleep(0.1)
            if _contar(clasificados) == antes:
                break
    hechos = _contar(clasificados)
    with SessionLocal() as db:
        llamadas = db.scalar(select(func.count()).select_from(ConsumoIA))
    print(f"\n4) Cola de IA (OpenAI simulado)\n  {hechos} clasificados en {lotes} lotes de 20 y "
          f"{time.monotonic() - inicio:.1f} s · {llamadas} llamadas simuladas\n  {uso.resumen()}")
    bien.append(hechos >= cantidad and uso.fallos == 0)

    print(f"\n5) Pantallas con {_contar()} documentos")
    for ruta in ("/panel", "/documentos", "/documentos?pagina=10", "/reportes?tipo=gastos",
                 "/reportes?tipo=inconsistencias", "/reportes/exportar/xlsx?tipo=gastos",
                 "/reportes/exportar/pdf?tipo=gastos"):
        inicio = time.monotonic()
        r = c.get(ruta)
        print(f"  {time.monotonic() - inicio:6.2f} s  {r.status_code}  {ruta}")
        bien.append(r.status_code == 200)

    print(f"\nMemoria máxima del proceso: {_memoria_mb():.0f} MB")
    print("RESULTADO:", "CORRECTO" if all(bien) else "HAY FALLOS (ver arriba)")
    servidor.should_exit = True
    return 0 if all(bien) else 1


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 500))
