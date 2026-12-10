"""Base de DEMOSTRACIÓN (nunca la real): usuarios, un contribuyente y comprobantes de ejemplo de todo un año.

Sirve para capturas, para mostrar el sistema en clase y para las pruebas de interfaz (tests/ui). Usa su propia base
`data/demo.db` y su propia carpeta de archivos; no toca `data/app.db`, no llama a OpenAI ni al SRI.

    .\\.venv\\Scripts\\python.exe -m scripts.datos_demo          (crea o rehace la base de demostración)
    .\\.venv\\Scripts\\python.exe -m scripts.datos_demo CARPETA  (en otra carpeta; la usan las pruebas de interfaz)
    .\\.venv\\Scripts\\python.exe -m scripts.servidor_demo       (la abre en http://127.0.0.1:8010)

Usuarios (contraseña «Demo2026»): admin@cordideclara.demo, contador@cordideclara.demo, titular@cordideclara.demo.
"""
import os
import re
import shutil
import sys
from datetime import date
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
CLAVE_DEMO = "Demo2026"
# Clave Fernet fija y pública: solo cifra los archivos de esta base de demostración.
CIFRADO_DEMO = "ZGVtby1jb3JkaWRlY2xhcmEtc29sby1wYXJhLWRlbW8="


def preparar_entorno(carpeta: Path | None = None) -> Path:
    """Variables de entorno de la demostración. Se llama ANTES de importar la aplicación."""
    carpeta = carpeta or BASE / "data"
    carpeta.mkdir(parents=True, exist_ok=True)
    os.environ.update({
        "APP_ENV": "demo", "DATABASE_URL": f"sqlite:///{(carpeta / 'demo.db').as_posix()}",
        "FILES_DIR": str(carpeta / "demo_archivos"), "BACKUP_DIR": str(carpeta / "demo_respaldos"),
        "SECRET_KEY": "demo-cordideclara-solo-local", "ENCRYPTION_KEY": CIFRADO_DEMO,
        "RESPALDO_CADA_HORAS": "0", "SRI_PLANIFICADOR": "false", "SRI_TRABAJOS": "inmediato",
        "OPENAI_API_KEY": "", "IA_TRABAJOS": "inmediato", "OCR_TRABAJOS": "inmediato", "OCR_TESSERACT_CMD": "no",
        "LOGIN_MAX_FALLOS_IP": "100000", "REGISTRO_MAX_POR_IP": "100000",
    })
    return carpeta


# (proveedor RUC, razón social, [(descripción, cantidad, precio, IVA %)], palabra de la categoría)
COMPRAS = [
    ("1790012345001", "Supermercados La Estrella S.A.", [("Canasta de víveres", 1, "64.20", 0), ("Aceite de girasol 1 L", 2, "3.10", 15)], "Aliment"),
    ("1791234567001", "Farmacias Cordillera Cía. Ltda.", [("Consulta y medicinas", 1, "38.50", 0)], "Salud"),
    ("1792345678001", "Unidad Educativa Andina", [("Pensión escolar", 1, "120.00", 0)], "Educaci"),
    ("1793456789001", "Textiles del Valle S.A.", [("Uniforme escolar", 1, "42.00", 15)], "Vestim"),
    ("1794567890001", "Inmobiliaria Pichincha", [("Arriendo de vivienda", 1, "350.00", 0)], "Vivienda"),
    ("1795678901001", "Hostería Mitad del Mundo", [("Hospedaje dos noches", 1, "96.00", 15)], "Turismo"),
]


def _csrf(c, ruta: str = "/panel") -> str:
    return re.search(r'name="csrf" value="([^"]+)"', c.get(ruta).text).group(1)


def crear(carpeta: Path | None = None) -> None:
    carpeta = preparar_entorno(carpeta)
    for nombre in ("demo.db", "demo.db-wal", "demo.db-shm"):
        (carpeta / nombre).unlink(missing_ok=True)
    shutil.rmtree(carpeta / "demo_archivos", ignore_errors=True)

    from sqlalchemy import select
    from starlette.testclient import TestClient

    from app.database import SessionLocal
    from app.main import app
    from app.migraciones import aplicar_migraciones
    from app.models.documento import Documento
    from app.models.parametros import Categoria
    from app.models.usuario import Usuario
    from app.modules.sri import ejemplos
    from app.security import passwords

    aplicar_migraciones()
    with SessionLocal() as db:
        for nombre, correo, rol in (("Ana Administradora", "admin@cordideclara.demo", "administrador"),
                                    ("Daniel Contador", "contador@cordideclara.demo", "contador"),
                                    ("María Titular", "titular@cordideclara.demo", "contribuyente")):
            db.add(Usuario(nombre=nombre, correo=correo, hash_contrasena=passwords.hashear(CLAVE_DEMO), rol=rol))
        db.commit()

    with TestClient(app, follow_redirects=False) as c:
        c.post("/login", data={"correo": "contador@cordideclara.demo", "contrasena": CLAVE_DEMO, "csrf": _csrf(c, "/login")})
        r = c.post("/contribuyentes", data={"identificacion": "1712345678", "nombre": "María Fernanda Pérez",
                                            "tipo": "natural", "correo_titular": "titular@cordideclara.demo",
                                            "activo": "on", "csrf": _csrf(c)})
        cid = int(re.search(r"/contribuyentes/(\d+)/editar", r.headers["location"]).group(1))
        c.post("/contribuyentes", data={"identificacion": "1790098765001", "nombre": "Comercial Andina S.A.",
                                        "tipo": "juridica", "correo_titular": "", "activo": "on", "csrf": _csrf(c)})

        archivos, secuencial = [], 1000
        for mes in range(1, 12):
            for i, (ruc, razon, lineas, _cat) in enumerate(COMPRAS):
                if (mes + i) % 3 == 0 and i > 1:      # no todos los meses hay de todo
                    continue
                secuencial += 1
                clave, xml = ejemplos.factura(emisor_ruc=ruc, emisor_nombre=razon, comprador_id="1712345678",
                                              comprador_nombre="María Fernanda Pérez", fecha=date(2026, mes, 3 + i),
                                              secuencial=secuencial, estab="001", pto="002", lineas=lineas)
                archivos.append(("archivos", (f"{clave}.xml", xml, "application/xml")))
        for inicio in range(0, len(archivos), 20):
            c.post("/sincronizacion-sri/xml", data={"csrf": _csrf(c), "contribuyente_id": str(cid)},
                   files=archivos[inicio:inicio + 20])

        with SessionLocal() as db:
            categorias = {cat.nombre: cat.id for cat in db.scalars(select(Categoria))}
            docs = list(db.scalars(select(Documento).where(Documento.contribuyente_id == cid)))
        por_ruc = {ruc: palabra for ruc, _r, _l, palabra in COMPRAS}
        for n, d in enumerate(docs):
            palabra = por_ruc.get(d.emisor_ruc)
            cat_id = next((v for k, v in categorias.items() if palabra and palabra.lower() in k.lower()), None)
            if cat_id is None or n % 7 == 0:          # algunos quedan pendientes, para la cola del Panel
                continue
            c.post(f"/documentos/{d.id}/categoria", data={"categoria_id": str(cat_id), "csrf": _csrf(c)})
            if n % 3 == 0:
                c.post(f"/documentos/{d.id}/validar", data={"csrf": _csrf(c)})
    print(f"Base de demostración lista: {carpeta / 'demo.db'} ({len(docs)} comprobantes).")
    print(f"Usuarios: admin@, contador@ y titular@cordideclara.demo · contraseña {CLAVE_DEMO}")


if __name__ == "__main__":
    sys.exit(crear(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None))
