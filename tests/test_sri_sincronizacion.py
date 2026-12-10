"""RF-SRI-01 a 03 y 07 a 09: servicio de sincronización probado con un portal falso (sin red ni navegador)."""
import logging
import time
from datetime import date, datetime

import pytest
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models.auditoria import Auditoria
from app.models.contribuyente import Contribuyente
from app.models.documento import Documento, ProgramacionSync, Sincronizacion
from app.models.usuario import Usuario
from app.modules.sri import portal as portales
from app.modules.sri import programacion, sincronizacion, trabajos
from app.modules.sri.portal.errores import (CambioPortal, CaptchaRequerido, CredencialesInvalidas,
                                            PortalNoDisponible, SesionExpirada)
from tests.ayudas import entrar, enviar
from tests.ayudas_sri import (CLAVE_SRI, USUARIO_SRI, Estado, contribuyente_con_credenciales, fabrica, factura,
                              nota_credito, numero_de, retencion, sync, ver_sync)


def _compras(ruc, n, mes=11, pdf=True):
    from app.modules.sri import ejemplos
    out = []
    for i in range(n):
        fecha = date(2026, mes, 1 + i % 28)
        clave, xml = factura(ruc, fecha=fecha)
        out.append((clave, "compras", fecha, xml, ejemplos.ride_pdf([clave]) if pdf else None))
    return out


def _docs(cid):
    with SessionLocal() as db:
        return list(db.scalars(select(Documento).where(Documento.contribuyente_id == cid)))


def _preparar(n=3, **kw):
    c = entrar("contador")
    cid, ruc = contribuyente_con_credenciales(c)
    return c, cid, ruc, Estado(_compras(ruc, n, **kw))


# ------------------------------------------------------------------ flujo feliz (RF-SRI-01, 02, 04, 05, 09)
def test_sincronizacion_descarga_guarda_y_registra_la_bitacora():
    _, cid, ruc, e = _preparar(3)
    sid = sync(cid)
    sincronizacion.ejecutar(sid, fabrica(e))
    s = ver_sync(sid)
    assert (s.estado, s.encontrados, s.descargados, s.duplicados, s.errores, s.intentos) == ("completada", 3, 3, 0, 0, 1)
    assert s.iniciado_en and s.finalizado_en and s.canal == "portal" and s.tipo_documento == "compras"
    docs = _docs(cid)
    assert len(docs) == 3 and all(d.via == "portal" and d.sincronizacion_id == sid and d.xml_archivo and d.ride_archivo for d in docs)
    assert e.credenciales_recibidas == [(USUARIO_SRI, CLAVE_SRI)]          # usó las credenciales cifradas del contribuyente
    with SessionLocal() as db:
        acciones = [a.accion for a in db.scalars(select(Auditoria).where(Auditoria.entidad == "sincronizacion", Auditoria.entidad_id == str(sid)))]
    assert acciones == ["sincronizacion.crear", "sincronizacion.finalizar"]


def test_el_ride_es_opcional():
    _, cid, ruc, e = _preparar(2, pdf=False)
    sid = sync(cid)
    sincronizacion.ejecutar(sid, fabrica(e))
    assert ver_sync(sid).estado == "completada" and all(d.ride_archivo is None and d.xml_archivo for d in _docs(cid))
    assert e.descargas_ride == 0


def test_no_se_vuelve_a_descargar_lo_que_ya_se_tiene():
    _, cid, ruc, e = _preparar(4)
    sincronizacion.ejecutar(sync(cid), fabrica(e))
    descargas = e.descargas_xml
    sid2 = sync(cid)
    sincronizacion.ejecutar(sid2, fabrica(e))
    s = ver_sync(sid2)
    assert (s.descargados, s.duplicados, s.encontrados) == (0, 4, 4)
    assert e.descargas_xml == descargas                                       # ni siquiera se pidió el XML
    assert len(_docs(cid)) == 4


