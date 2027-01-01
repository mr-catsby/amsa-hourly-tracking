"""Pantalla de inicio (estado de la base, catálogos y parámetros) y /salud."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select

from amsa_ht import __version__
from amsa_ht.db.migrar import revision_actual
from amsa_ht.db.modelos import AreaParo, Base, CausaParo, NumeroParte, SubareaParo, Turno
from amsa_ht.servicios import categorias, parametros, tablero
from amsa_ht.web.plantillas import render

router = APIRouter()

CATEGORIAS = {
    "no_planificado": "No planificado",
    "por_equipo": "Por equipo",
    "planificado": "Planificado (no resta disponibilidad)",
}


@router.get("/", response_class=HTMLResponse)
def inicio(request: Request, aviso: str = "", mes: str = ""):
    estado = request.app.state
    with estado.fabrica() as sesion:
        anio, num_mes = tablero.leer_mes(mes, date.today())
        tab = tablero.mes(sesion, anio, num_mes)
        turnos = list(sesion.scalars(select(Turno).order_by(Turno.orden)))
        vigentes = parametros.vigentes(sesion, date.today())
        hoy = categorias.categorias_vigentes(sesion, date.today())
        areas = sesion.execute(
            select(AreaParo.id, AreaParo.nombre, func.count(CausaParo.id))
            .outerjoin(CausaParo, CausaParo.area_id == AreaParo.id)
            .group_by(AreaParo.id)
            .order_by(AreaParo.orden)
        ).all()
        areas = [(nombre, hoy[area_id], n) for area_id, nombre, n in areas]  # categoría vigente hoy
        catalogos = {
            "areas": len(areas),
            "subareas": sesion.scalar(select(func.count()).select_from(SubareaParo)),
            "causas": sesion.scalar(select(func.count()).select_from(CausaParo)),
            "partes": sesion.scalar(select(func.count()).select_from(NumeroParte)),
        }
    ritmo = vigentes["ritmo_moldes_h"]
    return render(request, "inicio.html", {
        "aviso": {"contrasena": "Contraseña actualizada."}.get(aviso),
        "activa": "resumen",
        "config": estado.config,
        "revision": revision_actual(estado.motor),
        "tablas": len(Base.metadata.tables),
        "turnos": [(t, parametros.meta_moldes(ritmo, t.horas_disponibles)) for t in turnos],
        "p": vigentes,
        "ciclo": parametros.tiempo_ciclo_s(ritmo),
        "areas": areas,
        "catalogos": catalogos,
        "categorias": CATEGORIAS,
        "tab": tab,
    })


@router.get("/salud")
def salud(request: Request):
    estado = request.app.state
    with estado.fabrica() as sesion:
        turnos = sesion.scalar(select(func.count()).select_from(Turno))
    return {"estado": "ok", "version": __version__, "esquema": revision_actual(estado.motor), "turnos": turnos}
