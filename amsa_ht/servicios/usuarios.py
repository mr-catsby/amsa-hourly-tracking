"""Cuentas locales de la app: alta, contraseñas (Argon2id), roles y permisos.

Roles:
- supervisor: captura su turno (producción, paros, hora × hora).
- calidad:    lo mismo, y corrige moldes programados con motivo (Entrega 2d-2).
- admin:      todo lo anterior, usuarios y Configuración.

La contraseña nunca se guarda ni pasa a la bitácora: solo su hash Argon2id.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Mapping

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from amsa_ht.db.modelos import ROLES, Bitacora, Usuario

ROL_TEXTO = {"supervisor": "Supervisor", "calidad": "Calidad", "admin": "Administrador"}

PERMISOS: dict[str, set[str]] = {
    "capturar": {"supervisor", "calidad", "admin"},
    "cerrar_turno": {"supervisor", "calidad", "admin"},
    "reabrir_turno": {"calidad", "admin"},
    "corregir_programados": {"calidad", "admin"},
    "editar_catalogos": {"calidad", "admin"},
    "administrar_usuarios": {"admin"},
}

MIN_CONTRASENA = 8
_USUARIO_VALIDO = re.compile(r"^[a-z0-9._-]{3,40}$")
_hasher = PasswordHasher()
# Hash de relleno: si el usuario no existe se verifica igual, para que la respuesta tarde lo mismo.
_HASH_RELLENO = _hasher.hash("amsa-ht-relleno")


class CuentaInvalida(ValueError):
    pass


@dataclass(frozen=True)
class UsuarioActual:
    """Lo que la pantalla necesita saber de quien está dentro (sin el hash)."""

    id: int
    usuario: str
    nombre: str
    rol: str
    debe_cambiar_contrasena: bool

    @property
    def rol_texto(self) -> str:
        return ROL_TEXTO[self.rol]

    def puede(self, permiso: str) -> bool:
        return self.rol in PERMISOS[permiso]


def actual(u: Usuario) -> UsuarioActual:
    return UsuarioActual(u.id, u.usuario, u.nombre, u.rol, u.debe_cambiar_contrasena)


# ---------------------------------------------------------------- validación


def _usuario(texto: str | None) -> str:
    t = (texto or "").strip().lower()
    if not _USUARIO_VALIDO.match(t):
        raise CuentaInvalida("El usuario debe tener de 3 a 40 caracteres: letras sin acento, números, punto, guion o guion bajo.")
    return t


def _nombre(texto: str | None) -> str:
    t = " ".join((texto or "").split())
    if not t:
        raise CuentaInvalida("Escribe el nombre de la persona.")
    if len(t) > 80:
        raise CuentaInvalida("El nombre admite hasta 80 caracteres.")
    return t


def _rol(texto: str | None) -> str:
    if texto not in ROLES:
        raise CuentaInvalida("Elige el rol.")
    return texto


def _contrasena(nueva: str | None, confirmar: str | None, usuario: str) -> str:
    nueva = nueva or ""
    if len(nueva) < MIN_CONTRASENA:
        raise CuentaInvalida(f"La contraseña debe tener al menos {MIN_CONTRASENA} caracteres.")
    if nueva.strip().lower() == usuario.lower():
        raise CuentaInvalida("La contraseña no puede ser igual al usuario.")
    if confirmar is not None and nueva != confirmar:
        raise CuentaInvalida("Las dos contraseñas no coinciden.")
    return nueva


def _foto(u: Usuario) -> dict:
    return {"usuario": u.usuario, "nombre": u.nombre, "rol": u.rol, "activo": u.activo}


# ---------------------------------------------------------------- consultas


def hay_usuarios(sesion: Session) -> bool:
    return bool(sesion.scalar(select(func.count()).select_from(Usuario)))


def lista(sesion: Session) -> list[Usuario]:
    return list(sesion.scalars(select(Usuario).order_by(Usuario.activo.desc(), Usuario.nombre)))


def _admins_activos(sesion: Session) -> int:
    return sesion.scalar(select(func.count()).select_from(Usuario).where(Usuario.rol == "admin", Usuario.activo))


def _obtener(sesion: Session, usuario_id: int) -> Usuario:
    u = sesion.get(Usuario, usuario_id)
    if u is None:
        raise LookupError(usuario_id)
    return u


# ---------------------------------------------------------------- altas y cambios


def crear_primer_admin(sesion: Session, datos: Mapping[str, str]) -> Usuario:
    """Solo con la base vacía de usuarios: la primera cuenta siempre es administrador."""
    if hay_usuarios(sesion):
        raise CuentaInvalida("Ya existe una cuenta de administrador. Entra con tu usuario.")
    usuario = _usuario(datos.get("usuario"))
    u = Usuario(usuario=usuario, nombre=_nombre(datos.get("nombre")), rol="admin",
                hash_contrasena=_hasher.hash(_contrasena(datos.get("contrasena"), datos.get("confirmar"), usuario)),
                ultimo_acceso=datetime.now().replace(microsecond=0))
    sesion.add(u)
    sesion.flush()
    sesion.add(Bitacora(tabla="usuario", registro_id=u.id, accion="alta", despues=_foto(u), usuario_id=u.id,
                        motivo="Primer administrador"))
    sesion.commit()
    return u


def crear(sesion: Session, datos: Mapping[str, str], actor_id: int) -> Usuario:
    """El administrador da de alta con una contraseña temporal; la persona la cambia al entrar."""
    usuario = _usuario(datos.get("usuario"))
    if sesion.scalar(select(Usuario).where(Usuario.usuario == usuario)):
        raise CuentaInvalida(f"Ya existe el usuario «{usuario}».")
    u = Usuario(usuario=usuario, nombre=_nombre(datos.get("nombre")), rol=_rol(datos.get("rol")),
                hash_contrasena=_hasher.hash(_contrasena(datos.get("contrasena"), None, usuario)),
                debe_cambiar_contrasena=True)
    sesion.add(u)
    sesion.flush()
    sesion.add(Bitacora(tabla="usuario", registro_id=u.id, accion="alta", despues=_foto(u), usuario_id=actor_id))
    sesion.commit()
    return u


def actualizar(sesion: Session, usuario_id: int, datos: Mapping[str, str], actor_id: int) -> Usuario:
    u = _obtener(sesion, usuario_id)
    antes = _foto(u)
    nombre, rol, activo = _nombre(datos.get("nombre")), _rol(datos.get("rol")), datos.get("activo") == "si"
    deja_de_ser_admin = u.rol == "admin" and u.activo and (rol != "admin" or not activo)
    if deja_de_ser_admin and _admins_activos(sesion) <= 1:
        raise CuentaInvalida("Debe quedar al menos un administrador activo.")
    u.nombre, u.rol, u.activo = nombre, rol, activo
    if _foto(u) != antes:
        sesion.add(Bitacora(tabla="usuario", registro_id=u.id, accion="cambio", antes=antes, despues=_foto(u),
                            usuario_id=actor_id))
    sesion.commit()
    return u


def restablecer(sesion: Session, usuario_id: int, temporal: str, actor_id: int) -> None:
    """Contraseña temporal para quien la olvidó; tendrá que cambiarla al entrar."""
    u = _obtener(sesion, usuario_id)
    u.hash_contrasena = _hasher.hash(_contrasena(temporal, None, u.usuario))
    u.debe_cambiar_contrasena = True
    sesion.add(Bitacora(tabla="usuario", registro_id=u.id, accion="cambio", despues={"contrasena": "restablecida"},
                        usuario_id=actor_id))
    sesion.commit()


def cambiar_contrasena(sesion: Session, usuario_id: int, datos: Mapping[str, str]) -> None:
    u = _obtener(sesion, usuario_id)
    if not _verificar(u.hash_contrasena, datos.get("actual") or ""):
        raise CuentaInvalida("La contraseña actual no es correcta.")
    nueva = _contrasena(datos.get("nueva"), datos.get("confirmar"), u.usuario)
    if nueva == datos.get("actual"):
        raise CuentaInvalida("La contraseña nueva debe ser distinta de la actual.")
    u.hash_contrasena = _hasher.hash(nueva)
    u.debe_cambiar_contrasena = False
    sesion.add(Bitacora(tabla="usuario", registro_id=u.id, accion="cambio", despues={"contrasena": "cambiada"},
                        usuario_id=u.id))
    sesion.commit()


# ---------------------------------------------------------------- entrar


def _verificar(hash_guardado: str | None, contrasena: str) -> bool:
    try:
        return _hasher.verify(hash_guardado or _HASH_RELLENO, contrasena) and hash_guardado is not None
    except (VerificationError, InvalidHashError):
        return False


def autenticar(sesion: Session, usuario: str, contrasena: str, ahora: datetime | None = None) -> Usuario | None:
    """El usuario si la contraseña es correcta y la cuenta está activa; si no, None (sin decir cuál falló)."""
    u = sesion.scalar(select(Usuario).where(Usuario.usuario == (usuario or "").strip().lower()))
    ok = _verificar(u.hash_contrasena if u else None, contrasena or "")
    if not (u and ok and u.activo):
        return None
    if _hasher.check_needs_rehash(u.hash_contrasena):
        u.hash_contrasena = _hasher.hash(contrasena)
    u.ultimo_acceso = ahora or datetime.now().replace(microsecond=0)
    sesion.commit()
    return u
