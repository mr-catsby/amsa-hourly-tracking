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


def actualizar_esquema(motor: Engine) -> None:
    cfg = _config_alembic()
    with motor.begin() as conexion:
        cfg.attributes["connection"] = conexion
        command.upgrade(cfg, "head")


def revision_actual(motor: Engine) -> str | None:
    with motor.connect() as conexion:
        return MigrationContext.configure(conexion).get_current_revision()


def revision_esperada() -> str | None:
    return ScriptDirectory.from_config(_config_alembic()).get_current_head()
