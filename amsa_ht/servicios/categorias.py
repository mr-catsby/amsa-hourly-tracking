"""Categoría de cada área con fecha de vigencia (Configuración → Categorías).

La categoría dice cómo cuenta un paro en el EGP: no planificado (resta
disponibilidad) o planificado. AreaParo.categoria es la de origen (hoja Glosario
del reporte); un cambio programado la reemplaza desde su fecha. Cada turno usa la
categoría vigente en su fecha de producción, así que un cambio no reclasifica
los turnos anteriores.

- El área por equipo («Moldes no vaciados») no cambia: su tiempo se calcula con
  los moldes no vaciados × ciclo, no se captura.
- Todo cambio lleva motivo y queda en la bitácora.
- Un cambio con fecha de hoy o anterior reclasifica los turnos ya capturados desde
  esa fecha: se pide confirmarlo y se dice cuántos turnos toca.
- Solo se quitan cambios que todavía no entran en vigor; para revertir uno
  vigente se programa otro.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Mapping

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from amsa_ht.db.modelos import AreaParo, Bitacora, CategoriaArea, CausaParo, EventoParo, RegistroTurno, Usuario
from amsa_ht.servicios.captura import CapturaInvalida

CATEGORIA_TEXTO = {"no_planificado": "No planificado", "por_equipo": "Por equipo", "planificado": "Planificado"}
PROGRAMABLES = ("no_planificado", "planificado")
MAX_MOTIVO = 300


class CategoriaInvalida(CapturaInvalida):
    pass


class CambioPorConfirmar(CategoriaInvalida):
    """El cambio reclasifica turnos ya capturados: hay que confirmarlo."""


# ---------------------------------------------------------------- consulta por fecha


def categorias_vigentes(sesion: Session, fecha: date) -> dict[int, str]:
    """{área: categoría} vigente en esa fecha."""
    vigentes = dict(sesion.execute(select(AreaParo.id, AreaParo.categoria)).all())
    for area_id, categoria in sesion.execute(
        select(CategoriaArea.area_id, CategoriaArea.categoria)
        .where(CategoriaArea.vigente_desde <= fecha).order_by(CategoriaArea.vigente_desde)
    ):
        vigentes[area_id] = categoria
    return vigentes


def categoria_en(sesion: Session, area: AreaParo, fecha: date) -> str:
    cambio = sesion.scalar(select(CategoriaArea.categoria).where(
        CategoriaArea.area_id == area.id, CategoriaArea.vigente_desde <= fecha)
        .order_by(CategoriaArea.vigente_desde.desc()).limit(1))
    return cambio or area.categoria


# ---------------------------------------------------------------- estado para la pantalla


@dataclass
class Cambio:
    id: int
    vigente_desde: date
    categoria: str
    motivo: str
    quien: str
    creado_en: datetime
    futuro: bool


@dataclass
class EstadoArea:
    id: int
    nombre: str
    origen: str
    hoy: str
    fija: bool  # el área por equipo no cambia de categoría
    cambios: list[Cambio] = field(default_factory=list)

    @property
    def proximo(self) -> Cambio | None:
        return next((c for c in self.cambios if c.futuro), None)


def estado(sesion: Session, hoy: date | None = None) -> list[EstadoArea]:
    hoy = hoy or date.today()
    vigentes = categorias_vigentes(sesion, hoy)
    filas = sesion.execute(select(CategoriaArea, Usuario.nombre).outerjoin(Usuario, CategoriaArea.creado_por_id == Usuario.id)
                           .order_by(CategoriaArea.vigente_desde)).all()
    lista = []
    for a in sesion.scalars(select(AreaParo).order_by(AreaParo.orden)):
        e = EstadoArea(a.id, a.nombre, a.categoria, vigentes[a.id], a.categoria == "por_equipo")
        e.cambios = [Cambio(c.id, c.vigente_desde, c.categoria, c.motivo, nombre or "—", c.creado_en, c.vigente_desde > hoy)
                     for c, nombre in filas if c.area_id == a.id]
        lista.append(e)
    return lista


def turnos_afectados(sesion: Session, area_id: int, desde: date, hasta: date | None = None) -> tuple[int, int]:
    """(turnos con paros de esa área desde la fecha y antes del siguiente cambio, cuántos de ellos están cerrados)."""
    q = (select(RegistroTurno.id, RegistroTurno.estado).distinct()
         .join(EventoParo, EventoParo.registro_turno_id == RegistroTurno.id)
         .join(CausaParo, EventoParo.causa_id == CausaParo.id)
         .where(CausaParo.area_id == area_id, RegistroTurno.fecha_produccion >= desde))
    if hasta is not None:
        q = q.where(RegistroTurno.fecha_produccion < hasta)
    filas = sesion.execute(q).all()
    return len(filas), sum(1 for _, est in filas if est == "cerrado")


# ---------------------------------------------------------------- programar y quitar


def _fecha(texto: str | None) -> date:
    try:
        return date.fromisoformat((texto or "").strip())
    except ValueError:
        raise CategoriaInvalida("Escribe la fecha desde la que aplica el cambio.") from None


def programar(sesion: Session, datos: Mapping[str, str], actor_id: int | None, hoy: date | None = None) -> CategoriaArea:
    hoy = hoy or date.today()
    try:
        area = sesion.get(AreaParo, int(datos.get("area_id", "")))
    except ValueError:
        area = None
    if area is None:
        raise CategoriaInvalida("Elige el área.")
    if area.categoria == "por_equipo":
        raise CategoriaInvalida(f"«{area.nombre}» no cambia de categoría: su tiempo se calcula con los moldes no "
                                "vaciados × ciclo.")
    categoria = datos.get("categoria", "")
    if categoria not in PROGRAMABLES:
        raise CategoriaInvalida("Elige la categoría: no planificado o planificado.")
    desde = _fecha(datos.get("vigente_desde"))
    if sesion.scalar(select(CategoriaArea).where(CategoriaArea.area_id == area.id, CategoriaArea.vigente_desde == desde)):
        raise CategoriaInvalida(f"{area.nombre} ya tiene un cambio desde el {desde:%d/%m/%Y}; quítalo o elige otra fecha.")
    antes = categoria_en(sesion, area, desde)
    if antes == categoria:
        raise CategoriaInvalida(f"Desde el {desde:%d/%m/%Y}, {area.nombre} ya cuenta como {CATEGORIA_TEXTO[categoria]}.")
    motivo = " ".join((datos.get("motivo") or "").split())
    if len(motivo) < 5:
        raise CategoriaInvalida("Escribe el motivo del cambio (al menos 5 caracteres): queda en la bitácora.")
    if len(motivo) > MAX_MOTIVO:
        raise CategoriaInvalida(f"El motivo admite hasta {MAX_MOTIVO} caracteres.")

    if desde <= hoy:
        siguiente = sesion.scalar(select(func.min(CategoriaArea.vigente_desde)).where(
            CategoriaArea.area_id == area.id, CategoriaArea.vigente_desde > desde))
        n, cerrados = turnos_afectados(sesion, area.id, desde, siguiente)
        if n and datos.get("confirmar") != "si":
            raise CambioPorConfirmar(
                f"El cambio aplica desde el {desde:%d/%m/%Y} y reclasifica "
                f"{'1 turno ya capturado' if n == 1 else f'{n} turnos ya capturados'} "
                f"({cerrados} {'cerrado' if cerrados == 1 else 'cerrados'}) de {CATEGORIA_TEXTO[antes]} a {CATEGORIA_TEXTO[categoria]}: "
                "sus indicadores cambian. Marca «Confirmo el cambio retroactivo» para aplicarlo.")

    cambio = CategoriaArea(area_id=area.id, categoria=categoria, vigente_desde=desde, motivo=motivo, creado_por_id=actor_id)
    sesion.add(cambio)
    sesion.flush()
    sesion.add(Bitacora(tabla="categoria_area", registro_id=cambio.id, accion="alta",
                        antes={"area": area.nombre, "categoria": antes},
                        despues={"area": area.nombre, "categoria": categoria, "vigente_desde": desde.isoformat()},
                        usuario_id=actor_id, motivo=motivo))
    sesion.commit()
    return cambio


def quitar(sesion: Session, cambio_id: int, actor_id: int | None, hoy: date | None = None) -> None:
    hoy = hoy or date.today()
    cambio = sesion.get(CategoriaArea, cambio_id)
    if cambio is None:
        raise LookupError(cambio_id)
    if cambio.vigente_desde <= hoy:
        raise CategoriaInvalida("Ese cambio ya entró en vigor; para revertirlo, programa otro cambio con la fecha "
                                "desde la que debe regresar.")
    sesion.add(Bitacora(tabla="categoria_area", registro_id=cambio.id, accion="baja",
                        antes={"area": cambio.area.nombre, "categoria": cambio.categoria,
                               "vigente_desde": cambio.vigente_desde.isoformat()},
                        usuario_id=actor_id, motivo="Cambio programado que se quitó antes de entrar en vigor"))
    sesion.delete(cambio)
    sesion.commit()
