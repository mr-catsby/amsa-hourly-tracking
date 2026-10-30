"""Aplicación web (FastAPI + Jinja2). La ventana de escritorio la abre escritorio.py.

Desarrollo con recarga automática:
    uvicorn amsa_ht.main:crear_app --factory --reload
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from amsa_ht import __version__
from amsa_ht.config import APP_NOMBRE, PAQUETE_DIR, Config, cargar
from amsa_ht.db.arranque import preparar_base
from amsa_ht.db.sesion import crear_fabrica
from amsa_ht.web.plantillas import crear_plantillas
from amsa_ht.web.rutas import captura, horas, inicio


def crear_app(config: Config | None = None) -> FastAPI:
    config = config or cargar()
    motor = preparar_base(config)

    app = FastAPI(title=APP_NOMBRE, version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.config = config
    app.state.motor = motor
    app.state.fabrica = crear_fabrica(motor)
    app.state.plantillas = crear_plantillas()
    app.mount("/static", StaticFiles(directory=PAQUETE_DIR / "static"), name="static")
    app.include_router(inicio.router)
    app.include_router(captura.router)
    app.include_router(horas.router)
    return app
