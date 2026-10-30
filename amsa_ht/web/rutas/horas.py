"""Pantalla Hora × hora: moldes por intervalo, paros por hora, acumulados y ritmo del turno."""

from __future__ import annotations

from datetime import date, datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from amsa_ht.servicios import captura as cap
from amsa_ht.servicios import horas
from amsa_ht.servicios import paros
from amsa_ht.web.plantillas import render
from amsa_ht.web.sesion import usuario_id

router = APIRouter(prefix="/horaxhora")


def _ir(registro_id: int, ancla: str = "") -> RedirectResponse:
    return RedirectResponse(f"/horaxhora/{registro_id}{ancla}", status_code=303)


# ---------------------------------------------------------------- elegir turno


@router.get("", response_class=HTMLResponse)
def inicio(request: Request, fecha: str = "", turno_id: str = ""):
    with request.app.state.fabrica() as sesion:
        sugerida, turno = cap.turno_sugerido(sesion, datetime.now())
        valores = {"fecha": fecha or sugerida.isoformat(), "turno_id": turno_id or str(turno.id)}
        error = None
        if fecha and turno_id:
            try:
                f, t = date.fromisoformat(fecha), int(turno_id)
            except ValueError:
                error = "Elige la fecha y el turno."
            else:
                registro = horas.buscar(sesion, f, t)
                if registro is not None:
                    return _ir(registro.id)
                nombre = next((x.nombre for x in cap.turnos_activos(sesion) if x.id == t), "")
                error = f"El {nombre} turno del {f.day}/{f.month:02d}/{f.year} no está abierto. Ábrelo primero en Captura."
        return render(request, "horas_inicio.html", {
            "activa": "hora_x_hora",
            "turnos": cap.turnos_activos(sesion),
            "recientes": cap.recientes(sesion),
            "valores": valores,
            "hoy": datetime.now().date().isoformat(),
            "error": error,
        }, status_code=400 if error else 200)


# ---------------------------------------------------------------- tablero del turno


def _cargar(sesion, registro_id: int):
    try:
        return horas.cargar(sesion, registro_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="No existe ese turno.") from None


def _pantalla(request: Request, sesion, registro_id: int, *, error: str | None = None, registrar: str | None = None,
              valores_paro: dict | None = None, valores_moldes: dict | None = None, error_acum: int | None = None,
              valores_acum: dict | None = None, valor_ritmo: str | None = None, status_code: int = 200):
    sesion.rollback()  # lo que falló no se guarda; se vuelve a leer lo que sí está en la base
    registro = _cargar(sesion, registro_id)
    t = horas.tablero(sesion, registro)
    if registrar and registrar not in {f.clave for f in t.filas}:
        registrar = None
    return render(request, "horas_turno.html", {
        "activa": "hora_x_hora",
        "r": registro,
        "t": t,
        "dia": horas.turnos_del_dia(sesion, registro.fecha_produccion),
        "grupos_causas": paros.opciones_causas(sesion),
        "categorias": paros.CATEGORIA_TEXTO,
        "editable": registro.estado == "borrador",
        "error": error,
        "registrar": registrar,
        "valores_paro": valores_paro or {},
        "valores_moldes": valores_moldes or {},
        "error_acum": error_acum,
        "valores_acum": valores_acum or {},
        "valor_ritmo": valor_ritmo,
    }, status_code=status_code)


@router.get("/{registro_id}", response_class=HTMLResponse)
def turno(request: Request, registro_id: int, registrar: str = ""):
    with request.app.state.fabrica() as sesion:
        return _pantalla(request, sesion, registro_id, registrar=registrar or None)


async def _formulario(request: Request) -> dict[str, str]:
    return {k: str(v) for k, v in (await request.form()).items()}


@router.post("/{registro_id}/ritmo")
async def ritmo(request: Request, registro_id: int):
    form = await _formulario(request)
    with request.app.state.fabrica() as sesion:
        try:
            horas.fijar_ritmo(sesion, _cargar(sesion, registro_id), form.get("ritmo", ""), usuario_id(request))
        except cap.CapturaInvalida as e:
            return _pantalla(request, sesion, registro_id, error=str(e), valor_ritmo=form.get("ritmo", ""),
                             status_code=400)
        return _ir(registro_id)


@router.post("/{registro_id}/moldes")
async def moldes(request: Request, registro_id: int):
    form = await _formulario(request)
    with request.app.state.fabrica() as sesion:
        try:
            horas.guardar_moldes(sesion, _cargar(sesion, registro_id), form)
        except cap.CapturaInvalida as e:
            return _pantalla(request, sesion, registro_id, error=str(e), valores_moldes=form, status_code=400)
        return _ir(registro_id, "#horas")


@router.post("/{registro_id}/asignar")
async def asignar(request: Request, registro_id: int):
    form = await _formulario(request)
    with request.app.state.fabrica() as sesion:
        try:
            horas.asignar(sesion, _cargar(sesion, registro_id), form)
        except cap.CapturaInvalida as e:
            try:
                evento_id = int(form.get("evento_id", ""))
            except ValueError:
                evento_id = None
            return _pantalla(request, sesion, registro_id, error=str(e), error_acum=evento_id, valores_acum=form,
                             status_code=400)
        return _ir(registro_id, "#acumulados")


@router.post("/{registro_id}/asignaciones/{asignacion_id}/devolver")
def devolver(request: Request, registro_id: int, asignacion_id: int):
    with request.app.state.fabrica() as sesion:
        try:
            horas.devolver(sesion, _cargar(sesion, registro_id), asignacion_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="No existe esa asignación.") from None
        except cap.CapturaInvalida as e:
            return _pantalla(request, sesion, registro_id, error=str(e), status_code=400)
        return _ir(registro_id, "#acumulados")


@router.post("/{registro_id}/paros")
async def registrar_paro(request: Request, registro_id: int):
    """Paro con hora registrado desde su intervalo; las mismas reglas que en Captura."""
    form = await _formulario(request)
    form["modo"] = "con_hora"
    hora = form.get("hora", "")
    with request.app.state.fabrica() as sesion:
        try:
            paros.agregar(sesion, _cargar(sesion, registro_id), form, usuario_id=usuario_id(request))
        except cap.CapturaInvalida as e:
            return _pantalla(request, sesion, registro_id, error=str(e), registrar=hora, valores_paro=form,
                             status_code=400)
        return _ir(registro_id, f"#h{hora}" if hora.isdigit() else "#horas")
