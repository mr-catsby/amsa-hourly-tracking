"""Prepara la base al abrir la app: carpeta local, esquema al día y datos iniciales."""

from __future__ import annotations

from sqlalchemy import Engine

from amsa_ht.config import Config, asegurar_dir_local
from amsa_ht.db.migrar import actualizar_esquema
from amsa_ht.db.semilla import sembrar
from amsa_ht.db.sesion import crear_fabrica, crear_motor


def preparar_base(config: Config) -> Engine:
    asegurar_dir_local(config)
    motor = crear_motor(config.url_db)
    actualizar_esquema(motor)
    with crear_fabrica(motor)() as sesion:
        sembrar(sesion)
    return motor
