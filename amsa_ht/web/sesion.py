"""Inicio de sesión: toda pantalla pide entrar, salvo las públicas.

- Sin usuarios en la base, todo lleva a crear el primer administrador.
- La sesión se cierra sola tras INACTIVIDAD_S sin usar la app (la PC del
  supervisor se comparte entre turnos).
- Si la contraseña es temporal, solo deja cambiarla o salir.

La cookie va firmada con una llave que se crea una vez en la carpeta de datos.
"""

from __future__ import annotations

import secrets
import time
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

from amsa_ht.db.modelos import Usuario
from amsa_ht.servicios import usuarios
from amsa_ht.servicios.usuarios import UsuarioActual

INACTIVIDAD_S = 2 * 60 * 60
PUBLICAS = {"/salud", "/entrar", "/primer-usuario"}
SOLO_CAMBIO = {"/cuenta/contrasena", "/salir"}


def ahora() -> float:
    return time.time()


def llave_de_sesion(dir_datos: Path) -> str:
    ruta = dir_datos / "sesion.key"
    if not ruta.exists():
        ruta.write_text(secrets.token_urlsafe(48), encoding="ascii")
    return ruta.read_text(encoding="ascii").strip()


def destino_seguro(texto: str | None) -> str:
    """Solo rutas internas de la app (evita redirigir a otro sitio)."""
    t = texto or "/"
    return t if t.startswith("/") and not t.startswith("//") and "\\" not in t else "/"


def _a_entrar(request: Request, aviso: str = "") -> RedirectResponse:
    siguiente = request.url.path if request.method == "GET" else "/"
    if request.url.query and request.method == "GET":
        siguiente += "?" + request.url.query
    url = f"/entrar?siguiente={quote(siguiente)}" + (f"&aviso={aviso}" if aviso else "")
    return RedirectResponse(url, status_code=303)


def instalar(app: FastAPI, dir_datos: Path) -> None:
    @app.middleware("http")
    async def exigir_sesion(request: Request, call_next):
        request.state.usuario = None
        ruta = request.url.path
        if ruta.startswith("/static/") or ruta in PUBLICAS:
            return await call_next(request)
        sesion_web = request.session
        with request.app.state.fabrica() as sesion:
            if not usuarios.hay_usuarios(sesion):
                return RedirectResponse("/primer-usuario", status_code=303)
            uid, visto = sesion_web.get("uid"), sesion_web.get("visto", 0)
            if not uid:
                return _a_entrar(request)
            if ahora() - visto > INACTIVIDAD_S:
                sesion_web.clear()
                return _a_entrar(request, "inactividad")
            u = sesion.get(Usuario, uid)
            if u is None or not u.activo:
                sesion_web.clear()
                return _a_entrar(request)
            request.state.usuario = usuarios.actual(u)
        if request.state.usuario.debe_cambiar_contrasena and ruta not in SOLO_CAMBIO:
            return RedirectResponse("/cuenta/contrasena", status_code=303)
        sesion_web["visto"] = int(ahora())
        return await call_next(request)

    # Se agrega al final para que envuelva al anterior: la sesión ya está leída cuando se revisa.
    app.add_middleware(SessionMiddleware, secret_key=llave_de_sesion(dir_datos), session_cookie="amsa_ht",
                       max_age=None, same_site="strict", https_only=False)


def iniciar(request: Request, u: Usuario) -> None:
    request.session.clear()
    request.session.update({"uid": u.id, "visto": int(ahora())})


def exigir(request: Request, permiso: str) -> UsuarioActual:
    """El usuario de la petición si tiene el permiso; si no, 403."""
    u: UsuarioActual | None = request.state.usuario
    if u is None or not u.puede(permiso):
        raise HTTPException(status_code=403, detail="Tu rol no tiene permiso para esto.")
    return u


def usuario_id(request: Request) -> int | None:
    u = getattr(request.state, "usuario", None)
    return u.id if u else None
