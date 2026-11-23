import sqlite3
from datetime import date, datetime

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import IntegrityError

from amsa_ht.db.arranque import preparar_base
from amsa_ht.db.migrar import revision_actual, revision_esperada
from amsa_ht.db.modelos import (
    AreaParo,
    Base,
    Bitacora,
    CausaParo,
    EventoParo,
    Linea,
    Parametro,
    RegistroTurno,
    SubareaParo,
    Turno,
)
from amsa_ht.servicios import parametros


def test_crea_las_16_tablas(motor):
    tablas = set(inspect(motor).get_table_names()) - {"alembic_version"}
    assert tablas == set(Base.metadata.tables)
    assert len(tablas) == 16


def test_la_migracion_coincide_con_los_modelos(motor):
    """Si alguien cambia un modelo sin crear su migración, esta prueba falla."""
    with motor.connect() as conexion:
        diferencias = compare_metadata(MigrationContext.configure(conexion), Base.metadata)
    assert diferencias == []


def test_esquema_al_dia(motor):
    assert revision_actual(motor) == revision_esperada() == "0007"


def test_ajustes_sqlite(motor):
    with motor.connect() as conexion:
        assert conexion.execute(text("PRAGMA foreign_keys")).scalar() == 1
        assert conexion.execute(text("PRAGMA journal_mode")).scalar() == "wal"


def test_semilla(sesion):
    turnos = list(sesion.scalars(select(Turno).order_by(Turno.orden)))
    assert [(t.nombre, t.horas_disponibles) for t in turnos] == [("1°", 8.0), ("2°", 7.5), ("3°", 8.5)]
    assert turnos[2].hora_fin < turnos[2].hora_inicio  # el 3° termina al día siguiente
    assert sesion.scalar(select(Linea.nombre)) == "DISA"


def test_arrancar_dos_veces_no_duplica(config):
    preparar_base(config).dispose()
    motor = preparar_base(config)
    with motor.connect() as conexion:
        assert conexion.execute(select(func.count()).select_from(Turno)).scalar() == 3
        assert conexion.execute(select(func.count()).select_from(Parametro)).scalar() == len(parametros.DEFINICIONES)
    motor.dispose()


def test_llaves_foraneas_se_validan(sesion):
    sesion.add(SubareaParo(area_id=999, nombre="No existe"))
    with pytest.raises(IntegrityError):
        sesion.commit()


def test_paro_acumulado_no_lleva_horas(sesion):
    area = AreaParo(nombre="Mantenimiento", categoria="no_planificado")
    sesion.add(area)
    sesion.flush()
    causa = CausaParo(area_id=area.id, nombre="Hornos")
    turno = sesion.scalar(select(Turno).where(Turno.clave == "1"))
    linea = sesion.scalar(select(Linea))
    registro = RegistroTurno(fecha_produccion=date(2026, 9, 1), turno_id=turno.id, linea_id=linea.id, horas_disponibles=8)
    sesion.add_all([causa, registro])
    sesion.flush()

    sesion.add(EventoParo(registro_turno_id=registro.id, causa_id=causa.id, modo="acumulado", minutos=97))
    sesion.flush()  # válido

    sesion.add(EventoParo(registro_turno_id=registro.id, causa_id=causa.id, modo="acumulado", minutos=5,
                          inicio=datetime(2026, 9, 1, 7, 0), fin=datetime(2026, 9, 1, 7, 5)))
    with pytest.raises(IntegrityError):
        sesion.flush()


def test_categoria_de_area_invalida(sesion):
    sesion.add(AreaParo(nombre="Otra", categoria="perdida"))
    with pytest.raises(IntegrityError):
        sesion.commit()


# ---------------------------------------------------------------- parámetros


def test_parametros_iniciales(sesion):
    v = parametros.vigentes(sesion, date(2026, 10, 28))
    assert v["ritmo_moldes_h"] == 195
    assert v["pct_desecho"] == 2.0
    assert (v["obj_disponibilidad"], v["obj_rendimiento"], v["obj_calidad"]) == (85, 90, 98)
    assert v["obj_egp"] == 74.97
    assert round(parametros.tiempo_ciclo_s(v["ritmo_moldes_h"]), 2) == 18.46
    assert [parametros.meta_moldes(195, h) for h in (8, 7.5, 8.5)] == [1560, 1463, 1658]


