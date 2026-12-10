"""XML (y RIDE en PDF) de ejemplo con la estructura real de los comprobantes del SRI.

Sirven para probar el flujo completo sin el portal: las pruebas automáticas, el portal simulado y la carpeta
`ejemplos_xml/` (scripts/generar_ejemplos_xml.py). Los datos son inventados; las claves de acceso son válidas
(dígito verificador módulo 11) pero NO existen en el SRI.
"""
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from xml.sax.saxutils import escape

from app.modules.sri import clave_acceso as ca

CODIGO_PORCENTAJE_IVA = {Decimal("0"): "0", Decimal("5"): "5", Decimal("12"): "2", Decimal("14"): "3", Decimal("15"): "4"}
Q2 = Decimal("0.01")

# (descripción, cantidad, precio unitario, tarifa de IVA en %)
Linea = tuple[str, "Decimal | int | str", "Decimal | str", "Decimal | int | str"]

_FIRMA = ('<ds:Signature xmlns:ds="http://www.w3.org/2000/09/xmldsig#" Id="Signature000000"><ds:SignedInfo>'
          '<ds:CanonicalizationMethod Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315"/>'
          '</ds:SignedInfo><ds:SignatureValue>ZmlybWEtZGUtZWplbXBsbw==</ds:SignatureValue></ds:Signature>')


def _d(v) -> Decimal:
    return Decimal(str(v))


def _m(v: Decimal) -> str:
    return str(v.quantize(Q2, rounding=ROUND_HALF_UP))


def _calcular(lineas: list[Linea]):
    """Devuelve (detalles, base total, {tarifa: (base, iva)}, iva total)."""
    detalles, por_tarifa = [], {}
    for i, (desc, cant, precio, tarifa) in enumerate(lineas, 1):
        cant, precio, tarifa = _d(cant), _d(precio), _d(tarifa)
        base = (cant * precio).quantize(Q2, rounding=ROUND_HALF_UP)
        iva = (base * tarifa / 100).quantize(Q2, rounding=ROUND_HALF_UP)
        b, v = por_tarifa.get(tarifa, (Decimal(0), Decimal(0)))
        por_tarifa[tarifa] = (b + base, v + iva)
        detalles.append((i, desc, cant, precio, base, tarifa, iva))
    base_total = sum((b for b, _ in por_tarifa.values()), Decimal(0))
    iva_total = sum((v for _, v in por_tarifa.values()), Decimal(0))
    return detalles, base_total, por_tarifa, iva_total


def _info_tributaria(clave, cod_doc, ruc, razon, comercial, estab, pto, sec, ambiente, direccion):
    return (f"<infoTributaria><ambiente>{ambiente}</ambiente><tipoEmision>1</tipoEmision>"
            f"<razonSocial>{escape(razon)}</razonSocial><nombreComercial>{escape(comercial or razon)}</nombreComercial>"
            f"<ruc>{ruc}</ruc><claveAcceso>{clave}</claveAcceso><codDoc>{cod_doc}</codDoc><estab>{estab}</estab>"
            f"<ptoEmi>{pto}</ptoEmi><secuencial>{sec:09d}</secuencial><dirMatriz>{escape(direccion)}</dirMatriz>"
            "</infoTributaria>")


def _detalles_xml(detalles, tag_codigo="codigoPrincipal"):
    out = "<detalles>"
    for i, desc, cant, precio, base, tarifa, iva in detalles:
        out += (f"<detalle><{tag_codigo}>P{i:04d}</{tag_codigo}><descripcion>{escape(desc)}</descripcion>"
                f"<cantidad>{cant.normalize():f}</cantidad><precioUnitario>{precio:.6f}</precioUnitario>"
                f"<descuento>0.00</descuento><precioTotalSinImpuesto>{_m(base)}</precioTotalSinImpuesto>"
                f"<impuestos><impuesto><codigo>2</codigo><codigoPorcentaje>{CODIGO_PORCENTAJE_IVA[tarifa]}</codigoPorcentaje>"
                f"<tarifa>{tarifa.normalize():f}</tarifa><baseImponible>{_m(base)}</baseImponible><valor>{_m(iva)}</valor>"
                "</impuesto></impuestos></detalle>")
    return out + "</detalles>"


