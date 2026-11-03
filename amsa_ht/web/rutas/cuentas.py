"""Entrar, salir, primer administrador, cambio de contraseña y administración de usuarios."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from amsa_ht.db.modelos import ROLES
from amsa_ht.servicios import usuarios
from amsa_ht.web import sesion as sw
from amsa_ht.web.plantillas import render

router = APIRouter()

AVISOS = {"inactividad": "Tu sesión se cerró por inactividad. Vuelve a entrar.",
          "salida": "Saliste de la app.",
          "contrasena": "Contraseña actualizada."}


async def _formulario(request: Request) -> dict[str, str]:
    return {k: str(v) for k, v in (await request.form()).items()}


# ---------------------------------------------------------------- primer administrador


@router.get("/primer-usuario", response_class=HTMLResponse)
def primer_usuario(request: Request):
    with request.app.state.fabrica() as s:
        if usuarios.hay_usuarios(s):
            return RedirectResponse("/entrar", status_code=303)
    return render(request, "cuenta_primer_usuario.html", {"sin_nav": True, "valores": {}, "error": None})


@router.post("/primer-usuario")
async def crear_primer_usuario(request: Request):
    form = await _formulario(request)
    with request.app.state.fabrica() as s:
        try:
            u = usuarios.crear_primer_admin(s, form)
        except usuarios.CuentaInvalida as e:
            if usuarios.hay_usuarios(s):
                return RedirectResponse("/entrar", status_code=303)
            valores = {k: form.get(k, "") for k in ("usuario", "nombre")}
            return render(request, "cuenta_primer_usuario.html", {"sin_nav": True, "valores": valores, "error": str(e)},
                          status_code=400)
        sw.iniciar(request, u)
    return RedirectResponse("/", status_code=303)


# ---------------------------------------------------------------- entrar y salir


@router.get("/entrar", response_class=HTMLResponse)
def entrar(request: Request, siguiente: str = "/", aviso: str = ""):
    with request.app.state.fabrica() as s:
        if not usuarios.hay_usuarios(s):
            return RedirectResponse("/primer-usuario", status_code=303)
    return render(request, "cuenta_entrar.html", {"sin_nav": True, "siguiente": sw.destino_seguro(siguiente),
                                                   "aviso": AVISOS.get(aviso), "usuario": "", "error": None})


@router.post("/entrar")
async def validar_entrada(request: Request):
    form = await _formulario(request)
    siguiente = sw.destino_seguro(form.get("siguiente"))
    with request.app.state.fabrica() as s:
        u = usuarios.autenticar(s, form.get("usuario", ""), form.get("contrasena", ""))
        if u is None:
            return render(request, "cuenta_entrar.html", {
                "sin_nav": True, "siguiente": siguiente, "aviso": None, "usuario": form.get("usuario", ""),
                "error": "Usuario o contraseña incorrectos, o la cuenta está desactivada.",
            }, status_code=400)
        sw.iniciar(request, u)
        destino = "/cuenta/contrasena" if u.debe_cambiar_contrasena else siguiente
    return RedirectResponse(destino, status_code=303)


@router.post("/salir")
def salir(request: Request):
    request.session.clear()
    return RedirectResponse("/entrar?aviso=salida", status_code=303)


# ---------------------------------------------------------------- mi contraseña


def _pantalla_contrasena(request: Request, error: str | None = None, status_code: int = 200):
    return render(request, "cuenta_contrasena.html", {"activa": None, "error": error,
                                                      "minimo": usuarios.MIN_CONTRASENA}, status_code=status_code)


@router.get("/cuenta/contrasena", response_class=HTMLResponse)
def contrasena(request: Request):
    return _pantalla_contrasena(request)


@router.post("/cuenta/contrasena")
async def cambiar_contrasena(request: Request):
    form = await _formulario(request)
    with request.app.state.fabrica() as s:
        try:
            usuarios.cambiar_contrasena(s, request.state.usuario.id, form)
        except usuarios.CuentaInvalida as e:
            return _pantalla_contrasena(request, str(e), status_code=400)
    return RedirectResponse("/?aviso=contrasena", status_code=303)


# ---------------------------------------------------------------- Configuración · usuarios


def _pantalla_usuarios(request: Request, s, error: str | None = None, error_id: int | None = None,
                       valores: dict | None = None, aviso: str | None = None, status_code: int = 200):
    s.rollback()
    return render(request, "config_usuarios.html", {
        "activa": "configuracion",
        "sub_activa": "usuarios",
        "lista": usuarios.lista(s),
        "roles": ROLES,
        "rol_texto": usuarios.ROL_TEXTO,
        "error": error,
        "error_id": error_id,
        "valores": valores or {},
        "aviso": aviso,
        "minimo": usuarios.MIN_CONTRASENA,
    }, status_code=status_code)


@router.get("/configuracion/usuarios", response_class=HTMLResponse)
def lista_usuarios(request: Request, aviso: str = ""):
    sw.exigir(request, "administrar_usuarios")
    avisos = {"alta": "Usuario creado. Dale su contraseña temporal: la cambiará al entrar.",
              "cambio": "Cambios guardados.",
              "restablecida": "Contraseña restablecida. La persona la cambiará al entrar."}
    with request.app.state.fabrica() as s:
        return _pantalla_usuarios(request, s, aviso=avisos.get(aviso))


@router.post("/configuracion/usuarios")
async def crear_usuario(request: Request):
    actor = sw.exigir(request, "administrar_usuarios")
    form = await _formulario(request)
    with request.app.state.fabrica() as s:
        try:
            usuarios.crear(s, form, actor.id)
        except usuarios.CuentaInvalida as e:
            valores = {k: form.get(k, "") for k in ("usuario", "nombre", "rol")}
            return _pantalla_usuarios(request, s, str(e), valores=valores, status_code=400)
    return RedirectResponse("/configuracion/usuarios?aviso=alta", status_code=303)


@router.post("/configuracion/usuarios/{usuario_id}")
async def actualizar_usuario(request: Request, usuario_id: int):
    actor = sw.exigir(request, "administrar_usuarios")
    form = await _formulario(request)
    with request.app.state.fabrica() as s:
        try:
            usuarios.actualizar(s, usuario_id, form, actor.id)
        except LookupError:
            raise HTTPException(status_code=404, detail="No existe ese usuario.") from None
        except usuarios.CuentaInvalida as e:
            return _pantalla_usuarios(request, s, str(e), error_id=usuario_id, status_code=400)
    return RedirectResponse("/configuracion/usuarios?aviso=cambio", status_code=303)


@router.post("/configuracion/usuarios/{usuario_id}/restablecer")
async def restablecer(request: Request, usuario_id: int):
    actor = sw.exigir(request, "administrar_usuarios")
    form = await _formulario(request)
    with request.app.state.fabrica() as s:
        try:
            usuarios.restablecer(s, usuario_id, form.get("temporal", ""), actor.id)
        except LookupError:
            raise HTTPException(status_code=404, detail="No existe ese usuario.") from None
        except usuarios.CuentaInvalida as e:
            return _pantalla_usuarios(request, s, str(e), error_id=usuario_id, status_code=400)
    return RedirectResponse("/configuracion/usuarios?aviso=restablecida", status_code=303)