@pytest.mark.parametrize("valor", [189, 221, 195.5])
def test_ritmo_fuera_de_rango_se_rechaza(sesion, valor):
    with pytest.raises(parametros.ParametroInvalido):
        parametros.fijar(sesion, "ritmo_moldes_h", valor, date(2026, 11, 1), "prueba")


def test_cambio_de_ritmo_con_vigencia_y_bitacora(sesion):
    parametros.fijar(sesion, "ritmo_moldes_h", 205, date(2026, 11, 1), "Prueba de línea a 205")
    assert parametros.valor_vigente(sesion, "ritmo_moldes_h", date(2026, 10, 31)) == 195
    assert parametros.valor_vigente(sesion, "ritmo_moldes_h", date(2026, 11, 1)) == 205
    entrada = sesion.scalar(select(Bitacora).where(Bitacora.tabla == "parametro"))
    assert entrada.antes["valor"] == 195 and entrada.despues["valor"] == 205
    assert entrada.motivo == "Prueba de línea a 205"


def test_objetivo_egp_se_recalcula(sesion):
    parametros.fijar(sesion, "obj_disponibilidad", 88, date(2026, 11, 1), "Objetivo más retador")
    assert parametros.vigentes(sesion, date(2026, 11, 2))["obj_egp"] == round(88 * 90 * 98 / 10_000, 2)


def test_cambio_sin_motivo_se_rechaza(sesion):
    with pytest.raises(parametros.ParametroInvalido):
        parametros.fijar(sesion, "pct_desecho", 3, date(2026, 11, 1), "  ")


def test_actualiza_una_base_de_la_entrega_1b(config):
    """Una base creada con la Entrega 1b (esquema 0001) pasa a la última versión sin perder datos."""
    from alembic import command

    from amsa_ht.config import asegurar_dir_local
    from amsa_ht.db.migrar import _config_alembic
    from amsa_ht.db.sesion import crear_motor

    asegurar_dir_local(config)
    motor = crear_motor(config.url_db)
    cfg = _config_alembic()
    with motor.begin() as conexion:
        cfg.attributes["connection"] = conexion
        command.upgrade(cfg, "0001")
        conexion.execute(text("INSERT INTO area_paro (nombre, categoria, orden) VALUES ('Calidad', 'no_planificado', 1)"))
    motor.dispose()

    motor = preparar_base(config)
    assert revision_actual(motor) == "0007"
    with motor.connect() as conexion:
        assert conexion.execute(text("SELECT nombre FROM area_paro")).scalar() == "Calidad"
        assert "encabezado_excel" in inspect(conexion).get_table_names()
        columnas = {c["name"] for c in inspect(conexion).get_columns("registro_turno")}
        assert {"ritmo_moldes_h", "modo_moldes", "contador_inicial"} <= columnas
        assert "lectura" in {c["name"] for c in inspect(conexion).get_columns("produccion_hora")}
    motor.dispose()


def test_actualiza_una_base_de_la_entrega_2b(config):
    """Un turno capturado con la 2b (esquema 0002) conserva sus datos y queda con el ritmo de Configuración."""
    from alembic import command

    from amsa_ht.config import asegurar_dir_local
    from amsa_ht.db.migrar import _config_alembic
    from amsa_ht.db.sesion import crear_motor

    asegurar_dir_local(config)
    motor = crear_motor(config.url_db)
    cfg = _config_alembic()
    with motor.begin() as conexion:
        cfg.attributes["connection"] = conexion
        command.upgrade(cfg, "0002")
        conexion.execute(text("INSERT INTO linea (nombre, activa) VALUES ('DISA', 1)"))
        conexion.execute(text("INSERT INTO turno (clave, nombre, hora_inicio, hora_fin, horas_disponibles, orden, activo)"
                              " VALUES ('1', '1°', '06:00:00', '14:00:00', 8, 1, 1)"))
        conexion.execute(text("INSERT INTO registro_turno (fecha_produccion, turno_id, linea_id, horas_disponibles, opero, estado)"
                              " VALUES ('2026-09-01', 1, 1, 8, 1, 'borrador')"))
    motor.dispose()

    motor = preparar_base(config)
    with motor.connect() as conexion:
        fila = conexion.execute(text("SELECT fecha_produccion, ritmo_moldes_h FROM registro_turno")).one()
    assert tuple(fila) == ("2026-09-01", None)
    motor.dispose()