def _total_impuestos(por_tarifa, tag="totalConImpuestos"):
    out = f"<{tag}>"
    for tarifa, (base, iva) in por_tarifa.items():
        out += (f"<totalImpuesto><codigo>2</codigo><codigoPorcentaje>{CODIGO_PORCENTAJE_IVA[tarifa]}</codigoPorcentaje>"
                f"<baseImponible>{_m(base)}</baseImponible><valor>{_m(iva)}</valor></totalImpuesto>")
    return out + f"</{tag}>"


def sobre_autorizacion(comprobante_xml: str, clave: str, fecha: date, estado: str = "AUTORIZADO") -> bytes:
    """Sobre `<autorizacion>` tal como lo entrega el portal: el comprobante va dentro de un CDATA."""
    fecha_aut = datetime(fecha.year, fecha.month, fecha.day, 10, 30, 15).strftime("%Y-%m-%dT%H:%M:%S-05:00")
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><autorizacion><estado>{estado}</estado>'
            f"<numeroAutorizacion>{clave}</numeroAutorizacion><fechaAutorizacion>{fecha_aut}</fechaAutorizacion>"
            f"<ambiente>PRODUCCION</ambiente><comprobante><![CDATA[{comprobante_xml}]]></comprobante>"
            "<mensajes/></autorizacion>").encode("utf-8")


def factura(*, emisor_ruc: str, emisor_nombre: str, comprador_id: str, comprador_nombre: str, fecha: date,
            secuencial: int, lineas: list[Linea], estab: str = "001", pto: str = "001", ambiente: str = "2",
            comercial: str | None = None, con_sobre: bool = True) -> tuple[str, bytes]:
    """Devuelve (clave de acceso, xml)."""
    clave = ca.generar(fecha, "factura", emisor_ruc, estab + pto, secuencial, ambiente=ambiente,
                       codigo_numerico=f"{secuencial % 10**8:08d}")
    detalles, base, por_tarifa, iva = _calcular(lineas)
    tipo_id = "04" if len(comprador_id) == 13 else "05"
    xml = ('<?xml version="1.0" encoding="UTF-8"?><factura id="comprobante" version="1.1.0">'
           + _info_tributaria(clave, "01", emisor_ruc, emisor_nombre, comercial, estab, pto, secuencial, ambiente,
                              "Av. Amazonas N35-12 y Naciones Unidas, Quito")
           + f"<infoFactura><fechaEmision>{fecha:%d/%m/%Y}</fechaEmision><dirEstablecimiento>Quito</dirEstablecimiento>"
             f"<obligadoContabilidad>NO</obligadoContabilidad><tipoIdentificacionComprador>{tipo_id}</tipoIdentificacionComprador>"
             f"<razonSocialComprador>{escape(comprador_nombre)}</razonSocialComprador>"
             f"<identificacionComprador>{comprador_id}</identificacionComprador>"
             f"<totalSinImpuestos>{_m(base)}</totalSinImpuestos><totalDescuento>0.00</totalDescuento>"
           + _total_impuestos(por_tarifa)
           + f"<propina>0.00</propina><importeTotal>{_m(base + iva)}</importeTotal><moneda>DOLAR</moneda>"
             "<pagos><pago><formaPago>20</formaPago><total>" + _m(base + iva) + "</total></pago></pagos></infoFactura>"
           + _detalles_xml(detalles)
           + '<infoAdicional><campoAdicional nombre="Email">cliente@ejemplo.com</campoAdicional></infoAdicional>'
           + _FIRMA + "</factura>")
    return clave, (sobre_autorizacion(xml, clave, fecha) if con_sobre else xml.encode("utf-8"))