def test_tipo_de_documento_y_rango_de_fechas():
    c, cid, ruc, _ = _preparar(0)
    cf, xf = factura(ruc, fecha=date(2026, 11, 3), secuencial=8001)
    cn, xn = nota_credito(ruc, numero_de(cf), fecha=date(2026, 11, 20))
    cr, xr = retencion(ruc, numero_de(cf), fecha=date(2026, 11, 25))
    e = Estado([(cf, "compras", date(2026, 11, 3), xf, None), (cn, "notas_credito", date(2026, 11, 20), xn, None),
                (cr, "retenciones", date(2026, 11, 25), xr, None)])
    with SessionLocal() as db:
        c_ = db.get(Contribuyente, cid)
        s = sincronizacion.crear_sincronizacion(db, c_, None, "retenciones", 2026, 11, date(2026, 11, 10), date(2026, 11, 30))
        db.commit()
        sid = s.id
    sincronizacion.ejecutar(sid, fabrica(e))
    assert [d.tipo for d in _docs(cid)] == ["retencion"]
    sid = sync(cid, "notas_credito")
    sincronizacion.ejecutar(sid, fabrica(e))
    assert sorted(d.tipo for d in _docs(cid)) == ["nota_credito", "retencion"]
    sid = sync(cid, "compras")
    sincronizacion.ejecutar(sid, fabrica(e))
    por_tipo = {d.tipo: d for d in _docs(cid)}
    assert por_tipo["nota_credito"].factura_relacionada_id == por_tipo["factura"].id      # RF-SRI-10 desde el portal


def test_filtros_de_periodo_invalidos():
    hoy = date(2026, 12, 1)
    assert sincronizacion.calcular_rango(2026, 11, None, None, hoy) == (2026, 11, date(2026, 11, 1), date(2026, 11, 30))
    assert sincronizacion.calcular_rango(2026, None, None, None, hoy)[2:] == (date(2026, 1, 1), date(2026, 12, 31))
    assert sincronizacion.calcular_rango(2026, 2, date(2026, 2, 10), None, hoy)[2:] == (date(2026, 2, 10), date(2026, 2, 28))
    assert sincronizacion.calcular_rango(2024, 2, None, None, hoy)[3] == date(2024, 2, 29)         # bisiesto
    for args in [(None, 1, None, None), (1999, 1, None, None), (2026, 13, None, None), (2026, 0, None, None),
                 (2026, 11, date(2026, 11, 20), date(2026, 11, 10)), (2026, 11, date(2026, 10, 30), None),
                 (2026, 11, None, date(2026, 12, 2))]:
        with pytest.raises(sincronizacion.FiltrosInvalidos):
            sincronizacion.calcular_rango(*args, hoy=hoy)


# ------------------------------------------------------------------ reintentos controlados (RF-SRI-07)
def test_reintenta_con_pausas_crecientes_y_termina_bien(monkeypatch):
    monkeypatch.setattr(settings, "SRI_REINTENTO_SEGUNDOS", 5)
    _, cid, ruc, e = _preparar(2)
    e.errores_login = [PortalNoDisponible("El portal respondió con error 503."), PortalNoDisponible("Tiempo agotado.")]
    pausas = []
    sid = sync(cid)
    sincronizacion.ejecutar(sid, fabrica(e), dormir=pausas.append)
    s = ver_sync(sid)
    assert (s.estado, s.intentos, s.descargados) == ("completada", 3, 2)
    assert pausas == [5, 10]                                                      # 5 s, luego 10 s


def test_se_rinde_tras_los_intentos_maximos_y_avisa(monkeypatch):
    monkeypatch.setattr(settings, "SRI_MAX_INTENTOS", 3)
    _, cid, ruc, e = _preparar(2)
    e.errores_login = [PortalNoDisponible("Sin conexión.")] * 10
    sid = sync(cid)
    sincronizacion.ejecutar(sid, fabrica(e), dormir=lambda s: None)
    s = ver_sync(sid)
    assert (s.estado, s.intentos, s.codigo_error, e.sesiones) == ("fallida", 3, "portal_no_disponible", 3)
    assert "Se agotaron los 3 intentos" in s.mensaje and _docs(cid) == []


