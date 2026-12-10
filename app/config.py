"""Configuración central. Lee variables de entorno (y un .env sencillo si existe)."""
import logging
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _cargar_env() -> None:
    env = BASE_DIR / ".env"
    if env.exists():
        for linea in env.read_text(encoding="utf-8").splitlines():
            linea = linea.strip()
            if linea and not linea.startswith("#") and "=" in linea:
                k, v = linea.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_cargar_env()


def _ruta(valor: str) -> Path:
    r = Path(valor)
    return r if r.is_absolute() else (BASE_DIR / r).resolve()


def _opcion(nombre: str, permitidos: tuple[str, ...]) -> str:
    """Valor de una variable con opciones fijas; vacío o desconocido = la primera."""
    valor = os.getenv(nombre, "").strip().lower()
    return valor if valor in permitidos else permitidos[0]


class Secreto(str):
    """Texto secreto: su repr va enmascarado, para que no aparezca en trazas de error ni depuración."""
    def __repr__(self) -> str:
        return "'********'"


# Valores escritos en el repositorio: cualquiera los conoce y con ellos se podría falsificar una sesión.
CLAVES_PUBLICAS = ("", "clave-solo-para-desarrollo-cambiar-en-produccion",
                   "cambie-esta-clave-por-una-larga-y-aleatoria")


def clave_de_sesion(valor: str) -> str:
    """La SECRET_KEY del .env. Si falta o es la de ejemplo se usa una aleatoria: funciona, pero las sesiones se
    cierran al reiniciar."""
    if valor.strip() not in CLAVES_PUBLICAS:
        return valor
    logging.getLogger("config").warning("Falta SECRET_KEY en el archivo .env: se usa una temporal.")
    return secrets.token_urlsafe(48)


# Entornos: cambian valores por defecto y lo que se exige al arrancar, nunca la lógica del negocio.
#   desarrollo (por defecto) · pruebas (pytest: IA, SRI y OCR simulados, trabajos inmediatos) ·
#   demo (base de demostración local) · produccion (exige claves reales y cookies seguras: ver `problemas_de_produccion`)
ENTORNOS = ("desarrollo", "pruebas", "demo", "produccion")


