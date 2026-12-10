"""PDF sencillo de tablas (A4 horizontal) con las fuentes estándar de PDF, sin librerías externas.

Las tablas usan Courier (todas las letras miden igual), así las columnas se alinean sin medir cada fuente.
El texto largo se reparte en varias líneas: nunca se recorta.
"""
import textwrap
import zlib

ANCHO, ALTO, MARGEN = 842, 595, 32
UTIL = ANCHO - 2 * MARGEN
AVANCE = 0.6                 # ancho de una letra Courier respecto del tamaño
FUENTES = {"F1": "Helvetica", "F2": "Helvetica-Bold", "F3": "Courier", "F4": "Courier-Bold"}
SEPARACION = 2               # espacios entre columnas
TAMANO_MAXIMO, TAMANO_MINIMO = 8.0, 5.5


def _texto(s: str) -> bytes:
    """Cadena PDF en WinAnsi (cubre tildes y ñ); lo que no exista en esa tabla sale como «?»."""
    limpio = "".join(c if c.isprintable() else " " for c in s.replace("→", "->").replace("−", "-"))
    crudo = limpio.encode("cp1252", "replace")
    return crudo.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


class Documento:
    def __init__(self, titulo: str):
        self.titulo = titulo
        self.paginas: list[list[bytes]] = []
        self._nueva()

    def _nueva(self) -> None:
        self.paginas.append([])
        self.y = ALTO - MARGEN

    def _escribir(self, x: float, y: float, texto: str, fuente: str, tamano: float) -> None:
        self.paginas[-1].append(b"BT /%s %.2f Tf %.2f %.2f Td (%s) Tj ET"
                                % (fuente.encode(), tamano, x, y, _texto(texto)))

    def _linea(self, y: float, ancho: float) -> None:
        self.paginas[-1].append(b"0.5 w %.2f %.2f m %.2f %.2f l S" % (MARGEN, y, MARGEN + ancho, y))

    def parrafo(self, texto: str, tamano: float = 9, negrita: bool = False, antes: float = 0) -> None:
        self.y -= antes
        for linea in textwrap.wrap(texto, int(UTIL / (tamano * 0.55))) or [""]:
            if self.y - tamano < MARGEN + 14:
                self._nueva()
            self.y -= tamano * 1.35
            self._escribir(MARGEN, self.y, linea, "F2" if negrita else "F1", tamano)

    def tabla(self, encabezados: list[str], filas: list[list[str]], derecha: list[bool],
              total: list[str] | None = None) -> None:
        """`derecha[i]` alinea la columna i a la derecha (números), que además no se parte."""
        todas = filas + ([total] if total else [])
        anchos = []
        for i, nombre in enumerate(encabezados):
            contenido = max((len(f[i]) for f in todas), default=0)
            palabra = max(len(p) for p in nombre.split() or [""])
            if derecha[i]:
                anchos.append(max(contenido, palabra))
            else:
                anchos.append(max(min(contenido, 34), palabra, min(len(nombre), 12)))
        caben = lambda t: int(UTIL / (t * AVANCE))                                      # noqa: E731
        necesarias = lambda: sum(anchos) + SEPARACION * (len(anchos) - 1)               # noqa: E731
        # Si no cabe ni con la letra más pequeña, se angostan las columnas de texto más anchas.
        while necesarias() > caben(TAMANO_MINIMO):
            anchas = [i for i in range(len(anchos)) if not derecha[i] and anchos[i] > 8]
            if not anchas:
                break
            anchos[max(anchas, key=anchos.__getitem__)] -= 1
        tamano = min(TAMANO_MAXIMO, max(4.0, UTIL / (necesarias() * AVANCE)))
        alto = tamano * 1.3

        def partir(fila: list[str]) -> list[list[str]]:
            celdas = [textwrap.wrap(v, anchos[i]) or [""] for i, v in enumerate(fila)]
            return [[c[n] if n < len(c) else "" for c in celdas] for n in range(max(len(c) for c in celdas))]

        def dibujar(lineas: list[list[str]], fuente: str) -> None:
            for linea in lineas:
                self.y -= alto
                partes = [v.rjust(anchos[i]) if derecha[i] else v.ljust(anchos[i]) for i, v in enumerate(linea)]
                self._escribir(MARGEN, self.y, (" " * SEPARACION).join(partes), fuente, tamano)

        def cabecera() -> None:
            dibujar(partir(encabezados), "F4")
            self.y -= 3
            self._linea(self.y, necesarias() * tamano * AVANCE)

        cab = partir(encabezados)
        if self.y - alto * (len(cab) + 2) < MARGEN + 14:
            self._nueva()
        self.y -= 4
        cabecera()
        for n, fila in enumerate(todas):
            lineas = partir(fila)
            es_total = total is not None and n == len(todas) - 1
            if self.y - alto * len(lineas) - (5 if es_total else 0) < MARGEN + 14:
                self._nueva()
                cabecera()
            if es_total:
                self.y -= 3
                self._linea(self.y, necesarias() * tamano * AVANCE)
            dibujar(lineas, "F4" if es_total else "F3")

    def terminar(self) -> bytes:
        for n, pagina in enumerate(self.paginas, 1):
            self.paginas[n - 1] = pagina + [b"BT /F1 8 Tf %d %d Td (%s) Tj ET"
                                            % (MARGEN, MARGEN - 12, _texto(f"{self.titulo} · Página {n} de "
                                                                           f"{len(self.paginas)}"))]
        # Objetos: 1 catálogo, 2 árbol de páginas, 3..6 fuentes y luego página + contenido por cada hoja.
        primero = 3 + len(FUENTES)
        hojas = " ".join(f"{primero + 2 * i} 0 R" for i in range(len(self.paginas)))
        recursos = " ".join(f"/{nombre} {3 + i} 0 R" for i, nombre in enumerate(FUENTES))
        objetos = [b"<< /Type /Catalog /Pages 2 0 R >>",
                   f"<< /Type /Pages /Kids [{hojas}] /Count {len(self.paginas)} >>".encode()]
        objetos += [f"<< /Type /Font /Subtype /Type1 /BaseFont /{base} /Encoding /WinAnsiEncoding >>".encode()
                    for base in FUENTES.values()]
        for i, pagina in enumerate(self.paginas):
            contenido = zlib.compress(b"\n".join(pagina))
            objetos.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {ANCHO} {ALTO}] "
                           f"/Resources << /Font << {recursos} >> >> /Contents {primero + 2 * i + 1} 0 R >>".encode())
            objetos.append(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(contenido)
                           + contenido + b"\nendstream")
        salida = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        posiciones = []
        for numero, objeto in enumerate(objetos, 1):
            posiciones.append(len(salida))
            salida += b"%d 0 obj\n" % numero + objeto + b"\nendobj\n"
        indice = len(salida)
        salida += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)
        salida += b"".join(b"%010d 00000 n \n" % p for p in posiciones)
        salida += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objetos) + 1, indice)
        return bytes(salida)
