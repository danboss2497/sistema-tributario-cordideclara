"""Crea XML (y PDF) de ejemplo realistas en la carpeta ejemplos_xml/ para probar la carga manual de comprobantes.

    python -m scripts.generar_ejemplos_xml --ruc 1712345678001

Use el MISMO RUC que el del contribuyente registrado en la aplicación (el sistema rechaza comprobantes ajenos).
Los datos son inventados: las claves de acceso son válidas pero no existen en el SRI.
"""
import argparse
from datetime import date
from pathlib import Path

from app.modules.sri import ejemplos


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--ruc", required=True, help="RUC o cédula del contribuyente (comprador / sujeto retenido)")
    a.add_argument("--nombre", default="Contribuyente de Prueba")
    a.add_argument("--destino", default="ejemplos_xml")
    x = a.parse_args()
    d = Path(x.destino)
    d.mkdir(parents=True, exist_ok=True)
    prov = ("1790012345001", "Supermercados La Estrella S.A.")
    kw = dict(comprador_id=x.ruc, comprador_nombre=x.nombre)

    c1, xml = ejemplos.factura(emisor_ruc=prov[0], emisor_nombre=prov[1], fecha=date(2026, 11, 3), secuencial=12345,
                               estab="001", pto="002", lineas=[("Arroz 1 kg", 2, "1.25", 0), ("Aceite 1 L", 1, "3.50", 15),
                                                                ("Leche 1 L", 6, "1.10", 0)], **kw)
    (d / "factura_supermercado.xml").write_bytes(xml)
    (d / "factura_supermercado.pdf").write_bytes(ejemplos.ride_pdf([prov[1], "FACTURA 001-002-000012345", c1]))
    c2, xml = ejemplos.factura(emisor_ruc="1791234567001", emisor_nombre="Farmacias Cruz Azul S.A.", fecha=date(2026, 11, 2),
                               secuencial=4567, estab="002", pto="001",
                               lineas=[("Paracetamol 500 mg x 20", 2, "2.40", 0), ("Vitamina C", 1, "8.90", 15)], **kw)
    (d / "factura_farmacia.xml").write_bytes(xml)
    c3, xml = ejemplos.nota_credito(emisor_ruc=prov[0], emisor_nombre=prov[1], fecha=date(2026, 11, 10), secuencial=77,
                                    num_doc_modificado="001-002-000012345", fecha_modificado=date(2026, 11, 3),
                                    lineas=[("Aceite 1 L (devuelto)", 1, "3.50", 15)], estab="001", pto="002", **kw)
    (d / "nota_credito.xml").write_bytes(xml)
    c4, xml = ejemplos.retencion(emisor_ruc="1792345678001", emisor_nombre="Comercial Andina S.A.", fecha=date(2026, 11, 12),
                                 secuencial=2210, num_doc_sustento="003-001-000000555", fecha_sustento=date(2026, 11, 1),
                                 sujeto_id=x.ruc, sujeto_nombre=x.nombre,
                                 retenciones=[("1", "312", "200.00", "1.75"), ("2", "725", "30.00", "30")],
                                 estab="003", pto="001")
    (d / "retencion.xml").write_bytes(xml)
    print(f"Se crearon 4 XML (y 1 PDF) en {d.resolve()} para el RUC {x.ruc}.")
    print("Cárguelos en «Sincronización SRI, sección Cargar XML manualmente» (puede seleccionarlos todos a la vez).")


if __name__ == "__main__":
    main()