def test_sesion_expirada_a_mitad_se_recupera_sin_duplicar_ni_recontar():
    _, cid, ruc, e = _preparar(6)
    e.errores_busqueda = [(3, SesionExpirada("El portal cerró la sesión."))]      # falla tras entregar 3
    sid = sync(cid)
    sincronizacion.ejecutar(sid, fabrica(e), dormir=lambda s: None)
    s = ver_sync(sid)
    assert (s.estado, s.intentos, e.sesiones) == ("completada", 2, 2)             # volvió a iniciar sesión
    assert (s.encontrados, s.descargados, s.duplicados) == (6, 6, 0)              # nada contado dos veces
    assert len(_docs(cid)) == 6 and e.descargas_xml == 6


def test_el_avance_se_conserva_si_al_final_falla(monkeypatch):
    monkeypatch.setattr(settings, "SRI_MAX_INTENTOS", 2)
    _, cid, ruc, e = _preparar(5)
    e.errores_busqueda = [(2, PortalNoDisponible("Se cayó.")), (2, PortalNoDisponible("Se cayó otra vez."))]
    sid = sync(cid)
    sincronizacion.ejecutar(sid, fabrica(e), dormir=lambda s: None)
    s = ver_sync(sid)
    assert s.estado == "fallida" and s.descargados == 2 and len(_docs(cid)) == 2


# ------------------------------------------------------------------ captcha, credenciales y cambios del portal
def test_captcha_detiene_sin_reintentar_y_pide_intervencion():
    _, cid, ruc, e = _preparar(2)
    e.errores_login = [CaptchaRequerido("El portal pidió una verificación (captcha).")] * 5
    sid = sync(cid)
    sincronizacion.ejecutar(sid, fabrica(e), dormir=lambda s: pytest.fail("no debe reintentar ante un captcha"))
    s = ver_sync(sid)
    assert (s.estado, s.codigo_error, s.intentos, e.sesiones, s.atendida) == ("requiere_intervencion", "captcha", 1, 1, False)
    assert "captcha" in s.mensaje.lower()


def test_la_pantalla_avisa_la_intervencion_y_permite_reintentar_o_descartar(monkeypatch):
    c, cid, ruc, e = _preparar(2)
    e.errores_login = [CaptchaRequerido("El portal del SRI pidió una verificación (captcha) al iniciar sesión.")]
    monkeypatch.setattr(portales, "crear_portal", fabrica(e))
    enviar(c, "/sincronizacion-sri/ejecutar", contribuyente_id=cid, tipo="compras", anio="2026", mes="11")
    html = c.get("/sincronizacion-sri").text
    assert "Se requiere su intervención" in html and "captcha" in html and "Requiere intervención" in html
    sid = ver_sync_ultima(cid).id
    # Reintentar (ya sin captcha): crea otra sincronización con los mismos filtros y apaga el aviso.
    r = enviar(c, f"/sincronizacion-sri/{sid}/reintentar")
    assert r.status_code == 303
    html = c.get("/sincronizacion-sri").text
    assert "Se requiere su intervención" not in html and len(_docs(cid)) == 2
    assert ver_sync(sid).atendida is True
    # «Entendido» también la descarta
    e.errores_login = [CaptchaRequerido("de nuevo")]
    enviar(c, "/sincronizacion-sri/ejecutar", contribuyente_id=cid, tipo="compras", anio="2026", mes="11")
    nueva = ver_sync_ultima(cid).id
    assert "Se requiere su intervención" in c.get("/sincronizacion-sri").text
    enviar(c, f"/sincronizacion-sri/{nueva}/atender")
    assert "Se requiere su intervención" not in c.get("/sincronizacion-sri").text


