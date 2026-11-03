"""Prepara la base al abrir la app: carpeta local, esquema al día y datos iniciales."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from sqlalchemy import Engine

from amsa_ht.config import Config, asegurar_dir_local
from amsa_ht.db.migrar import actualizar_esquema, revision_actual, revision_esperada
from amsa_ht.db.semilla import sembrar
from amsa_ht.db.sesion import crear_fabrica, crear_motor

CARPETA_RESPALDOS = "respaldos"


def respaldar_antes_de_migrar(config: Config, motor: Engine) -> Path | None:
    """Copia la base antes de aplicar migraciones pendientes (una base nueva no se respalda).

    Usa la copia en línea de SQLite, que es segura aunque la base esté en modo WAL.
    La copia queda en la carpeta de datos, en respaldos/antes-de-<versión>-<fecha>.db.
    """
    actual, esperada = revision_actual(motor), revision_esperada()
    if actual is None or actual == esperada or not config.ruta_db.exists():
        return None
    carpeta = config.dir_datos / CARPETA_RESPALDOS
    carpeta.mkdir(exist_ok=True)
    destino = carpeta / f"antes-de-{esperada}-desde-{actual}-{datetime.now():%Y%m%d-%H%M%S}.db"
    with sqlite3.connect(config.ruta_db) as origen, sqlite3.connect(destino) as copia:
        origen.backup(copia)
        copia.execute("PRAGMA journal_mode=DELETE")  # un solo archivo, fácil de copiar o restaurar
    origen.close()
    copia.close()
    return destino


def preparar_base(config: Config) -> Engine:
    asegurar_dir_local(config)
    motor = crear_motor(config.url_db)
    respaldar_antes_de_migrar(config, motor)
    actualizar_esquema(motor)
    with crear_fabrica(motor)() as sesion:
        sembrar(sesion)
    return motor
