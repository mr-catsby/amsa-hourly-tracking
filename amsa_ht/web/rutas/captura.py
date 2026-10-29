"""Pantalla Captura: abrir el turno y registrar moldes por número de parte.

Formularios HTML normales (POST y redirección), sin JavaScript: funcionan igual
en la ventana de escritorio y en cualquier navegador.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from amsa_ht.servicios import captura as cap
from amsa_ht.web.plantillas import render

router = APIRouter(prefix="/captura")


def _ir(registro_id: int, ancla: str = "") -> RedirectResponse:
    return RedirectResponse(f"/captura/{registro_id}{ancla}", status_code=303)


# ---------------------------------------------------------------- elegir y abrir turno


def _pantalla_inicio(request: Request, sesion, error: str | None = None, valores: dict | None = None,
                     status_code: int = 200):
    fecha, turno = cap.turno_sugerido(sesion, datetime.now())
    valores = valores or {"fecha": fecha.isoformat(), "turno_id": str(turno.id), "team_leader": ""}
    return render(request, "captura_inicio.html", {
        "activa": "captura",
        "turnos": cap.turnos_activos(sesion),
        "recientes": cap.recientes(sesion),
        "valores": valores,
        "hoy": datetime.now().date().isoformat(),
        "error": error,
    }, status_code=status_code)


@router.get("", response_class=HTMLResponse)
def inicio(request: Request):
    with request.app.state.fabrica() as sesion:
        return _pantalla_inicio(request, sesion)


@router.post("/abrir")
async def abrir(request: Request):
    form = await request.form()
    valores = {k: str(form.get(k, "")) for k in ("fecha", "turno_id", "team_leader")}
    with request.app.state.fabrica() as sesion:
        try:
            registro = cap.abrir_turno(sesion, valores["fecha"], valores["turno_id"], valores["team_leader"])
        except cap.CapturaInvalida as e:
            return _pantalla_inicio(request, sesion, str(e), valores, status_code=400)
        return _ir(registro.id)


# ---------------------------------------------------------------- turno abierto


def _registro(sesion, registro_id: int):
    try:
        return cap.obtener(sesion, registro_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="No existe ese turno.") from None


def _pantalla_turno(request: Request, sesion, registro, error: str | None = None,
                    error_fila: int | None = None, valores: dict | None = None, status_code: int = 200):
    return render(request, "captura_turno.html", {
        "activa": "captura",
        "r": registro,
        "res": cap.resumen(sesion, registro),
        "partes": cap.catalogo_partes(sesion),
        "editable": registro.estado == "borrador",
        "error": error,
        "error_fila": error_fila,  # None = formulario de alta; un id = esa fila
        "valores": valores or {},
    }, status_code=status_code)


@router.get("/{registro_id}", response_class=HTMLResponse)
def turno(request: Request, registro_id: int):
    with request.app.state.fabrica() as sesion:
        return _pantalla_turno(request, sesion, _registro(sesion, registro_id))


@router.post("/{registro_id}/datos")
async def datos(request: Request, registro_id: int):
    form = await request.form()
    with request.app.state.fabrica() as sesion:
        registro = _registro(sesion, registro_id)
        try:
            cap.actualizar_datos(sesion, registro, str(form.get("team_leader", "")), form.get("opero") == "si")
        except cap.CapturaInvalida as e:
            return _pantalla_turno(request, sesion, registro, str(e), status_code=400)
        return _ir(registro_id)


@router.post("/{registro_id}/partes")
async def agregar(request: Request, registro_id: int):
    form = {k: str(v) for k, v in (await request.form()).items()}
    with request.app.state.fabrica() as sesion:
        registro = _registro(sesion, registro_id)
        try:
            cap.agregar_parte(sesion, registro, form)
        except cap.CapturaInvalida as e:
            return _pantalla_turno(request, sesion, registro, str(e), valores=form, status_code=400)
        return _ir(registro_id, "#produccion")


@router.post("/{registro_id}/partes/{produccion_id}")
async def actualizar(request: Request, registro_id: int, produccion_id: int):
    form = {k: str(v) for k, v in (await request.form()).items()}
    with request.app.state.fabrica() as sesion:
        registro = _registro(sesion, registro_id)
        try:
            cap.actualizar_parte(sesion, registro, produccion_id, form)
        except LookupError:
            raise HTTPException(status_code=404, detail="No existe esa fila.") from None
        except cap.CapturaInvalida as e:
            sesion.rollback()
            registro = _registro(sesion, registro_id)
            return _pantalla_turno(request, sesion, registro, str(e), error_fila=produccion_id,
                                   valores=form, status_code=400)
        return _ir(registro_id, "#produccion")


@router.post("/{registro_id}/partes/{produccion_id}/borrar")
def borrar(request: Request, registro_id: int, produccion_id: int):
    with request.app.state.fabrica() as sesion:
        registro = _registro(sesion, registro_id)
        try:
            cap.borrar_parte(sesion, registro, produccion_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="No existe esa fila.") from None
        except cap.CapturaInvalida as e:
            return _pantalla_turno(request, sesion, registro, str(e), status_code=400)
        return _ir(registro_id, "#produccion")