def ver_sync_ultima(cid):
    with SessionLocal() as db:
        return db.scalar(select(Sincronizacion).where(Sincronizacion.contribuyente_id == cid).order_by(Sincronizacion.id.desc()))


def test_credenciales_rechazadas_no_se_reintentan_para_no_bloquear_la_cuenta():
    _, cid, ruc, e = _preparar(2)
    e.errores_login = [CredencialesInvalidas("El portal del SRI rechazó el usuario o la clave.")] * 5
    sid = sync(cid)
    sincronizacion.ejecutar(sid, fabrica(e), dormir=lambda s: pytest.fail("no debe reintentar"))
    s = ver_sync(sid)
    assert (s.estado, s.codigo_error, e.sesiones) == ("requiere_intervencion", "credenciales", 1)


def test_cambio_en_el_portal_se_detecta_y_explica():
    _, cid, ruc, e = _preparar(2)
    e.errores_login = [CambioPortal("No se encontró en el portal el elemento «login_usuario» (#usuario).")]
    sid = sync(cid)
    sincronizacion.ejecutar(sid, fabrica(e))
    s = ver_sync(sid)
    assert (s.estado, s.codigo_error, e.sesiones) == ("requiere_intervencion", "cambio_portal", 1) and "login_usuario" in s.mensaje


def test_si_ningun_xml_descargado_es_legible_se_sospecha_un_cambio_de_portal():
    _, cid, ruc, _ = _preparar(0)
    malos = [(f"{i:049d}", "compras", date(2026, 11, 1), b"<html>pagina de error</html>", None) for i in range(1, 15)]
    e = Estado(malos)
    sid = sync(cid)
    sincronizacion.ejecutar(sid, fabrica(e))
    s = ver_sync(sid)
    assert (s.estado, s.codigo_error, s.errores) == ("requiere_intervencion", "cambio_portal", 10)
    assert "res_xml" in s.mensaje and len(s.detalle_errores.splitlines()) == 10


def test_algunos_xml_con_error_dejan_la_sincronizacion_completada_con_errores():
    _, cid, ruc, e = _preparar(3)
    e.comprobantes.append(("9" * 49, "compras", date(2026, 11, 5), b"<noes>xml</noes>", None))
    sid = sync(cid)
    sincronizacion.ejecutar(sid, fabrica(e))
    s = ver_sync(sid)
    assert (s.estado, s.descargados, s.errores) == ("completada_con_errores", 3, 1)


def test_las_credenciales_nunca_aparecen_en_mensajes_bitacora_ni_logs(caplog):
    caplog.set_level(logging.DEBUG)
    _, cid, ruc, e = _preparar(1)
    e.errores_login = [PortalNoDisponible(f"fallo al escribir {CLAVE_SRI} para {USUARIO_SRI}")] * 5
    sid = sync(cid)
    sincronizacion.ejecutar(sid, fabrica(e), dormir=lambda s: None)
    s = ver_sync(sid)
    assert CLAVE_SRI not in s.mensaje and USUARIO_SRI not in s.mensaje and "***" in s.mensaje
    # error no previsto del adaptador con la clave dentro del texto de la excepción
    e.errores_login = [RuntimeError(f"explotó con {CLAVE_SRI}")]
    sid = sync(cid)
    sincronizacion.ejecutar(sid, fabrica(e))
    s = ver_sync(sid)
    assert s.estado == "fallida" and CLAVE_SRI not in s.mensaje
    with SessionLocal() as db:
        todo = " ".join(f"{a.detalle}" for a in db.scalars(select(Auditoria)))
    assert CLAVE_SRI not in todo and USUARIO_SRI not in todo
    assert CLAVE_SRI not in caplog.text and USUARIO_SRI not in caplog.text