class Settings:
    APP_NAME = "CordiDeclara"
    APP_ENV = _opcion("APP_ENV", ENTORNOS)
    SECRET_KEY_DEFINIDA = os.getenv("SECRET_KEY", "").strip() not in CLAVES_PUBLICAS
    SECRET_KEY = clave_de_sesion(os.getenv("SECRET_KEY", ""))
    DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'data' / 'app.db'}")
    SESSION_MAX_AGE = int(os.getenv("SESSION_MAX_AGE_MINUTES", "30")) * 60  # cierre por inactividad
    COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"  # true con HTTPS
    MAX_FAILED_ATTEMPTS = int(os.getenv("MAX_FAILED_ATTEMPTS", "5"))
    LOCK_MINUTES = int(os.getenv("LOCK_MINUTES", "15"))
    LOGIN_MAX_FALLOS_IP = int(os.getenv("LOGIN_MAX_FALLOS_IP", "20"))     # fallos por IP cada 10 minutos
    REGISTRO_MAX_POR_IP = int(os.getenv("REGISTRO_MAX_POR_IP", "10"))     # cuentas nuevas por IP cada hora
    # Clave(s) Fernet. Varias separadas por coma: la primera cifra, todas pueden descifrar (rotación).
    ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY", "")
    FILES_DIR = _ruta(os.getenv("FILES_DIR", "data/archivos"))
    BACKUP_DIR = _ruta(os.getenv("BACKUP_DIR", "respaldos"))
    # RF-SEG-05: respaldo automático mientras el servidor está encendido (0 = desactivado)
    RESPALDO_CADA_HORAS = max(0.0, float(os.getenv("RESPALDO_CADA_HORAS", "24")))
    RESPALDO_CONSERVAR = max(1, int(os.getenv("RESPALDO_CONSERVAR", "14")))

    # ---- Módulo SRI (Fase 2) ----
    SRI_PORTAL = os.getenv("SRI_PORTAL", "real").lower()                 # real | simulado
    SRI_SIMULADOR_URL = os.getenv("SRI_SIMULADOR_URL", "http://127.0.0.1:8100")
    SRI_HEADLESS = os.getenv("SRI_HEADLESS", "true").lower() != "false"  # false: se ve el navegador
    SRI_TIMEOUT_SEGUNDOS = int(os.getenv("SRI_TIMEOUT_SEGUNDOS", "30"))
    SRI_MAX_INTENTOS = int(os.getenv("SRI_MAX_INTENTOS", "3"))           # reintentos controlados (RF-SRI-07)
    SRI_REINTENTO_SEGUNDOS = float(os.getenv("SRI_REINTENTO_SEGUNDOS", "5"))  # pausa base; se duplica en cada intento
    SRI_ESPERA_MANUAL_SEGUNDOS = int(os.getenv("SRI_ESPERA_MANUAL_SEGUNDOS", "0"))  # con SRI_HEADLESS=false: tiempo para resolver el captcha
    SRI_SELECTORES_ARCHIVO = _ruta(os.getenv("SRI_SELECTORES_ARCHIVO", "config/sri_selectores.json"))
    SRI_DIAGNOSTICO = os.getenv("SRI_DIAGNOSTICO", "false").lower() == "true"  # guarda una captura si el portal cambia
    # Servicio web oficial de autorización (descarga por clave de acceso; no usa credenciales)
    SRI_WS_URL = os.getenv("SRI_WS_URL", "https://cel.sri.gob.ec/comprobantes-electronicos-ws/AutorizacionComprobantesOffline")
    SRI_WS_PAUSA_SEGUNDOS = max(0.0, float(os.getenv("SRI_WS_PAUSA_SEGUNDOS", "0.5")))  # entre consultas, para no saturar
    # Modo asistido (navegador visible): navegador instalado a usar, tiempo para actuar usted y pausa entre acciones
    SRI_NAVEGADOR = _opcion("SRI_NAVEGADOR", ("chrome", "msedge", "chromium"))
    SRI_ASISTIDO_ESPERA_SEGUNDOS = max(30, int(os.getenv("SRI_ASISTIDO_ESPERA_SEGUNDOS", "240")))
    SRI_PAUSA_SEGUNDOS = max(0.0, float(os.getenv("SRI_PAUSA_SEGUNDOS", "1.5")))
    SRI_TRABAJOS = os.getenv("SRI_TRABAJOS", "hilo")                     # hilo (segundo plano) | inmediato (pruebas)
    SRI_PLANIFICADOR = os.getenv("SRI_PLANIFICADOR", "true").lower() != "false"  # ejecuta las programaciones

    # ---- Módulo IA (Fase 3) ----
    # SECRETO: solo se usa en la cabecera Authorization hacia OpenAI. Nunca se muestra ni se registra.
    OPENAI_API_KEY = Secreto(os.getenv("OPENAI_API_KEY", "").strip().strip("\"'"))
    OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
    OPENAI_REASONING_EFFORT = os.getenv("OPENAI_REASONING_EFFORT", "").strip()  # vacío = no se envía
    IA_UMBRAL_CONFIANZA = min(1.0, max(0.0, float(os.getenv("IA_UMBRAL_CONFIANZA", "0.7"))))  # RF-IA-05
    # Sección 3 del PDF: lo que la IA ponga en estas categorías queda «Requiere revisión» (separadas por «;»).
    IA_CATEGORIAS_REVISION = os.getenv("IA_CATEGORIAS_REVISION", "Otros / No deducible")
    # Precios en USD por millón de tokens, «modelo:entrada:salida» separados por coma. Son una ESTIMACIÓN: verifíquelos.
    IA_PRECIOS = os.getenv("IA_PRECIOS", "gpt-4o-mini:0.15:0.60,gpt-5-nano:0.05:0.40,gpt-6-luna:0.10:0.50")
    IA_PRECIO_DESCONOCIDO = os.getenv("IA_PRECIO_DESCONOCIDO", "5:15")   # modelo sin precio: se asume caro (prudente)
    IA_LIMITE_MENSUAL_USD = float(os.getenv("IA_LIMITE_MENSUAL_USD", "1.00"))          # por usuario (RF-IA-08)
    IA_LIMITE_GLOBAL_MENSUAL_USD = float(os.getenv("IA_LIMITE_GLOBAL_MENSUAL_USD", "4.00"))  # todos los usuarios
    IA_TIMEOUT_SEGUNDOS = float(os.getenv("IA_TIMEOUT_SEGUNDOS", "30"))
    IA_MAX_INTENTOS = max(1, int(os.getenv("IA_MAX_INTENTOS", "3")))             # errores de la API (RF-IA-09)
    IA_REINTENTO_SEGUNDOS = float(os.getenv("IA_REINTENTO_SEGUNDOS", "2"))       # pausa base; se duplica
    IA_MAX_INTENTOS_RESPUESTA = max(1, int(os.getenv("IA_MAX_INTENTOS_RESPUESTA", "2")))  # JSON inválido (RF-IA-03)
    IA_MAX_SALIDA_TOKENS = int(os.getenv("IA_MAX_SALIDA_TOKENS", "4000"))
    IA_ITEMS_POR_PETICION = max(1, int(os.getenv("IA_ITEMS_POR_PETICION", "30")))
    IA_MAX_DOCUMENTOS_LOTE = max(1, int(os.getenv("IA_MAX_DOCUMENTOS_LOTE", "20")))
    IA_MAX_ITEMS_LOTE = max(1, int(os.getenv("IA_MAX_ITEMS_LOTE", "200")))
    IA_TRABAJOS = os.getenv("IA_TRABAJOS", "hilo")                               # hilo | inmediato (pruebas)

    # ---- Registro manual (Fase 4) ----
    # false = las facturas manuales solo pueden ser de venta (el PDF pide confirmar el alcance con el cliente)
    REG_PERMITIR_COMPRAS = os.getenv("REG_PERMITIR_COMPRAS", "true").lower() != "false"
    REG_ADJUNTO_MAX_MB = min(10.0, max(0.1, float(os.getenv("REG_ADJUNTO_MAX_MB", "5"))))  # 10 = tope del cifrado
    REG_EXCEL_MAX_MB = max(0.1, float(os.getenv("REG_EXCEL_MAX_MB", "2")))
    REG_EXCEL_MAX_FILAS = max(1, int(os.getenv("REG_EXCEL_MAX_FILAS", "1000")))

    # ---- Facturas escaneadas (Fase 4 parte 2, RF-OCR) ----
    # auto = texto del PDF y OCR local primero, la visión de OpenAI de respaldo | local = nunca OpenAI |
    # vision = las imágenes y los PDF escaneados van directo a la visión (un PDF con texto se sigue leyendo gratis)
    OCR_MOTOR = _opcion("OCR_MOTOR", ("auto", "local", "vision"))
    OCR_TESSERACT_CMD = os.getenv("OCR_TESSERACT_CMD", "").strip().strip("\"'")  # vacío = buscarlo | no = no usarlo
    OCR_TESSERACT_IDIOMA = os.getenv("OCR_TESSERACT_IDIOMA", "spa").strip()
    OCR_MAX_MB = min(10.0, max(0.1, float(os.getenv("OCR_MAX_MB", "5"))))          # 10 = tope del cifrado
    OCR_MAX_PAGINAS = max(1, int(os.getenv("OCR_MAX_PAGINAS", "3")))
    OCR_MAX_ARCHIVOS_LOTE = max(1, min(50, int(os.getenv("OCR_MAX_ARCHIVOS_LOTE", "10"))))
    # Topes de gasto de la visión (además de los límites mensuales IA_LIMITE_*). Son estimaciones.
    OCR_MAX_LLAMADAS_LOTE = max(0, int(os.getenv("OCR_MAX_LLAMADAS_LOTE", "10")))
    OCR_LIMITE_LOTE_USD = max(0.0, float(os.getenv("OCR_LIMITE_LOTE_USD", "0.05")))
    OCR_MAX_LLAMADAS_DIA = max(0, int(os.getenv("OCR_MAX_LLAMADAS_DIA", "30")))     # de todo el sistema
    OCR_LIMITE_DIARIO_USD = max(0.0, float(os.getenv("OCR_LIMITE_DIARIO_USD", "0.10")))
    OCR_DETALLE = _opcion("OCR_DETALLE", ("high", "low"))                          # low = unas 6 veces más barato
    OCR_LADO_MAXIMO = max(512, min(2048, int(os.getenv("OCR_LADO_MAXIMO", "1600"))))  # píxeles que se envían
    OCR_MAX_SALIDA_TOKENS = max(200, int(os.getenv("OCR_MAX_SALIDA_TOKENS", "2000")))
    OCR_TRABAJOS = os.getenv("OCR_TRABAJOS", "hilo")                               # hilo | inmediato (pruebas)


    @property
    def es_produccion(self) -> bool:
        return self.APP_ENV == "produccion"

    def problemas_de_produccion(self) -> list[str]:
        """Lo que impide arrancar con APP_ENV=produccion (en los demás entornos solo se avisa en el registro)."""
        problemas = []
        if not self.SECRET_KEY_DEFINIDA:
            problemas.append("Falta una SECRET_KEY propia (larga y aleatoria).")
        if not self.ENCRYPTION_KEY.strip():
            problemas.append("Falta ENCRYPTION_KEY: sin ella no se pueden cifrar credenciales ni archivos.")
        if not self.COOKIE_SECURE:
            problemas.append("COOKIE_SECURE debe ser true (la aplicación se publica con HTTPS).")
        if self.SRI_PORTAL != "real":
            problemas.append("SRI_PORTAL debe ser «real» en producción.")
        return problemas


settings = Settings()
