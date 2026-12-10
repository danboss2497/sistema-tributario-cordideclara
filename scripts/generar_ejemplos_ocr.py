"""Crea facturas SINTÉTICAS (datos inventados) para probar «Facturas escaneadas», en la carpeta ejemplos_ocr/.

    python -m scripts.generar_ejemplos_ocr --ruc 1712345678001 --nombre "Su Contribuyente"

Use el MISMO RUC que el del contribuyente registrado (aparece como cliente de la factura). Genera:
  factura_texto.pdf        PDF con texto: se lee GRATIS, sin IA.
  factura_foto.jpg / .png  imagen: necesita Tesseract (gratis) o la visión de OpenAI (de pago).
  factura_escaneada.pdf    PDF que solo contiene la imagen.
  mala_borrosa.jpg, mala_oscura.jpg, mala_en_blanco.png, mala_pequena.jpg   deben rechazarse sin gastar nada.
"""
import argparse
import io
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from app.modules.sri import clave_acceso as ca
from app.modules.sri import ejemplos

CENTAVO = Decimal("0.01")


@dataclass
class FacturaSintetica:
    ruc: str = "1790012345001"
    razon: str = "Supermercados La Estrella S.A."
    cliente_id: str = "1712345678001"
    cliente: str = "Contribuyente de Prueba"
    fecha: date = date(2026, 11, 3)
    secuencial: int = 12345
    lineas: list = field(default_factory=lambda: [("Arroz 1 kg", "2", "1.25"), ("Aceite 1 L", "1", "3.50"),
                                                  ("Leche entera 1 L", "6", "1.10")])
    tarifa: int = 15
    forma_pago: str = "Tarjeta de debito"

    @property
    def numero(self) -> str:
        return f"001-002-{self.secuencial:09d}"

    @property
    def clave(self) -> str:
        return ca.generar(self.fecha, "factura", self.ruc, "001002", self.secuencial)

    def subtotales(self) -> list[Decimal]:
        return [(Decimal(c) * Decimal(p)).quantize(CENTAVO, rounding=ROUND_HALF_UP) for _, c, p in self.lineas]

    @property
    def subtotal(self) -> Decimal:
        return sum(self.subtotales(), Decimal("0.00"))

    @property
    def iva(self) -> Decimal:
        return (self.subtotal * self.tarifa / 100).quantize(CENTAVO, rounding=ROUND_HALF_UP)

    @property
    def total(self) -> Decimal:
        return self.subtotal + self.iva

    def renglones(self) -> list[str]:
        return [self.razon, f"R.U.C.: {self.ruc}", f"FACTURA No. {self.numero}",
                "NUMERO DE AUTORIZACION / CLAVE DE ACCESO", self.clave,
                f"Fecha de emision: {self.fecha:%d/%m/%Y}",
                f"Cliente: {self.cliente}", f"Identificacion: {self.cliente_id}",
                "Cant. Descripcion P.Unit Subtotal",
                *[f"{c} {d} {Decimal(p):.2f} {s:.2f}" for (d, c, p), s in zip(self.lineas, self.subtotales())],
                f"SUBTOTAL SIN IMPUESTOS {self.subtotal:.2f}", f"IVA {self.tarifa}% {self.iva:.2f}",
                f"VALOR TOTAL {self.total:.2f}", f"Forma de pago: {self.forma_pago}",
                "DOCUMENTO DE EJEMPLO - SIN VALOR TRIBUTARIO"]


def imagen(f: FacturaSintetica, ancho: int = 1240, alto: int = 1754) -> Image.Image:
    """La factura dibujada como si fuera una hoja escaneada."""
    hoja = Image.new("RGB", (1240, 1754), "white")
    lapiz = ImageDraw.Draw(hoja)
    normal, pequena = ImageFont.load_default(size=30), ImageFont.load_default(size=21)
    y = 70
    for renglon in f.renglones():
        fuente = pequena if renglon == f.clave else normal
        lapiz.text((60, y), renglon, fill="black", font=fuente)
        y += 52
    return hoja if (ancho, alto) == hoja.size else hoja.resize((ancho, alto))


def en_bytes(img: Image.Image, formato: str = "PNG") -> bytes:
    salida = io.BytesIO()
    img.save(salida, formato, **({"quality": 90} if formato == "JPEG" else {}))
    return salida.getvalue()


def pdf_con_texto(f: FacturaSintetica) -> bytes:
    return ejemplos.ride_pdf(f.renglones())


def pdf_de_imagen(f: FacturaSintetica, paginas: int = 1) -> bytes:
    hojas = [imagen(f) for _ in range(paginas)]
    salida = io.BytesIO()
    hojas[0].save(salida, "PDF", resolution=150, save_all=True, append_images=hojas[1:])
    return salida.getvalue()


def malas(f: FacturaSintetica) -> dict[str, bytes]:
    buena = imagen(f)
    return {
        "mala_borrosa.jpg": en_bytes(buena.filter(ImageFilter.GaussianBlur(9)), "JPEG"),
        "mala_oscura.jpg": en_bytes(ImageEnhance.Brightness(buena).enhance(0.12), "JPEG"),
        "mala_en_blanco.png": en_bytes(Image.new("RGB", (1240, 1754), "white")),
        "mala_pequena.jpg": en_bytes(buena.resize((240, 340)), "JPEG"),
    }


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--ruc", default=FacturaSintetica.cliente_id, help="RUC o cédula del contribuyente (cliente)")
    a.add_argument("--nombre", default=FacturaSintetica.cliente)
    a.add_argument("--destino", default="ejemplos_ocr")
    x = a.parse_args()
    destino = Path(x.destino)
    destino.mkdir(parents=True, exist_ok=True)

    def factura(secuencial: int) -> FacturaSintetica:
        return FacturaSintetica(cliente_id=x.ruc, cliente=x.nombre, secuencial=secuencial)

    archivos = {"factura_texto.pdf": pdf_con_texto(factura(12345)),
                "factura_foto.jpg": en_bytes(imagen(factura(12346)), "JPEG"),
                "factura_foto.png": en_bytes(imagen(factura(12347))),
                "factura_escaneada.pdf": pdf_de_imagen(factura(12348)), **malas(factura(12349))}
    for nombre, contenido in archivos.items():
        (destino / nombre).write_bytes(contenido)
    print(f"{len(archivos)} archivos creados en {destino.resolve()}")


if __name__ == "__main__":
    main()