def test_sin_credenciales_o_sin_consentimiento_pide_intervencion():
    c = entrar("contador")
    from tests.ayudas import crear_contribuyente
    cid = crear_contribuyente(c)                                              # sin credenciales
    sid = sync(cid)
    e = Estado()
    sincronizacion.ejecutar(sid, fabrica(e))
    s = ver_sync(sid)
    assert (s.estado, s.codigo_error, e.sesiones) == ("requiere_intervencion", "sin_credenciales", 0)
    # con credenciales, pero el titular revoca el consentimiento: se borran y no se sincroniza
    cid2, _ = contribuyente_con_credenciales(c)
    enviar(c, f"/contribuyentes/{cid2}/consentimiento/revocar")
    sid2 = sync(cid2)
    sincronizacion.ejecutar(sid2, fabrica(e))
    assert ver_sync(sid2).codigo_error == "sin_credenciales" and e.sesiones == 0


def test_una_sincronizacion_ya_ejecutada_no_se_repite():
    _, cid, ruc, e = _preparar(2)
    sid = sync(cid)
    sincronizacion.ejecutar(sid, fabrica(e))
    sincronizacion.ejecutar(sid, fabrica(e))
    assert e.sesiones == 1 and ver_sync(sid).descargados == 2


# ------------------------------------------------------------------ pantalla: ejecución manual y filtros (RF-SRI-02/03/08)
def test_sincronizar_ahora_desde_la_pantalla(monkeypatch):
    c, cid, ruc, e = _preparar(5)
    monkeypatch.setattr(portales, "crear_portal", fabrica(e))
    r = enviar(c, "/sincronizacion-sri/ejecutar", contribuyente_id=cid, tipo="compras", anio="2026", mes="11",
               desde="", hasta="", frecuencia="manual", hora="02:00")
    assert r.status_code == 303 and r.headers["location"] == "/sincronizacion-sri"
    html = c.get("/sincronizacion-sri").text
    assert "Sincronización iniciada" in html and "Completada" in html and "Facturas de compra" in html
    assert len(_docs(cid)) == 5
    s = ver_sync_ultima(cid)
    assert s.usuario_id and s.disparador == "manual" and (s.fecha_desde, s.fecha_hasta) == (date(2026, 11, 1), date(2026, 11, 30))
    assert "Completada" in html and c.correo in html


@pytest.mark.parametrize("campos,mensaje", [
    (dict(anio="1990"), "Elija un año"),
    (dict(mes="13"), "mes debe estar"),
    (dict(desde="2026-11-20", hasta="2026-11-10"), "no puede ser posterior"),
    (dict(desde="2026-10-01"), "dentro del año y mes"),
    (dict(tipo="otros"), "tipo de documento"),
    (dict(frecuencia="semanal", hora="25:99"), "formato HH:MM"),
])
def test_filtros_invalidos_se_rechazan_con_mensaje(campos, mensaje, monkeypatch):
    c, cid, ruc, e = _preparar(1)
    monkeypatch.setattr(portales, "crear_portal", fabrica(e))
    datos = dict(contribuyente_id=cid, tipo="compras", anio="2026", mes="11", desde="", hasta="", frecuencia="manual", hora="02:00")
    datos.update(campos)
    r = enviar(c, "/sincronizacion-sri/ejecutar", **datos)
    assert mensaje in c.get(r.headers["location"]).text
    assert e.sesiones == 0 and _docs(cid) == []


def test_sin_credenciales_la_pantalla_lo_explica():
    c = entrar("contador")
    from tests.ayudas import crear_contribuyente
    cid = crear_contribuyente(c)
    r = enviar(c, "/sincronizacion-sri/ejecutar", contribuyente_id=cid, tipo="compras", anio="2026", mes="11")
    assert "no tiene credenciales del SRI" in c.get(r.headers["location"]).text
    assert "(sin credenciales)" in c.get("/sincronizacion-sri").text