def nota_credito(*, emisor_ruc: str, emisor_nombre: str, comprador_id: str, comprador_nombre: str, fecha: date,
                 secuencial: int, num_doc_modificado: str, fecha_modificado: date, lineas: list[Linea],
                 motivo: str = "Devolución de mercadería", estab: str = "001", pto: str = "001", ambiente: str = "2",
                 con_sobre: bool = True) -> tuple[str, bytes]:
    clave = ca.generar(fecha, "nota_credito", emisor_ruc, estab + pto, secuencial, ambiente=ambiente,
                       codigo_numerico=f"{secuencial % 10**8:08d}")
    detalles, base, por_tarifa, iva = _calcular(lineas)
    tipo_id = "04" if len(comprador_id) == 13 else "05"
    xml = ('<?xml version="1.0" encoding="UTF-8"?><notaCredito id="comprobante" version="1.1.0">'
           + _info_tributaria(clave, "04", emisor_ruc, emisor_nombre, None, estab, pto, secuencial, ambiente,
                              "Av. Amazonas N35-12 y Naciones Unidas, Quito")
           + f"<infoNotaCredito><fechaEmision>{fecha:%d/%m/%Y}</fechaEmision><dirEstablecimiento>Quito</dirEstablecimiento>"
             f"<tipoIdentificacionComprador>{tipo_id}</tipoIdentificacionComprador>"
             f"<razonSocialComprador>{escape(comprador_nombre)}</razonSocialComprador>"
             f"<identificacionComprador>{comprador_id}</identificacionComprador><obligadoContabilidad>NO</obligadoContabilidad>"
             f"<codDocModificado>01</codDocModificado><numDocModificado>{num_doc_modificado}</numDocModificado>"
             f"<fechaEmisionDocSustento>{fecha_modificado:%d/%m/%Y}</fechaEmisionDocSustento>"
             f"<totalSinImpuestos>{_m(base)}</totalSinImpuestos><valorModificacion>{_m(base + iva)}</valorModificacion>"
             "<moneda>DOLAR</moneda>" + _total_impuestos(por_tarifa) + f"<motivo>{escape(motivo)}</motivo></infoNotaCredito>"
           + _detalles_xml(detalles, "codigoInterno") + _FIRMA + "</notaCredito>")
    return clave, (sobre_autorizacion(xml, clave, fecha) if con_sobre else xml.encode("utf-8"))


