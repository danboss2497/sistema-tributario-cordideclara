"""Portal del SRI SIMULADO para practicar sin credenciales reales (NO es el SRI).

    python -m scripts.portal_simulado --ruc 1712345678001 --cantidad 40

Luego, en el archivo .env:   SRI_PORTAL=simulado   (y reinicie el servidor)
En la aplicación, el contribuyente debe tener ese mismo RUC y las credenciales  usuario: demo   clave: demo
Opciones para provocar problemas: --captcha, --expirar-sesion N, --fallos-503 N, --portal-cambiado, --lento 0.3
"""
import argparse
import time

from app.modules.sri.simulador import SimuladorSRI, documentos_demo


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--ruc", required=True, help="RUC o cédula del contribuyente (comprador de las facturas)")
    a.add_argument("--nombre", default="Contribuyente de Prueba")
    a.add_argument("--cantidad", type=int, default=40, help="facturas de compra a generar (más 1 nota de crédito y 1 retención)")
    a.add_argument("--anio", type=int, default=2026)
    a.add_argument("--mes", type=int, default=11)
    a.add_argument("--puerto", type=int, default=8100)
    a.add_argument("--por-pagina", type=int, default=10)
    a.add_argument("--captcha", action="store_true", help="el inicio de sesión pide captcha")
    a.add_argument("--expirar-sesion", type=int, default=None, metavar="N", help="cierra la sesión en la consulta N")
    a.add_argument("--fallos-503", type=int, default=0, metavar="N", help="las primeras N consultas responden 503")
    a.add_argument("--portal-cambiado", action="store_true", help="el botón «Buscar» cambia de identificador")
    a.add_argument("--lento", type=float, default=0.0, metavar="SEG", help="demora artificial por petición")
    x = a.parse_args()
    docs = documentos_demo(x.ruc, x.nombre, x.cantidad, x.anio, x.mes)
    sim = SimuladorSRI(docs, por_pagina=x.por_pagina, captcha_login=x.captcha, expirar_sesion_en_busqueda=x.expirar_sesion,
                       fallos_503=x.fallos_503, portal_cambiado=x.portal_cambiado, demora_s=x.lento, puerto=x.puerto).iniciar()
    print(f"Portal SIMULADO en {sim.url}  (usuario: demo · clave: demo) con {len(docs)} comprobantes de {x.mes}/{x.anio}.")
    print("En .env ponga SRI_PORTAL=simulado y SRI_SIMULADOR_URL=" + sim.url + ". Ctrl+C para detenerlo.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        sim.detener()


if __name__ == "__main__":
    main()