def test_solo_el_dueno_puede_sincronizar_su_contribuyente(monkeypatch):
    c, cid, ruc, e = _preparar(1)
    monkeypatch.setattr(portales, "crear_portal", fabrica(e))
    otro = entrar("contador")
    assert enviar(otro, "/sincronizacion-sri/ejecutar", contribuyente_id=cid, tipo="compras", anio="2026").status_code == 404
    assert e.sesiones == 0
    sid = sync(cid)
    assert enviar(otro, f"/sincronizacion-sri/{sid}/reintentar").status_code == 404
    assert enviar(otro, f"/sincronizacion-sri/{sid}/atender").status_code == 404
    assert ver_sync(sid).estado == "en_cola" and "Comercial Andina" not in otro.get("/sincronizacion-sri").text


def test_la_ejecucion_en_segundo_plano_no_bloquea_la_pagina(monkeypatch):
    monkeypatch.setattr(settings, "SRI_TRABAJOS", "hilo")
    c, cid, ruc, e = _preparar(3)

    class Lento:
        def __init__(self): self.base = fabrica(e)()
        def __enter__(self): return self
        def __exit__(self, *a): return None
        def iniciar_sesion(self, u, k): time.sleep(1.5); return self.base.iniciar_sesion(u, k)
        def buscar(self, *a): return self.base.buscar(*a)

    monkeypatch.setattr(portales, "crear_portal", Lento)
    t0 = time.monotonic()
    r = enviar(c, "/sincronizacion-sri/ejecutar", contribuyente_id=cid, tipo="compras", anio="2026", mes="11")
    assert r.status_code == 303 and time.monotonic() - t0 < 1.2            # respondió antes de que el portal terminara
    assert ver_sync_ultima(cid).estado in ("en_cola", "en_curso")
    html = c.get("/sincronizacion-sri").text
    assert "hay-activas" in html                                            # la pantalla se refresca sola mientras corre
    for _ in range(60):
        if ver_sync_ultima(cid).estado == "completada":
            break
        time.sleep(0.2)
    assert ver_sync_ultima(cid).descargados == 3


def test_sincronizar_520_comprobantes_y_repetir():
    _, cid, ruc, e = _preparar(520)
    sid = sync(cid, mes=11)
    t0 = time.monotonic()
    sincronizacion.ejecutar(sid, fabrica(e))
    s = ver_sync(sid)
    # 520 comprobantes repartidos en el día 1..28 del mes: todos caen en noviembre
    assert (s.estado, s.descargados, s.errores) == ("completada", 520, 0), s.mensaje
    assert time.monotonic() - t0 < 120
    sid2 = sync(cid)
    sincronizacion.ejecutar(sid2, fabrica(e))
    assert (ver_sync(sid2).descargados, ver_sync(sid2).duplicados) == (0, 520)
    assert e.descargas_xml == 520


# ------------------------------------------------------------------ programación (RF-SRI-08)
def _usuario_id(correo):
    with SessionLocal() as db:
        return db.scalar(select(Usuario.id).where(Usuario.correo == correo))


def test_calculo_de_la_proxima_ejecucion():
    ahora = datetime(2026, 12, 1, 10, 0)                      # martes
    f = programacion.calcular_proxima
    assert f("diaria", "02:00", None, None, ahora) == datetime(2026, 12, 2, 2, 0)
    assert f("diaria", "23:30", None, None, ahora) == datetime(2026, 12, 1, 23, 30)
    assert f("diaria", "10:00", None, None, ahora) == datetime(2026, 12, 2, 10, 0)       # estrictamente posterior
    assert f("semanal", "02:00", 0, None, ahora) == datetime(2026, 12, 7, 2, 0)          # el lunes siguiente
    assert f("semanal", "12:00", 1, None, ahora) == datetime(2026, 12, 1, 12, 0)         # hoy mismo
    assert f("mensual", "02:00", None, 15, ahora) == datetime(2026, 12, 15, 2, 0)
    assert f("mensual", "02:00", None, 1, ahora) == datetime(2027, 1, 1, 2, 0)
    assert f("mensual", "02:00", None, 31, datetime(2026, 1, 30, 9, 0)) == datetime(2026, 2, 28, 2, 0)
    assert programacion.ventana(date(2026, 12, 1)) == (date(2026, 11, 1), date(2026, 12, 1))
    assert programacion.ventana(date(2026, 1, 15)) == (date(2025, 12, 1), date(2026, 1, 15))