def test_actualiza_una_base_de_la_entrega_2d(config):
    """Los encabezados de Excel de la columna causa_paro.clave_excel pasan a la tabla encabezado_excel."""
    from alembic import command

    from amsa_ht.config import asegurar_dir_local
    from amsa_ht.db.migrar import _config_alembic
    from amsa_ht.db.sesion import crear_motor

    asegurar_dir_local(config)
    motor = crear_motor(config.url_db)
    cfg = _config_alembic()
    with motor.begin() as conexion:
        cfg.attributes["connection"] = conexion
        command.upgrade(cfg, "0004")
        conexion.execute(text("INSERT INTO area_paro (nombre, categoria, orden) VALUES ('Mantenimiento', 'no_planificado', 1)"))
        conexion.execute(text("INSERT INTO causa_paro (area_id, nombre, clave_excel, activa) VALUES "
                              "(1, 'Hornos', 'MANTENIMIENTO|MTTO-HORNOS|HORNOS', 1), (1, 'Grúa', NULL, 1)"))
        # Un turno con un paro que apunta a la causa: la tabla de causas se recrea sin romperlo.
        conexion.execute(text("INSERT INTO linea (nombre, activa) VALUES ('DISA', 1)"))
        conexion.execute(text("INSERT INTO turno (clave, nombre, hora_inicio, hora_fin, horas_disponibles, orden, activo)"
                              " VALUES ('1', '1°', '06:00:00', '14:00:00', 8, 1, 1)"))
        conexion.execute(text("INSERT INTO registro_turno (fecha_produccion, turno_id, linea_id, horas_disponibles, opero, estado)"
                              " VALUES ('2026-09-01', 1, 1, 8, 1, 'borrador')"))
        conexion.execute(text("INSERT INTO evento_paro (registro_turno_id, causa_id, modo, minutos) VALUES (1, 1, 'acumulado', 97)"))
    motor.dispose()

    motor = preparar_base(config)
    with motor.connect() as conexion:
        filas = conexion.execute(text("SELECT clave, causa_id FROM encabezado_excel")).all()
        assert [tuple(f) for f in filas] == [("MANTENIMIENTO|MTTO-HORNOS|HORNOS", 1)]
        assert "clave_excel" not in {c["name"] for c in inspect(conexion).get_columns("causa_paro")}
        assert conexion.execute(text("SELECT causa_id, minutos FROM evento_paro")).one() == (1, 97)
        assert conexion.execute(text("PRAGMA foreign_keys")).scalar() == 1
    motor.dispose()


def test_respalda_la_base_antes_de_migrar(config):
    from alembic import command

    from amsa_ht.config import asegurar_dir_local
    from amsa_ht.db.migrar import _config_alembic
    from amsa_ht.db.sesion import crear_motor

    preparar_base(config).dispose()                       # base nueva: no hay nada que respaldar
    assert not (config.dir_datos / "respaldos").exists()

    config.ruta_db.unlink()
    asegurar_dir_local(config)
    motor = crear_motor(config.url_db)
    cfg = _config_alembic()
    with motor.begin() as conexion:
        cfg.attributes["connection"] = conexion
        command.upgrade(cfg, "0004")
        conexion.execute(text("INSERT INTO area_paro (nombre, categoria, orden) VALUES ('Calidad', 'no_planificado', 1)"))
    motor.dispose()

    preparar_base(config).dispose()
    copias = list((config.dir_datos / "respaldos").glob("antes-de-0007-desde-0004-*.db"))
    assert len(copias) == 1
    with sqlite3.connect(copias[0]) as copia:
        assert copia.execute("SELECT version_num FROM alembic_version").fetchone() == ("0004",)
        assert copia.execute("SELECT nombre FROM area_paro").fetchone() == ("Calidad",)
    preparar_base(config).dispose()                       # ya al día: no repite el respaldo
    assert len(list((config.dir_datos / "respaldos").glob("*.db"))) == 1
