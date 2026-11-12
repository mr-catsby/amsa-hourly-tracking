"""Editor del catálogo de causas de paro (Configuración → Causas de paro).

- Agregar una causa o una subárea.
- Renombrar, mover a otra área o subárea, desactivar y reactivar una causa.
- Fusionar una causa en otra: sus paros y sus encabezados de Excel pasan a la
  otra y la causa fusionada desaparece.

Todo cambio queda en la bitácora. Si un cambio hace que paros ya capturados
cuenten distinto en el EGP (mover o fusionar a un área de otra categoría), pide
motivo. Las causas desactivadas no aparecen al capturar, pero los paros que ya
las usan las conservan.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Mapping

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, object_session, selectinload

from amsa_ht.db.modelos import AreaParo, Bitacora, CausaParo, EncabezadoExcel, EventoParo, SubareaParo
from amsa_ht.servicios.captura import CapturaInvalida
from amsa_ht.servicios.categorias import categorias_vigentes
from amsa_ht.servicios.paros import CATEGORIA_TEXTO

MAX_NOMBRE = 80
MAX_MOTIVO = 300


class CatalogoInvalido(CapturaInvalida):
    pass


# ---------------------------------------------------------------- lectura


@dataclass
class Ubicacion:
    """Un lugar donde puede vivir una causa: un área y, si aplica, una subárea."""

    valor: str  # "<area_id>:<subarea_id o 0>"
    etiqueta: str
    area_id: int
    subarea_id: int | None


@dataclass
class FilaCausa:
    id: int
    nombre: str
    activa: bool
    ubicacion: str
    usos: int
    encabezados: list[str]


@dataclass
class GrupoArea:
    id: int
    nombre: str
    categoria: str
    subareas: list[str] = field(default_factory=list)
    causas: list[FilaCausa] = field(default_factory=list)

    @property
    def activas(self) -> int:
        return sum(1 for c in self.causas if c.activa)


def _valor(area_id: int, subarea_id: int | None) -> str:
    return f"{area_id}:{subarea_id or 0}"


def ubicaciones(sesion: Session) -> list[Ubicacion]:
    lista = []
    for a in sesion.scalars(select(AreaParo).options(selectinload(AreaParo.subareas)).order_by(AreaParo.orden)):
        lista.append(Ubicacion(_valor(a.id, None), a.nombre, a.id, None))
        for s in sorted(a.subareas, key=lambda x: x.nombre):
            lista.append(Ubicacion(_valor(a.id, s.id), f"{a.nombre} · {s.nombre}", a.id, s.id))
    return lista


def usos_por_causa(sesion: Session) -> dict[int, int]:
    return dict(sesion.execute(select(EventoParo.causa_id, func.count()).group_by(EventoParo.causa_id)).all())


def catalogo(sesion: Session, texto: str = "", area_id: int | None = None, incluir_inactivas: bool = True) -> list[GrupoArea]:
    """Áreas con sus causas (filtradas por texto o área), en el orden de las columnas del reporte."""
    usos = usos_por_causa(sesion)
    hoy = categorias_vigentes(sesion, date.today())
    buscar = (texto or "").strip().lower()
    grupos = []
    areas = sesion.scalars(select(AreaParo).options(selectinload(AreaParo.subareas)).order_by(AreaParo.orden))
    causas = sesion.scalars(select(CausaParo).options(selectinload(CausaParo.encabezados), selectinload(CausaParo.subarea))
                            .order_by(CausaParo.area_id, CausaParo.subarea_id, CausaParo.id)).all()
    for a in areas:
        if area_id and a.id != area_id:
            continue
        g = GrupoArea(a.id, a.nombre, hoy[a.id], sorted(s.nombre for s in a.subareas))
        for c in causas:
            if c.area_id != a.id or (not incluir_inactivas and not c.activa):
                continue
            textos = [c.nombre, *(e.clave for e in c.encabezados), c.subarea.nombre if c.subarea else ""]
            if buscar and not any(buscar in t.lower() for t in textos):
                continue
            g.causas.append(FilaCausa(c.id, c.nombre, c.activa, _valor(c.area_id, c.subarea_id), usos.get(c.id, 0),
                                      [e.clave for e in c.encabezados]))
        if g.causas or not buscar:
            grupos.append(g)
    return grupos


# ---------------------------------------------------------------- validación


def _nombre(texto: str | None) -> str:
    t = " ".join((texto or "").split())
    if not t:
        raise CatalogoInvalido("Escribe el nombre de la causa.")
    if len(t) > MAX_NOMBRE:
        raise CatalogoInvalido(f"El nombre admite hasta {MAX_NOMBRE} caracteres.")
    return t


def _motivo(texto: str | None, obligatorio: bool, porque: str = "") -> str | None:
    t = " ".join((texto or "").split())
    if obligatorio and len(t) < 5:
        raise CatalogoInvalido((porque + " " if porque else "") + "Escribe el motivo (al menos 5 caracteres).")
    if len(t) > MAX_MOTIVO:
        raise CatalogoInvalido(f"El motivo admite hasta {MAX_MOTIVO} caracteres.")
    return t or None


def _ubicacion(sesion: Session, texto: str | None) -> tuple[AreaParo, SubareaParo | None]:
    try:
        a, s = (int(x) for x in (texto or "").split(":"))
    except ValueError:
        raise CatalogoInvalido("Elige el área y la subárea.") from None
    area = sesion.get(AreaParo, a)
    subarea = sesion.get(SubareaParo, s) if s else None
    if area is None or (s and (subarea is None or subarea.area_id != area.id)):
        raise CatalogoInvalido("Elige el área y la subárea.")
    return area, subarea


def _sin_duplicado(sesion: Session, area: AreaParo, subarea: SubareaParo | None, nombre: str,
                   excepto: int | None = None) -> None:
    q = select(CausaParo).where(CausaParo.area_id == area.id, func.lower(CausaParo.nombre) == nombre.lower(),
                                CausaParo.subarea_id.is_(None) if subarea is None else CausaParo.subarea_id == subarea.id)
    otra = sesion.scalar(q)
    if otra is not None and otra.id != excepto:
        lugar = f"{area.nombre} · {subarea.nombre}" if subarea else area.nombre
        estado = "" if otra.activa else " (desactivada: puedes reactivarla)"
        raise CatalogoInvalido(f"Ya existe «{otra.nombre}» en {lugar}{estado}.")


def _categoria_hoy(sesion: Session, area: AreaParo) -> str:
    return categorias_vigentes(sesion, date.today())[area.id]


def _foto(c: CausaParo) -> dict:
    s = object_session(c)
    return {"nombre": c.nombre, "area": c.area.nombre, "subarea": c.subarea.nombre if c.subarea else None,
            "categoria": _categoria_hoy(s, c.area) if s else c.area.categoria, "activa": c.activa}


def _causa(sesion: Session, causa_id: int | str | None) -> CausaParo:
    try:
        c = sesion.get(CausaParo, int(causa_id))
    except (TypeError, ValueError):
        c = None
    if c is None:
        raise LookupError(causa_id)
    return c


# ---------------------------------------------------------------- altas y cambios


def agregar_causa(sesion: Session, datos: Mapping[str, str], actor_id: int | None) -> CausaParo:
    area, subarea = _ubicacion(sesion, datos.get("ubicacion"))
    nombre = _nombre(datos.get("nombre"))
    _sin_duplicado(sesion, area, subarea, nombre)
    c = CausaParo(area=area, subarea=subarea, nombre=nombre)
    sesion.add(c)
    sesion.flush()
    sesion.add(Bitacora(tabla="causa_paro", registro_id=c.id, accion="alta", despues=_foto(c), usuario_id=actor_id,
                        motivo="Alta en Configuración"))
    sesion.commit()
    return c


def agregar_subarea(sesion: Session, datos: Mapping[str, str], actor_id: int | None) -> SubareaParo:
    try:
        area = sesion.get(AreaParo, int(datos.get("area_id", "")))
    except ValueError:
        area = None
    if area is None:
        raise CatalogoInvalido("Elige el área de la subárea nueva.")
    nombre = " ".join((datos.get("nombre") or "").split())
    if not nombre or len(nombre) > 60:
        raise CatalogoInvalido("Escribe el nombre de la subárea (hasta 60 caracteres).")
    if sesion.scalar(select(SubareaParo).where(SubareaParo.area_id == area.id,
                                               func.lower(SubareaParo.nombre) == nombre.lower())):
        raise CatalogoInvalido(f"Ya existe la subárea «{nombre}» en {area.nombre}.")
    s = SubareaParo(area_id=area.id, nombre=nombre)
    sesion.add(s)
    sesion.flush()
    sesion.add(Bitacora(tabla="subarea_paro", registro_id=s.id, accion="alta",
                        despues={"area": area.nombre, "nombre": nombre}, usuario_id=actor_id))
    sesion.commit()
    return s


def actualizar_causa(sesion: Session, causa_id: int, datos: Mapping[str, str], actor_id: int | None) -> CausaParo:
    """Renombrar, mover y activar o desactivar. Los paros ya capturados siguen apuntando a la causa."""
    c = _causa(sesion, causa_id)
    antes = _foto(c)
    area, subarea = _ubicacion(sesion, datos.get("ubicacion"))
    nombre = _nombre(datos.get("nombre"))
    activa = datos.get("activa") == "si"
    _sin_duplicado(sesion, area, subarea, nombre, excepto=c.id)

    usos = usos_por_causa(sesion).get(c.id, 0)
    de, a = _categoria_hoy(sesion, c.area), _categoria_hoy(sesion, area)
    motivo = _motivo(datos.get("motivo"), de != a and usos > 0,
                     f"Esta causa tiene {usos} paros capturados y pasaría de {CATEGORIA_TEXTO[de]} "
                     f"a {CATEGORIA_TEXTO[a]}: también cambia cómo cuentan esos paros en el EGP.")

    c.nombre, c.area, c.subarea, c.activa = nombre, area, subarea, activa
    despues = _foto(c)
    if despues != antes:
        sesion.add(Bitacora(tabla="causa_paro", registro_id=c.id, accion="cambio", antes=antes, despues=despues,
                            usuario_id=actor_id, motivo=motivo))
    sesion.commit()
    return c


def fusionar(sesion: Session, origen_id: int | str, destino_id: int | str, motivo: str,
             actor_id: int | None) -> CausaParo:
    """La causa origen se integra a la destino: paros y encabezados de Excel pasan a la destino."""
    try:
        origen, destino = _causa(sesion, origen_id), _causa(sesion, destino_id)
    except LookupError:
        raise CatalogoInvalido("Elige la causa que se fusiona y la causa que se conserva.") from None
    if origen.id == destino.id:
        raise CatalogoInvalido("Elige dos causas distintas.")
    if not destino.activa:
        raise CatalogoInvalido(f"«{destino.nombre}» está desactivada: reactívala o elige otra causa para conservar.")
    motivo = _motivo(motivo, True, "Fusionar no se puede deshacer.")

    usos = usos_por_causa(sesion).get(origen.id, 0)
    claves = [e.clave for e in origen.encabezados]
    antes = {**_foto(origen), "paros": usos, "encabezados_excel": claves}
    sesion.execute(update(EventoParo).where(EventoParo.causa_id == origen.id).values(causa_id=destino.id))
    sesion.execute(update(EncabezadoExcel).where(EncabezadoExcel.causa_id == origen.id).values(causa_id=destino.id))
    sesion.add(Bitacora(tabla="causa_paro", registro_id=origen.id, accion="baja", antes=antes,
                        despues={"fusionada_en": destino.id, "nombre": destino.nombre, "area": destino.area.nombre,
                                 "categoria": _categoria_hoy(sesion, destino.area)},
                        usuario_id=actor_id, motivo=motivo))
    sesion.flush()
    sesion.expire(origen, ["encabezados"])
    sesion.delete(origen)
    sesion.commit()
    sesion.refresh(destino)
    return destino
