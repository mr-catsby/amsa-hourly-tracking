"""Pantalla Captura: abrir el turno y registrar moldes por número de parte.

Formularios HTML normales (POST y redirección), sin JavaScript: funcionan igual
en la ventana de escritorio y en cualquier navegador.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from amsa_ht.servicios import captura as cap
from amsa_ht.servicios import cierre, egp, paros
from amsa_ht.web.plantillas import render
from amsa_ht.web.sesion import exigir, usuario_id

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
            registro = cap.abrir_turno(sesion, valores["fecha"], valores["turno_id"], valores["team_leader"],
                                       usuario_id=usuario_id(request))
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
                    error_fila: int | None = None, valores: dict | None = None, status_code: int = 200,
                    seccion: str = "produccion"):
    registro_paros = paros.cargar(sesion, registro.id)
    # El error y lo escrito se muestran en la sección que los produjo;
    # error_fila: None = formulario de alta, un id = esa fila.
    en_prod, en_paros = seccion == "produccion", seccion == "paros"
    registro = cap.obtener(sesion, registro.id)
    return render(request, "captura_turno.html", {
        "revision": cierre.revisar(sesion, registro.id) if registro.estado == "borrador" else None,
        "historial": cierre.historial(sesion, registro),
        "valores_corr": (valores or {}) if seccion == "correccion" else {},
        "valores_reabrir": (valores or {}) if seccion == "reabrir" else {},
        "activa": "captura",
        "r": registro,
        "res": cap.resumen(sesion, registro),
        "rp": paros.resumen(registro_paros),
        "egp": egp.del_turno(sesion, registro),
        "partes": cap.catalogo_partes(sesion),
        "grupos_causas": paros.opciones_causas(sesion),
        "categorias": paros.CATEGORIA_TEXTO,
        "editable": registro.estado == "borrador",
        "error": error,
        "error_fila": error_fila if en_prod else -1,
        "valores": (valores or {}) if en_prod else {},
        "error_paro": error_fila if en_paros else -1,
        "valores_paro": (valores or {}) if en_paros else {},
        "hay_error_prod": bool(error) and en_prod,
        "hay_error_paro": bool(error) and en_paros,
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


# ---------------------------------------------------------------- paros del turno


def _registro_paros(sesion, registro_id: int):
    try:
        return paros.cargar(sesion, registro_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="No existe ese turno.") from None


@router.post("/{registro_id}/paros")
async def agregar_paro(request: Request, registro_id: int):
    form = {k: str(v) for k, v in (await request.form()).items()}
    with request.app.state.fabrica() as sesion:
        registro = _registro_paros(sesion, registro_id)
        try:
            paros.agregar(sesion, registro, form, usuario_id=usuario_id(request))
        except cap.CapturaInvalida as e:
            sesion.rollback()
            return _pantalla_turno(request, sesion, _registro(sesion, registro_id), str(e), valores=form,
                                   status_code=400, seccion="paros")
        return _ir(registro_id, "#paros")


@router.post("/{registro_id}/paros/{evento_id}")
async def actualizar_paro(request: Request, registro_id: int, evento_id: int):
    form = {k: str(v) for k, v in (await request.form()).items()}
    with request.app.state.fabrica() as sesion:
        registro = _registro_paros(sesion, registro_id)
        try:
            paros.actualizar(sesion, registro, evento_id, form)
        except LookupError:
            raise HTTPException(status_code=404, detail="No existe ese paro.") from None
        except cap.CapturaInvalida as e:
            sesion.rollback()
            return _pantalla_turno(request, sesion, _registro(sesion, registro_id), str(e), error_fila=evento_id,
                                   valores=form, status_code=400, seccion="paros")
        return _ir(registro_id, "#paros")


@router.post("/{registro_id}/paros/{evento_id}/borrar")
def borrar_paro(request: Request, registro_id: int, evento_id: int):
    with request.app.state.fabrica() as sesion:
        registro = _registro_paros(sesion, registro_id)
        try:
            paros.borrar(sesion, registro, evento_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="No existe ese paro.") from None
        except cap.CapturaInvalida as e:
            return _pantalla_turno(request, sesion, _registro(sesion, registro_id), str(e),
                                   status_code=400, seccion="paros")
        return _ir(registro_id, "#paros")


# ---------------------------------------------------------------- cierre, reapertura y correcciones


@router.post("/{registro_id}/cerrar")
async def cerrar(request: Request, registro_id: int):
    yo = exigir(request, "cerrar_turno")
    form = {k: str(v) for k, v in (await request.form()).items()}
    with request.app.state.fabrica() as sesion:
        _registro(sesion, registro_id)
        try:
            cierre.cerrar(sesion, registro_id, yo.id, confirmar=form.get("confirmar") == "si")
        except cap.CapturaInvalida as e:
            sesion.rollback()
            return _pantalla_turno(request, sesion, _registro(sesion, registro_id), str(e), status_code=400,
                                   seccion="cierre")
        return _ir(registro_id, "#cierre")


@router.post("/{registro_id}/reabrir")
async def reabrir(request: Request, registro_id: int):
    yo = exigir(request, "reabrir_turno")
    form = {k: str(v) for k, v in (await request.form()).items()}
    with request.app.state.fabrica() as sesion:
        _registro(sesion, registro_id)
        try:
            cierre.reabrir(sesion, registro_id, yo, form.get("motivo", ""))
        except cap.CapturaInvalida as e:
            sesion.rollback()
            return _pantalla_turno(request, sesion, _registro(sesion, registro_id), str(e), valores=form,
                                   status_code=400, seccion="reabrir")
        return _ir(registro_id, "#cierre")


@router.post("/{registro_id}/programados")
async def corregir_programados(request: Request, registro_id: int):
    yo = exigir(request, "corregir_programados")
    form = {k: str(v) for k, v in (await request.form()).items()}
    with request.app.state.fabrica() as sesion:
        _registro(sesion, registro_id)
        try:
            produccion_id = int(form.get("produccion_id", ""))
        except ValueError:
            produccion_id = -1
        try:
            cierre.corregir_programados(sesion, registro_id, produccion_id, form.get("valor", ""),
                                        form.get("motivo", ""), yo)
        except LookupError:
            return _pantalla_turno(request, sesion, _registro(sesion, registro_id), "Elige el número de parte a corregir.",
                                   valores=form, status_code=400, seccion="correccion")
        except cap.CapturaInvalida as e:
            sesion.rollback()
            return _pantalla_turno(request, sesion, _registro(sesion, registro_id), str(e), valores=form,
                                   status_code=400, seccion="correccion")
        return _ir(registro_id, "#correcciones")
