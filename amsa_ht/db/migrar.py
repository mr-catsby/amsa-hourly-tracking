"""Lleva la base a la última versión del esquema al arrancar la app."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine

DIR_MIGRACIONES = Path(__file__).resolve().parent / "migraciones"


def _config_alembic() -> AlembicConfig:
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(DIR_MIGRACIONES).replace("%", "%%"))
    return cfg


class MigracionInvalida(RuntimeError):
    pass


def actualizar_esquema(motor: Engine) -> None:
    """Aplica las migraciones pendientes.

    En SQLite algunos cambios recrean la tabla (copiar, borrar la vieja, renombrar).
    Con las llaves foráneas activas, borrar la vieja fallaría si otras filas la
    referencian (p. ej. paros que apuntan a una causa). Se apagan solo durante la
    migración, fuera de la transacción como exige SQLite, y antes de confirmar se
    verifica que ninguna referencia quedó rota.
    """
    cfg = _config_alembic()
    with motor.connect() as conexion:
        conexion.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conexion.commit()
        try:
            with conexion.begin():
                cfg.attributes["connection"] = conexion
                command.upgrade(cfg, "head")
                rotas = conexion.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
                if rotas:
                    raise MigracionInvalida(f"La migración dejó referencias rotas: {rotas[:5]}")
        finally:
            conexion.exec_driver_sql("PRAGMA foreign_keys=ON")
            conexion.commit()


def revision_actual(motor: Engine) -> str | None:
    with motor.connect() as conexion:
        return MigrationContext.configure(conexion).get_current_revision()


def revision_esperada() -> str | None:
    return ScriptDirectory.from_config(_config_alembic()).get_current_head()
