"""Configuración: entrada y catálogo de causas de paro (Usuarios vive en cuentas.py)."""

from __future__ import annotations

from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse

from amsa_ht.servicios import carga_reporte as carga
from amsa_ht.servicios import categorias as catg
from amsa_ht.servicios import catalogo_partes as cpar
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


# ---------------------------------------------------------------- números de parte

AVISOS_PARTES = {"alta": "Número de parte agregado. Ya aparece al capturar producción.", "cambio": "Cambios guardados."}


def _pantalla_partes(request: Request, s, *, q: str = "", error: str | None = None, error_id: int | None = None,
                     valores: dict | None = None, aviso: str | None = None, status_code: int = 200):
    s.rollback()
    filas = cpar.lista(s, q)
    return render(request, "config_partes.html", {
        "activa": "configuracion",
        "sub_activa": "partes",
        "filas": filas,
        "total": len(cpar.lista(s)) if q else len(filas),
        "campos": cpar.CAMPOS,
        "q": q,
        "error": error,
        "error_id": error_id,
        "valores": valores or {},
        "aviso": aviso,
    }, status_code=status_code)


@router.get("/partes", response_class=HTMLResponse)
def partes(request: Request, q: str = "", aviso: str = ""):
    exigir(request, "editar_catalogos")
    with request.app.state.fabrica() as s:
        return _pantalla_partes(request, s, q=q, aviso=AVISOS_PARTES.get(aviso))


@router.post("/partes")
async def agregar_parte(request: Request):
    yo = exigir(request, "editar_catalogos")
    form = await _formulario(request)
    with request.app.state.fabrica() as s:
        try:
            cpar.agregar(s, form, yo.id)
        except cpar.ParteInvalida as e:
            return _pantalla_partes(request, s, error=str(e), valores=form, status_code=400)
    return RedirectResponse("/configuracion/partes?aviso=alta", status_code=303)


@router.post("/partes/{parte_id}")
async def actualizar_parte(request: Request, parte_id: int):
    yo = exigir(request, "editar_catalogos")
    form = await _formulario(request)
    q = form.pop("_q", "")
    with request.app.state.fabrica() as s:
        try:
            cpar.actualizar(s, parte_id, form, yo.id)
        except LookupError:
            raise HTTPException(status_code=404, detail="No existe ese número de parte.") from None
        except cpar.ParteInvalida as e:
            return _pantalla_partes(request, s, q=q, error=str(e), error_id=parte_id, valores=form, status_code=400)
    params = {"aviso": "cambio", **({"q": q} if q else {})}
    return RedirectResponse(f"/configuracion/partes?{urlencode(params)}#p{parte_id}", status_code=303)


# ---------------------------------------------------------------- cargar el reporte


def _pantalla_carga(request: Request, s, *, vista=None, token: str = "", hoja: str = "", error: str | None = None,
                    aviso: str | None = None, decisiones: dict | None = None, status_code: int = 200):
    s.rollback()
    return render(request, "config_carga.html", {
        "activa": "configuracion",
        "sub_activa": "carga",
        "vista": vista,
        "token": token,
        "hoja": hoja,
        "grupos": cp.catalogo(s, incluir_inactivas=False),
        "decisiones": decisiones or {},
        "error": error,
        "aviso": aviso,
    }, status_code=status_code)


def _resumen(n: dict[str, str]) -> str | None:
    if "causas" not in n:
        return None
    partes = [f"{n.get('causas', 0)} causas nuevas", f"{n.get('vinculados', 0)} encabezados vinculados",
              f"{n.get('pnuevas', 0)} números de parte nuevos", f"{n.get('pcambios', 0)} actualizados"]
    if n.get("prespetadas", "0") != "0":
        partes.append(f"{n['prespetadas']} se conservaron como estaban en la app")
    return f"Reporte cargado (hoja {n.get('hoja', '')}): " + ", ".join(partes) + "."


@router.get("/carga", response_class=HTMLResponse)
def carga_inicio(request: Request):
    exigir(request, "editar_catalogos")
    with request.app.state.fabrica() as s:
        return _pantalla_carga(request, s, aviso=_resumen(dict(request.query_params)))


@router.post("/carga")
async def carga_subir(request: Request, archivo: UploadFile = File(None), hoja: str = Form("")):
    exigir(request, "editar_catalogos")
    dir_datos = request.app.state.config.dir_datos
    with request.app.state.fabrica() as s:
        try:
            if archivo is None or not archivo.filename:
                raise carga.CargaInvalida("Elige el archivo del reporte.")
            contenido = await archivo.read(carga.MAX_BYTES + 1)
            token = carga.guardar_archivo(dir_datos, archivo.filename, contenido)
            try:
                lectura = carga.leer(dir_datos, token, hoja)
            except carga.CargaInvalida:
                carga.descartar(dir_datos, token)
                raise
            vista = carga.previsualizar(s, lectura)
        except carga.CargaInvalida as e:
            return _pantalla_carga(request, s, hoja=hoja, error=str(e), status_code=400)
        return _pantalla_carga(request, s, vista=vista, token=token, hoja=lectura.hoja)


