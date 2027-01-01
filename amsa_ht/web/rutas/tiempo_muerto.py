"""Pantalla Tiempo muerto: Pareto del mes por área y por causa."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from amsa_ht.servicios import captura as cap
from amsa_ht.servicios import tablero, tiempo_muerto
from amsa_ht.servicios.categorias import CATEGORIA_TEXTO
from amsa_ht.web.plantillas import render

router = APIRouter(prefix="/tiempomuerto")


@router.get("", response_class=HTMLResponse)
def pantalla(request: Request, mes: str = "", turno: str = "", alcance: str = "perdidas"):
    with request.app.state.fabrica() as sesion:
        turnos = cap.turnos_activos(sesion)
        claves = {t.clave for t in turnos}
        anio, num_mes = tablero.leer_mes(mes, date.today())
        tm = tiempo_muerto.mes(sesion, anio, num_mes, turno if turno in claves else None, alcance)
        return render(request, "tiempo_muerto.html", {
            "activa": "tiempo_muerto",
            "tm": tm,
            "turnos": turnos,
            "alcances": {k: v[0] for k, v in tiempo_muerto.ALCANCES.items()},
            "categorias": CATEGORIA_TEXTO,
        })
