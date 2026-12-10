"""RF-SEG-03: texto y versión del consentimiento. Si cambia el texto, suba VERSION."""
import hashlib

VERSION = "1.1"
TEXTO = (
    "Autorizo de forma libre y expresa el tratamiento de mis datos personales y tributarios, y el "
    "almacenamiento cifrado de mi usuario y clave del portal del SRI, con la única finalidad de descargar "
    "y organizar mis comprobantes electrónicos. "
    "Conozco que, para leer facturas escaneadas y clasificar gastos, imágenes de mis facturas (con los datos "
    "personales que muestren) y datos de mis comprobantes pueden enviarse a OpenAI, un proveedor externo de "
    "inteligencia artificial; la clave del SRI nunca se le envía. Puedo revocar esta autorización, y solicitar la "
    "exportación o eliminación de mis datos y credenciales, en cualquier momento."
)
HUELLA = hashlib.sha256(TEXTO.encode("utf-8")).hexdigest()