def test_programar_desde_la_pantalla_y_ejecutar_cuando_vence(monkeypatch):
    c, cid, ruc, e = _preparar(4, mes=11)
    monkeypatch.setattr(portales, "crear_portal", fabrica(e))
    r = enviar(c, "/sincronizacion-sri/ejecutar", contribuyente_id=cid, tipo="compras", anio="2026", mes="11",
               frecuencia="diaria", hora="03:15")
    html = c.get(r.headers["location"]).text
    assert "Programación diaria creada" in html and "Programaciones" in html and "03:15" in html
    with SessionLocal() as db:
        p = db.scalar(select(ProgramacionSync).where(ProgramacionSync.contribuyente_id == cid))
        assert (p.frecuencia, p.hora, p.activa, p.tipo_documento) == ("diaria", "03:15", True, "compras")
        proxima = p.proxima_ejecucion
        pid = p.id
    assert proxima > datetime.now()
    # todavía no vence: no hace nada
    assert trabajos.revisar_programaciones(datetime.now()) == []
    # al llegar la hora: crea una sincronización «programada» y la ejecuta
    antes = e.sesiones
    ids = trabajos.revisar_programaciones(proxima)
    assert len(ids) == 1 and e.sesiones == antes + 1
    s = ver_sync(ids[0])
    assert (s.disparador, s.programacion_id, s.estado) == ("programada", pid, "completada")
    assert s.fecha_hasta == proxima.date() and s.fecha_desde == programacion.ventana(proxima.date())[0]
    assert s.duplicados == 4                                                  # lo ya descargado se omite
    with SessionLocal() as db:
        p = db.get(ProgramacionSync, pid)
        assert p.proxima_ejecucion > proxima and p.ultimo_estado == "completada"
    # misma hora otra vez: ya no vence
    assert trabajos.revisar_programaciones(proxima) == []
    assert "(programada)" in c.get("/sincronizacion-sri").text


def test_servidor_apagado_varios_dias_ejecuta_una_sola_vez():
    c, cid, ruc, e = _preparar(1)
    with SessionLocal() as db:
        p = programacion.crear(db, db.get(Contribuyente, cid), _usuario_id(c.correo), "compras", "diaria", "02:00",
                               ahora_local=datetime(2026, 11, 1, 10, 0))
        db.commit()
        pid = p.id
    ids = programacion.ejecutar_vencidas(SessionLocal(), datetime(2026, 11, 20, 9, 0))
    assert len(ids) == 1
    with SessionLocal() as db:
        assert db.get(ProgramacionSync, pid).proxima_ejecucion == datetime(2026, 11, 21, 2, 0)


