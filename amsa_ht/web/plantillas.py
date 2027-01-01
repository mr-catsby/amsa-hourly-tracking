"""Motor de plantillas compartido por todas las pantallas."""

from __future__ import annotations

from fastapi import Request
from fastapi.templating import Jinja2Templates

from amsa_ht import __version__
from amsa_ht.config import APP_DESCRIPTOR, APP_EMPRESA, APP_NOMBRE, APP_SIGLA, PAQUETE_DIR

SECCIONES = [
    ("resumen", "Resumen", "/"),
    ("tiempo_muerto", "Tiempo muerto", "/tiempomuerto"),
    ("hora_x_hora", "Hora × hora", "/horaxhora"),
    ("captura", "Captura", "/captura"),
    ("configuracion", "Configuración", "/configuracion"),
]

MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def _miles(valor: float | None) -> str:
    return "—" if valor is None else f"{valor:,.0f}"


def _pct(valor: float | None, decimales: int = 1) -> str:
    return "—" if valor is None else f"{valor:.{decimales}f} %"


def _fecha_corta(valor) -> str:
    return f"{valor.day} {MESES[valor.month - 1]} {valor.year}"


def crear_plantillas() -> Jinja2Templates:
    plantillas = Jinja2Templates(directory=PAQUETE_DIR / "web" / "plantillas")
    plantillas.env.globals.update(
        app_nombre=APP_NOMBRE, app_sigla=APP_SIGLA, app_descriptor=APP_DESCRIPTOR,
        app_empresa=APP_EMPRESA, version=__version__, secciones=SECCIONES,
    )
    plantillas.env.filters.update(miles=_miles, pct=_pct, fecha_corta=_fecha_corta)
    return plantillas


def render(request: Request, nombre: str, contexto: dict, status_code: int = 200):
    return request.app.state.plantillas.TemplateResponse(request, nombre, contexto, status_code=status_code)