def retencion(*, emisor_ruc: str, emisor_nombre: str, sujeto_id: str, sujeto_nombre: str, fecha: date,
              secuencial: int, num_doc_sustento: str, fecha_sustento: date,
              retenciones: list[tuple[str, str, str, str]], estab: str = "001", pto: str = "001",
              ambiente: str = "2", version: str = "2.0.0", con_sobre: bool = True) -> tuple[str, bytes]:
    """retenciones: lista de (código del impuesto: 1 renta / 2 IVA, código de retención, base, porcentaje)."""
    clave = ca.generar(fecha, "retencion", emisor_ruc, estab + pto, secuencial, ambiente=ambiente,
                       codigo_numerico=f"{secuencial % 10**8:08d}")
    tipo_id = "04" if len(sujeto_id) == 13 else "05"
    lineas = []
    for imp, cod, base, pct in retenciones:
        valor = (_d(base) * _d(pct) / 100).quantize(Q2, rounding=ROUND_HALF_UP)
        lineas.append((imp, cod, _d(base), _d(pct), valor))
    cabecera = _info_tributaria(clave, "07", emisor_ruc, emisor_nombre, None, estab, pto, secuencial, ambiente,
                                "Av. 10 de Agosto N30-100, Quito")
    periodo = f"{fecha:%m/%Y}"
    sustento = num_doc_sustento.replace("-", "")
    if version == "1.0.0":
        info = (f"<infoCompRetencion><fechaEmision>{fecha:%d/%m/%Y}</fechaEmision><dirEstablecimiento>Quito</dirEstablecimiento>"
                f"<obligadoContabilidad>SI</obligadoContabilidad><tipoIdentificacionSujetoRetenido>{tipo_id}</tipoIdentificacionSujetoRetenido>"
                f"<razonSocialSujetoRetenido>{escape(sujeto_nombre)}</razonSocialSujetoRetenido>"
                f"<identificacionSujetoRetenido>{sujeto_id}</identificacionSujetoRetenido><periodoFiscal>{periodo}</periodoFiscal>"
                "</infoCompRetencion><impuestos>")
        for imp, cod, base, pct, valor in lineas:
            info += (f"<impuesto><codigo>{imp}</codigo><codigoRetencion>{cod}</codigoRetencion><baseImponible>{_m(base)}</baseImponible>"
                     f"<porcentajeRetener>{pct.normalize():f}</porcentajeRetener><valorRetenido>{_m(valor)}</valorRetenido>"
                     f"<codDocSustento>01</codDocSustento><numDocSustento>{sustento}</numDocSustento>"
                     f"<fechaEmisionDocSustento>{fecha_sustento:%d/%m/%Y}</fechaEmisionDocSustento></impuesto>")
        cuerpo = info + "</impuestos>"
    else:
        cuerpo = (f"<infoCompRetencion><fechaEmision>{fecha:%d/%m/%Y}</fechaEmision><dirEstablecimiento>Quito</dirEstablecimiento>"
                  f"<obligadoContabilidad>SI</obligadoContabilidad><tipoIdentificacionSujetoRetenido>{tipo_id}</tipoIdentificacionSujetoRetenido>"
                  f"<parteRel>NO</parteRel><razonSocialSujetoRetenido>{escape(sujeto_nombre)}</razonSocialSujetoRetenido>"
                  f"<identificacionSujetoRetenido>{sujeto_id}</identificacionSujetoRetenido><periodoFiscal>{periodo}</periodoFiscal>"
                  "</infoCompRetencion><docsSustento><docSustento><codSustento>01</codSustento><codDocSustento>01</codDocSustento>"
                  f"<numDocSustento>{sustento}</numDocSustento><fechaEmisionDocSustento>{fecha_sustento:%d/%m/%Y}</fechaEmisionDocSustento>"
                  "<retenciones>")
        for imp, cod, base, pct, valor in lineas:
            cuerpo += (f"<retencion><codigo>{imp}</codigo><codigoRetencion>{cod}</codigoRetencion><baseImponible>{_m(base)}</baseImponible>"
                       f"<porcentajeRetener>{pct.normalize():f}</porcentajeRetener><valorRetenido>{_m(valor)}</valorRetenido></retencion>")
        cuerpo += "</retenciones></docSustento></docsSustento>"
    xml = (f'<?xml version="1.0" encoding="UTF-8"?><comprobanteRetencion id="comprobante" version="{version}">'
           + cabecera + cuerpo + _FIRMA + "</comprobanteRetencion>")
    return clave, (sobre_autorizacion(xml, clave, fecha) if con_sobre else xml.encode("utf-8"))


def ride_pdf(lineas: list[str]) -> bytes:
    """PDF mínimo (una página, Helvetica) que hace de RIDE de ejemplo."""
    def esc(t: str) -> str:
        return t.encode("latin-1", "replace").decode("latin-1").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    texto = "BT /F1 11 Tf 50 780 Td 14 TL " + " ".join(f"({esc(t)}) Tj T*" for t in lineas) + " ET"
    objetos = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
               "/Resources << /Font << /F1 5 0 R >> >> >>",
               f"<< /Length {len(texto)} >>\nstream\n{texto}\nendstream",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    salida, posiciones = b"%PDF-1.4\n", []
    for i, o in enumerate(objetos, 1):
        posiciones.append(len(salida))
        salida += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(salida)
    salida += f"xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n".encode()
    salida += "".join(f"{p:010d} 00000 n \n" for p in posiciones).encode()
    salida += f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return salida
