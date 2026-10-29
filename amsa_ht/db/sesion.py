"""Motor SQLite con los ajustes que la app necesita en cada conexión."""

from __future__ import annotations

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker


def crear_motor(url: str) -> Engine:
    motor = create_engine(url, connect_args={"timeout": 15})

    @event.listens_for(motor, "connect")
    def _al_conectar(conexion_dbapi, _registro):
        cursor = conexion_dbapi.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")   # SQLite no valida llaves foráneas si no se pide
        cursor.execute("PRAGMA journal_mode=WAL")  # seguro: la base está en el disco local
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()

    return motor


def crear_fabrica(motor: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=motor, expire_on_commit=False)
