"""Nombre, rutas y ajustes de la app.

El nombre VISIBLE vive solo en las constantes APP_*. El nombre INTERNO (paquete
amsa_ht, carpeta de datos AMSA-HT, variables AMSA_HT_*) no cambia aunque la app
se renombre: así los datos y respaldos existentes se siguen encontrando.

La base vive en el disco de la PC del supervisor. El fileserver solo recibe
respaldos y exportaciones: SQLite sobre una carpeta de red puede corromperse.

Variables de entorno opcionales:
    AMSA_HT_DATOS      carpeta de la base (por defecto %LOCALAPPDATA%\\AMSA-HT)
    AMSA_HT_RESPALDOS  carpeta de respaldos en el fileserver, p. ej. \\\\fileserver\\Produccion\\AMSA-HT
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# --- Nombre visible: cambiar aquí renombra la app en todas las pantallas ---
APP_SIGLA = "AMSA"
APP_DESCRIPTOR = "Hourly Tracking"
APP_NOMBRE = f"{APP_SIGLA} – {APP_DESCRIPTOR}"
APP_EMPRESA = "DANA Autometales"

# --- Identificador interno: no cambiar una vez que haya datos en planta ---
APP_ID = "AMSA-HT"
ARCHIVO_DB = "amsa_ht.db"

PAQUETE_DIR = Path(__file__).resolve().parent


def _dir_datos_por_defecto() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / APP_ID
    return Path.home() / ".amsa-ht"


@dataclass(frozen=True)
class Config:
    dir_datos: Path
    dir_respaldos: Path | None = None
    host: str = "127.0.0.1"
    puerto: int = 0  # 0 = el sistema elige un puerto libre

    @property
    def ruta_db(self) -> Path:
        return self.dir_datos / ARCHIVO_DB

    @property
    def url_db(self) -> str:
        return f"sqlite:///{self.ruta_db.as_posix()}"


def cargar() -> Config:
    dir_datos = Path(os.environ.get("AMSA_HT_DATOS") or _dir_datos_por_defecto())
    respaldos = os.environ.get("AMSA_HT_RESPALDOS")
    return Config(dir_datos=dir_datos, dir_respaldos=Path(respaldos) if respaldos else None)


def es_ruta_de_red(ruta: Path) -> bool:
    """True si la ruta es UNC (\\\\servidor\\carpeta) o una unidad mapeada de red."""
    texto = str(ruta)
    if texto.startswith(("\\\\", "//")):
        return True
    if os.name == "nt":
        import ctypes

        unidad = Path(ruta).resolve().drive  # 'C:'
        if unidad:
            DRIVE_REMOTE = 4
            return ctypes.windll.kernel32.GetDriveTypeW(unidad + "\\") == DRIVE_REMOTE
    return False


def asegurar_dir_local(config: Config) -> None:
    """Crea la carpeta de datos y se niega a usar una unidad de red."""
    if es_ruta_de_red(config.dir_datos):
        raise RuntimeError(
            f"La base de {APP_NOMBRE} debe estar en el disco de esta PC, no en una unidad de red. "
            "Los respaldos sí van al fileserver (AMSA_HT_RESPALDOS)."
        )
    config.dir_datos.mkdir(parents=True, exist_ok=True)
