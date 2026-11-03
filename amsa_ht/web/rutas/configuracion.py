"""Configuración: entrada y catálogo de causas de paro (Usuarios vive en cuentas.py)."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from amsa_ht.servicios import catalogo_paros as cp
from amsa_ht.servicios.paros import CATEGORIA_TEXTO
from amsa_ht.web.plantillas import render
from amsa_ht.web.sesion import exigir

router = APIRouter(prefix="/configuracion")

AVISOS = {"alta": "Causa agregada. Ya aparece al capturar paros.",
          "subarea": "Subárea agregada. Ya puedes poner causas en ella.",
          "cambio": "Cambios guardados.",
          "fusion": "Causas fusionadas: los paros y los encabezados de Excel pasaron a la causa que se conserva."}


@router.get("")
def entrada(request: Request):
    yo = request.state.usuario
    if yo and yo.puede("editar_catalogos"):
        return RedirectResponse("/configuracion/causas", status_code=303)
    exigir(request, "administrar_usuarios")
    return RedirectResponse("/configuracion/usuarios", status_code=303)


async def _formulario(request: Request) -> dict[str, str]:
    return {k: str(v) for k, v in (await request.form()).items()}


def _pantalla(request: Request, s, *, q: str = "", area: str = "", error: str | None = None, error_id: int | None = None,
              valores: dict | None = None, seccion: str = "", aviso: str | None = None, status_code: int = 200):
    s.rollback()
    try:
        area_id = int(area) if area else None
    except ValueError:
        area_id = None
    todas = cp.catalogo(s)
    total = sum(len(g.causas) for g in todas)
    activas = sum(g.activas for g in todas)
    return render(request, "config_causas.html", {
        "activa": "configuracion",
        "sub_activa": "causas",
        "grupos": cp.catalogo(s, q, area_id) if (q or area_id) else todas,
        "todas": todas,
        "ubicaciones": cp.ubicaciones(s),
        "categorias": CATEGORIA_TEXTO,
        "q": q,
        "area_sel": area_id,
        "total": total,
        "activas": activas,
        "error": error,
        "error_id": error_id,
        "valores": valores or {},
        "seccion": seccion,
        "aviso": aviso,
    }, status_code=status_code)


@router.get("/causas", response_class=HTMLResponse)
def causas(request: Request, q: str = "", area: str = "", aviso: str = ""):
    exigir(request, "editar_catalogos")
    with request.app.state.fabrica() as s:
        return _pantalla(request, s, q=q, area=area, aviso=AVISOS.get(aviso))


@router.post("/causas")
async def agregar_causa(request: Request):
    yo = exigir(request, "editar_catalogos")
    form = await _formulario(request)
    with request.app.state.fabrica() as s:
        try:
            cp.agregar_causa(s, form, yo.id)
        except cp.CatalogoInvalido as e:
            return _pantalla(request, s, error=str(e), valores=form, seccion="alta", status_code=400)
    return RedirectResponse("/configuracion/causas?aviso=alta", status_code=303)


@router.post("/subareas")
async def agregar_subarea(request: Request):
    yo = exigir(request, "editar_catalogos")
    form = await _formulario(request)
    with request.app.state.fabrica() as s:
        try:
            cp.agregar_subarea(s, form, yo.id)
        except cp.CatalogoInvalido as e:
            return _pantalla(request, s, error=str(e), valores=form, seccion="subarea", status_code=400)
    return RedirectResponse("/configuracion/causas?aviso=subarea", status_code=303)


@router.post("/causas/fusionar")
async def fusionar(request: Request):
    yo = exigir(request, "editar_catalogos")
    form = await _formulario(request)
    with request.app.state.fabrica() as s:
        try:
            cp.fusionar(s, form.get("origen_id"), form.get("destino_id"), form.get("motivo", ""), yo.id)
        except cp.CatalogoInvalido as e:
            return _pantalla(request, s, error=str(e), valores=form, seccion="fusion", status_code=400)
    return RedirectResponse("/configuracion/causas?aviso=fusion", status_code=303)


@router.post("/causas/{causa_id}")
async def actualizar_causa(request: Request, causa_id: int):
    yo = exigir(request, "editar_catalogos")
    form = await _formulario(request)
    q, area = form.pop("_q", ""), form.pop("_area", "")
    with request.app.state.fabrica() as s:
        try:
            cp.actualizar_causa(s, causa_id, form, yo.id)
        except LookupError:
            raise HTTPException(status_code=404, detail="No existe esa causa.") from None
        except cp.CatalogoInvalido as e:
            return _pantalla(request, s, q=q, area=area, error=str(e), error_id=causa_id, valores=form, status_code=400)
    params = {"aviso": "cambio", **{k: v for k, v in (("q", q), ("area", area)) if v}}
    return RedirectResponse(f"/configuracion/causas?{urlencode(params)}#c{causa_id}", status_code=303)
