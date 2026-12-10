"""Alembic: las migraciones crean el esquema de los modelos, cargan los datos iniciales y respetan bases antiguas."""
import sqlite3

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

from app.database import Base
from app.migraciones import aplicar_migraciones, configuracion_alembic


def test_el_esquema_migrado_coincide_con_los_modelos(tmp_path):
    url = f"sqlite:///{tmp_path}/nueva.db"
    aplicar_migraciones(url)
    motor = create_engine(url)
    with motor.connect() as con:
        diferencias = compare_metadata(MigrationContext.configure(con), Base.metadata)
        assert diferencias == [], diferencias
        assert con.execute(text("SELECT COUNT(*) FROM categorias")).scalar() == 7
        assert con.execute(text("SELECT COUNT(*) FROM porcentajes_iva")).scalar() == 3
        tablas = set(inspect(con).get_table_names())
    assert {"usuarios", "contribuyentes", "credenciales_sri", "consentimientos", "categorias", "porcentajes_iva",
            "valores_referencia", "auditoria", "alembic_version", "documentos", "documento_items", "sincronizaciones",
            "programaciones_sync", "ia_clasificaciones", "ia_clasificaciones_item", "ia_historial", "ia_reglas",
            "ia_consumo", "ia_cola", "importaciones_excel", "escaneos", "escaneo_versiones"} <= tablas
    motor.dispose()


def test_aplicar_dos_veces_no_falla_y_se_puede_volver_atras(tmp_path):
    url = f"sqlite:///{tmp_path}/ida_y_vuelta.db"
    aplicar_migraciones(url)
    aplicar_migraciones(url)
    command.downgrade(configuracion_alembic(url), "base")
    motor = create_engine(url)
    assert set(inspect(motor).get_table_names()) <= {"alembic_version"}
    motor.dispose()


def test_base_antigua_creada_sin_alembic_se_actualiza_conservando_datos(tmp_path):
    ruta = tmp_path / "antigua.db"
    con = sqlite3.connect(ruta)  # esquema de la entrega anterior (create_all, sin roles ni token)
    con.executescript("""
        CREATE TABLE usuarios (id INTEGER NOT NULL, nombre VARCHAR(120) NOT NULL, correo VARCHAR(254) NOT NULL,
          hash_contrasena VARCHAR(255) NOT NULL, rol VARCHAR(20) NOT NULL, intentos_fallidos INTEGER NOT NULL,
          bloqueado_hasta DATETIME, creado_en DATETIME NOT NULL, PRIMARY KEY (id));
        CREATE UNIQUE INDEX ix_usuarios_correo ON usuarios (correo);
        INSERT INTO usuarios VALUES (1,'Primero','a@ejemplo.com','hash','contador',0,NULL,'2026-01-01 00:00:00');
        INSERT INTO usuarios VALUES (2,'Segundo','b@ejemplo.com','hash','contador',0,NULL,'2026-01-02 00:00:00');
    """)
    con.commit()
    con.close()
    url = f"sqlite:///{ruta}"
    aplicar_migraciones(url)
    motor = create_engine(url)
    with motor.connect() as c:
        roles = dict(c.execute(text("SELECT correo, rol FROM usuarios")).fetchall())
        assert roles == {"a@ejemplo.com": "administrador", "b@ejemplo.com": "contador"}  # el más antiguo es admin
        cols = {x["name"] for x in inspect(c).get_columns("usuarios")}
        assert {"openai_token_cifrado", "openai_token_actualizado"} <= cols
        assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []
    motor.dispose()


def test_la_0006_actualiza_una_base_con_documentos_sin_perder_datos(tmp_path):
    url = f"sqlite:///{tmp_path}/con_datos.db"
    command.upgrade(configuracion_alembic(url), "0005")
    motor = create_engine(url)
    with motor.begin() as c:
        c.execute(text(
            "INSERT INTO documentos (id, contribuyente_id, tipo, operacion, origen, numero, fecha_emision, emisor_ruc,"
            " emisor_razon_social, base_imponible, iva, total, estado, creado_en, actualizado_en) VALUES"
            " (7, 1, 'factura', 'compra', 'sri', '001-001-000000001', '2026-11-03', '1790012345001', 'Proveedor',"
            " 100, 15, 115, 'validado', '2026-11-03 00:00:00', '2026-11-03 00:00:00')"))
    motor.dispose()
    aplicar_migraciones(url)
    motor = create_engine(url)
    with motor.connect() as c:
        fila = c.execute(text("SELECT id, numero, total, estado, anulado_en, adjunto_archivo FROM documentos")).one()
        assert tuple(fila) == (7, "001-001-000000001", 115, "validado", None, None)
        assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []
    motor.dispose()
    command.downgrade(configuracion_alembic(url), "0005")
    motor = create_engine(url)
    with motor.connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM documentos")).scalar() == 1
        assert "anulado_en" not in {x["name"] for x in inspect(c).get_columns("documentos")}
    motor.dispose()


def test_la_0007_agrega_los_escaneos_sin_perder_documentos(tmp_path):
    url = f"sqlite:///{tmp_path}/con_datos_0006.db"
    command.upgrade(configuracion_alembic(url), "0006")
    motor = create_engine(url)
    with motor.begin() as c:
        c.execute(text(
            "INSERT INTO documentos (id, contribuyente_id, tipo, operacion, origen, numero, fecha_emision, emisor_ruc,"
            " emisor_razon_social, base_imponible, iva, total, estado, creado_en, actualizado_en) VALUES"
            " (9, 1, 'factura', 'compra', 'sri', '001-001-000000002', '2026-11-03', '1790012345001', 'Proveedor',"
            " 100, 15, 115, 'validado', '2026-11-03 00:00:00', '2026-11-03 00:00:00')"))
    motor.dispose()
    aplicar_migraciones(url)
    motor = create_engine(url)
    with motor.connect() as c:
        fila = c.execute(text("SELECT id, numero, total, estado, forma_pago FROM documentos")).one()
        assert tuple(fila) == (9, "001-001-000000002", 115, "validado", None)
        assert c.execute(text("SELECT COUNT(*) FROM escaneos")).scalar() == 0
        assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []
    motor.dispose()
    command.downgrade(configuracion_alembic(url), "0006")
    motor = create_engine(url)
    with motor.connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM documentos")).scalar() == 1
        assert not {"escaneos", "escaneo_versiones"} & set(inspect(c).get_table_names())
        assert "forma_pago" not in {x["name"] for x in inspect(c).get_columns("documentos")}
    motor.dispose()


def test_la_0008_agrega_propina_e_ice_en_cero_sin_perder_documentos(tmp_path):
    url = f"sqlite:///{tmp_path}/con_datos_0007.db"
    command.upgrade(configuracion_alembic(url), "0007")
    motor = create_engine(url)
    with motor.begin() as c:
        c.execute(text(
            "INSERT INTO documentos (id, contribuyente_id, tipo, operacion, origen, numero, fecha_emision, emisor_ruc,"
            " emisor_razon_social, base_imponible, iva, total, estado, creado_en, actualizado_en) VALUES"
            " (9, 1, 'factura', 'compra', 'sri', '001-001-000000002', '2026-11-03', '1790012345001', 'Proveedor',"
            " 100, 15, 115, 'validado', '2026-11-03 00:00:00', '2026-11-03 00:00:00')"))
    command.upgrade(configuracion_alembic(url), "head")
    with motor.connect() as c:
        assert c.execute(text("SELECT total, propina, ice, beneficiario, emisor_actividad FROM documentos")).one() == (
            115, 0, 0, None, None)
    motor.dispose()
