"""Aplicación web (FastAPI + Jinja2). La ventana de escritorio la abre escritorio.py.

Desarrollo con recarga automática:
    uvicorn amsa_ht.main:crear_app --factory --reload
"""

from __future__ import annotations

from datetime import date

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select

from amsa_ht import __version__
from amsa_ht.config import (
    APP_DESCRIPTOR,
    APP_EMPRESA,
    APP_NOMBRE,
    APP_SIGLA,
    PAQUETE_DIR,
    Config,
    cargar,
)
from amsa_ht.db.arranque import preparar_base
from amsa_ht.db.migrar import revision_actual
from amsa_ht.db.modelos import AreaParo, Base, CausaParo, NumeroParte, SubareaParo, Turno
from amsa_ht.db.sesion import crear_fabrica
from amsa_ht.servicios import parametros

SECCIONES = [
    ("resumen", "Resumen", "/"),
    ("tiempo_muerto", "Tiempo muerto", None),
    ("hora_x_hora", "Hora × hora", None),
    ("captura", "Captura", None),
    ("configuracion", "Configuración", None),
]


CATEGORIAS = {
    "no_planificado": "No planificado",
    "por_equipo": "Por equipo",
    "planificado": "Planificado (no resta disponibilidad)",
}


def _miles(valor: float) -> str:
    return f"{valor:,.0f}"


def crear_app(config: Config | None = None) -> FastAPI:
    config = config or cargar()
    motor = preparar_base(config)
    fabrica = crear_fabrica(motor)

    app = FastAPI(title=APP_NOMBRE, version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.config = config
    app.state.motor = motor
    app.state.fabrica = fabrica
    app.mount("/static", StaticFiles(directory=PAQUETE_DIR / "static"), name="static")

    plantillas = Jinja2Templates(directory=PAQUETE_DIR / "web" / "plantillas")
    plantillas.env.globals.update(
        app_nombre=APP_NOMBRE, app_sigla=APP_SIGLA, app_descriptor=APP_DESCRIPTOR,
        app_empresa=APP_EMPRESA, version=__version__, secciones=SECCIONES,
    )
    plantillas.env.filters["miles"] = _miles

    @app.get("/", response_class=HTMLResponse)
    def inicio(request: Request):
        hoy = date.today()
        with fabrica() as sesion:
            turnos = list(sesion.scalars(select(Turno).order_by(Turno.orden)))
            vigentes = parametros.vigentes(sesion, hoy)
            tablas = len(Base.metadata.tables)
            areas = sesion.execute(
                select(AreaParo.nombre, AreaParo.categoria, func.count(CausaParo.id))
                .outerjoin(CausaParo, CausaParo.area_id == AreaParo.id)
                .group_by(AreaParo.id)
                .order_by(AreaParo.orden)
            ).all()
            catalogos = {
                "areas": len(areas),
                "subareas": sesion.scalar(select(func.count()).select_from(SubareaParo)),
                "causas": sesion.scalar(select(func.count()).select_from(CausaParo)),
                "partes": sesion.scalar(select(func.count()).select_from(NumeroParte)),
            }
        ritmo = vigentes["ritmo_moldes_h"]
        return plantillas.TemplateResponse(
            request,
            "inicio.html",
            {
                "activa": "resumen",
                "config": config,
                "revision": revision_actual(motor),
                "tablas": tablas,
                "turnos": [(t, parametros.meta_moldes(ritmo, t.horas_disponibles)) for t in turnos],
                "p": vigentes,
                "ciclo": parametros.tiempo_ciclo_s(ritmo),
                "areas": areas,
                "catalogos": catalogos,
                "categorias": CATEGORIAS,
            },
        )

    @app.get("/salud")
    def salud():
        with fabrica() as sesion:
            turnos = sesion.scalar(select(func.count()).select_from(Turno))
        return {"estado": "ok", "version": __version__, "esquema": revision_actual(motor), "turnos": turnos}

    return app