@router.post("/carga/{token}")
async def carga_aplicar(request: Request, token: str):
    yo = exigir(request, "editar_catalogos")
    form = await _formulario(request)
    dir_datos = request.app.state.config.dir_datos
    with request.app.state.fabrica() as s:
        try:
            lectura = carga.leer(dir_datos, token, form.get("hoja"))
            res = carga.aplicar(s, lectura, form, yo.id)
        except carga.CargaInvalida as e:
            s.rollback()
            try:
                vista = carga.previsualizar(s, carga.leer(dir_datos, token, form.get("hoja")))
            except carga.CargaInvalida:
                return _pantalla_carga(request, s, error=str(e), status_code=400)
            return _pantalla_carga(request, s, vista=vista, token=token, hoja=form.get("hoja", ""), error=str(e),
                                   decisiones=form, status_code=400)
    carga.descartar(dir_datos, token)
    n = {"hoja": res.hoja, "causas": res.causas_nuevas, "vinculados": res.encabezados_vinculados,
         "pnuevas": res.partes_nuevas, "pcambios": res.partes_actualizadas, "prespetadas": res.partes_respetadas}
    return RedirectResponse(f"/configuracion/carga?{urlencode(n)}", status_code=303)


@router.post("/carga/{token}/descartar")
def carga_descartar(request: Request, token: str):
    exigir(request, "editar_catalogos")
    carga.descartar(request.app.state.config.dir_datos, token)
    return RedirectResponse("/configuracion/carga", status_code=303)


# ---------------------------------------------------------------- categorías con vigencia

AVISOS_CATEGORIAS = {"programado": "Cambio de categoría guardado. Aplica desde la fecha que elegiste.",
                     "quitado": "Cambio programado quitado."}


def _primero_del_mes_siguiente(hoy: date) -> date:
    return date(hoy.year + (hoy.month == 12), hoy.month % 12 + 1, 1)


def _pantalla_categorias(request: Request, s, *, error: str | None = None, valores: dict | None = None,
                         confirmar: bool = False, aviso: str | None = None, status_code: int = 200):
    s.rollback()
    hoy = date.today()
    return render(request, "config_categorias.html", {
        "activa": "configuracion",
        "sub_activa": "categorias",
        "areas": catg.estado(s, hoy),
        "textos": catg.CATEGORIA_TEXTO,
        "programables": catg.PROGRAMABLES,
        "hoy": hoy,
        "sugerida": _primero_del_mes_siguiente(hoy),
        "error": error,
        "valores": valores or {},
        "pedir_confirmacion": confirmar,
        "aviso": aviso,
    }, status_code=status_code)


@router.get("/categorias", response_class=HTMLResponse)
def categorias(request: Request, aviso: str = ""):
    exigir(request, "editar_catalogos")
    with request.app.state.fabrica() as s:
        return _pantalla_categorias(request, s, aviso=AVISOS_CATEGORIAS.get(aviso))


@router.post("/categorias")
async def programar_categoria(request: Request):
    yo = exigir(request, "editar_catalogos")
    form = await _formulario(request)
    with request.app.state.fabrica() as s:
        try:
            catg.programar(s, form, yo.id)
        except catg.CambioPorConfirmar as e:
            return _pantalla_categorias(request, s, error=str(e), valores=form, confirmar=True, status_code=400)
        except catg.CategoriaInvalida as e:
            return _pantalla_categorias(request, s, error=str(e), valores=form,
                                        confirmar=form.get("confirmar") == "si", status_code=400)
    return RedirectResponse("/configuracion/categorias?aviso=programado", status_code=303)


@router.post("/categorias/{cambio_id}/quitar")
def quitar_categoria(request: Request, cambio_id: int):
    yo = exigir(request, "editar_catalogos")
    with request.app.state.fabrica() as s:
        try:
            catg.quitar(s, cambio_id, yo.id)
        except LookupError:
            raise HTTPException(status_code=404, detail="No existe ese cambio de categoría.") from None
        except catg.CategoriaInvalida as e:
            return _pantalla_categorias(request, s, error=str(e), status_code=400)
    return RedirectResponse("/configuracion/categorias?aviso=quitado", status_code=303)