def test_solo_una_programacion_activa_por_contribuyente_y_tipo_y_se_puede_pausar_y_reanudar():
    c, cid, ruc, e = _preparar(1)
    uid = _usuario_id(c.correo)
    with SessionLocal() as db:
        cont = db.get(Contribuyente, cid)
        p = programacion.crear(db, cont, uid, "compras", "semanal", "04:00")
        db.commit()
        pid = p.id
        with pytest.raises(programacion.ProgramacionInvalida, match="Ya existe"):
            programacion.crear(db, cont, uid, "compras", "mensual", "04:00")
        programacion.crear(db, cont, uid, "retenciones", "mensual", "04:00")        # otro tipo: permitido
        db.commit()                         # sin esto la prueba dependía de programaciones dejadas por otras pruebas
    r = enviar(c, f"/sincronizacion-sri/programaciones/{pid}/pausar")
    assert "Programación pausada" in c.get(r.headers["location"]).text
    with SessionLocal() as db:
        assert db.get(ProgramacionSync, pid).activa is False
    with SessionLocal() as db:
        ids = programacion.ejecutar_vencidas(db, datetime(2099, 1, 1))
    assert ids and all(ver_sync(i).programacion_id != pid for i in ids)                 # la pausada no se ejecuta
    enviar(c, f"/sincronizacion-sri/programaciones/{pid}/reanudar")
    with SessionLocal() as db:
        assert db.get(ProgramacionSync, pid).activa is True
    assert enviar(c, f"/sincronizacion-sri/programaciones/{pid}/borrar").status_code == 404
    assert enviar(entrar("contador"), f"/sincronizacion-sri/programaciones/{pid}/pausar").status_code == 404


def test_una_programacion_se_pausa_sola_si_pide_intervencion(monkeypatch):
    c, cid, ruc, e = _preparar(1)
    e.errores_login = [CaptchaRequerido("captcha")] * 3
    monkeypatch.setattr(portales, "crear_portal", fabrica(e))
    with SessionLocal() as db:
        p = programacion.crear(db, db.get(Contribuyente, cid), _usuario_id(c.correo), "compras", "diaria", "02:00",
                               ahora_local=datetime(2026, 11, 1, 10, 0))
        db.commit()
        pid = p.id
    trabajos.revisar_programaciones(datetime(2026, 11, 2, 2, 5))
    with SessionLocal() as db:
        p = db.get(ProgramacionSync, pid)
        assert p.activa is False and "captcha" in p.pausada_motivo.lower() and p.ultimo_estado == "requiere_intervencion"
    assert e.sesiones == 1
    assert trabajos.revisar_programaciones(datetime(2026, 11, 3, 2, 5)) == [] and e.sesiones == 1   # no insiste cada día
    assert "Pausada" in c.get("/sincronizacion-sri").text


def test_programacion_de_contribuyente_eliminado_se_desactiva():
    c, cid, ruc, e = _preparar(1)
    with SessionLocal() as db:
        p = programacion.crear(db, db.get(Contribuyente, cid), _usuario_id(c.correo), "compras", "diaria", "02:00",
                               ahora_local=datetime(2026, 11, 1, 10, 0))
        db.commit()
        pid = p.id
    enviar(c, f"/contribuyentes/{cid}/eliminar")
    assert trabajos.revisar_programaciones(datetime(2026, 11, 2, 3, 0)) == []
    with SessionLocal() as db:
        assert db.get(ProgramacionSync, pid).activa is False


# ------------------------------------------------------------------ recuperación tras un reinicio
def test_al_reiniciar_se_retoma_lo_que_estaba_en_cola_y_se_marca_lo_interrumpido(monkeypatch):
    _, cid, ruc, e = _preparar(2)
    monkeypatch.setattr(portales, "crear_portal", fabrica(e))
    with SessionLocal() as db:                       # deja fuera lo que otras pruebas hayan dejado en cola
        for x in db.scalars(select(Sincronizacion).where(Sincronizacion.estado.in_(("en_cola", "en_curso")))):
            x.estado = "fallida"
        db.commit()
    en_cola, en_curso = sync(cid), sync(cid)
    with SessionLocal() as db:
        db.get(Sincronizacion, en_curso).estado = "en_curso"
        db.commit()
    trabajos.recuperar_pendientes()
    assert ver_sync(en_cola).estado == "completada"
    s = ver_sync(en_curso)
    assert (s.estado, s.codigo_error) == ("fallida", "interrumpida") and "reinició" in s.mensaje
