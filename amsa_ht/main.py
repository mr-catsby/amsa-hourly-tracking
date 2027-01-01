"""Aplicación web (FastAPI + Jinja2). La ventana de escritorio la abre escritorio.py.

Desarrollo con recarga automática:
    uvicorn amsa_ht.main:crear_app --factory --reload
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from amsa_ht import __version__
from amsa_ht.config import APP_NOMBRE, PAQUETE_DIR, Config, cargar
from amsa_ht.db.arranque import preparar_base
from amsa_ht.db.sesion import crear_fabrica
from amsa_ht.web import sesion
from amsa_ht.web.plantillas import crear_plantillas, render
from amsa_ht.web.rutas import captura, configuracion, cuentas, horas, inicio, tiempo_muerto


def crear_app(config: Config | None = None) -> FastAPI:
    config = config or cargar()
    motor = preparar_base(config)

    app = FastAPI(title=APP_NOMBRE, version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.config = config
    app.state.motor = motor
    app.state.fabrica = crear_fabrica(motor)
    app.state.plantillas = crear_plantillas()
    app.mount("/static", StaticFiles(directory=PAQUETE_DIR / "static"), name="static")
    app.include_router(cuentas.router)
    app.include_router(configuracion.router)
    app.include_router(inicio.router)
    app.include_router(captura.router)
    app.include_router(horas.router)
    app.include_router(tiempo_muerto.router)
    sesion.instalar(app, config.dir_datos)

    @app.exception_handler(StarletteHTTPException)
    async def error_http(request: Request, exc: StarletteHTTPException):
        if "text/html" not in request.headers.get("accept", "") and request.method == "GET":
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        return render(request, "error.html", {"codigo": exc.status_code, "detalle": exc.detail,
                                              "activa": None}, status_code=exc.status_code)

    return app
