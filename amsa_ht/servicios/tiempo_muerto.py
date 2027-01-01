"""Tiempo muerto del mes: Pareto por área y por causa (Fase 2, paso 3c).

Cada paro cuenta con la categoría de su área vigente en la fecha de su turno.
El paro por equipo no se captura: por cada turno son los moldes no vaciados ×
ciclo, y aparece como el área "Moldes no vaciados". Los turnos en que la línea
no operó no cuentan, igual que en el EGP.

Alcance:
- "perdidas" (por omisión): lo que resta disponibilidad, no planificado + por equipo.
- "planificado": solo Capacidad y Programado.
- "todos": todo.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from amsa_ht.db.modelos import AreaParo, CausaParo, EventoParo, ProduccionParte, RegistroTurno, Turno
from amsa_ht.dominio import horas as dh
from amsa_ht.servicios import captura as cap
from amsa_ht.servicios.categorias import categorias_vigentes

ALCANCES = {
    "perdidas": ("Restan disponibilidad", {"no_planificado", "por_equipo"}),
    "planificado": ("Planificados", {"planificado"}),
    "todos": ("Todos los paros", {"no_planificado", "por_equipo", "planificado"}),
}
AREA_POR_EQUIPO = "Moldes no vaciados"


@dataclass
class FilaPareto:
    nombre: str
    detalle: str
    categoria: str
    minutos: float
    eventos: int
    pct: float = 0
    pct_acumulado: float = 0
    barra: float = 0  # % del más grande, para dibujar la barra


@dataclass
class TiempoMuerto:
    anio: int
    mes: int
    turno: str | None
    alcance: str
    por_categoria: dict[str, float] = field(default_factory=lambda: {"no_planificado": 0, "por_equipo": 0, "planificado": 0})
    areas: list[FilaPareto] = field(default_factory=list)
    causas: list[FilaPareto] = field(default_factory=list)
    total: float = 0
    turnos: int = 0

    @property
    def anterior(self) -> tuple[int, int]:
        return (self.anio - 1, 12) if self.mes == 1 else (self.anio, self.mes - 1)

    @property
    def siguiente(self) -> tuple[int, int]:
        return (self.anio + 1, 1) if self.mes == 12 else (self.anio, self.mes + 1)


def _pareto(filas: dict[tuple, FilaPareto]) -> list[FilaPareto]:
    orden = sorted((f for f in filas.values() if f.minutos > 0), key=lambda f: (-f.minutos, f.nombre))
    total = sum(f.minutos for f in orden)
    acumulado = 0.0
    mayor = orden[0].minutos if orden else 0
    for f in orden:
        acumulado += f.minutos
        f.pct = 100 * f.minutos / total
        f.pct_acumulado = 100 * acumulado / total
        f.barra = 100 * f.minutos / mayor
    return orden


def mes(sesion: Session, anio: int, mes_: int, turno: str | None = None, alcance: str = "perdidas") -> TiempoMuerto:
    alcance = alcance if alcance in ALCANCES else "perdidas"
    incluir = ALCANCES[alcance][1]
    primero = date(anio, mes_, 1)
    ultimo = date(anio, mes_, calendar.monthrange(anio, mes_)[1])
    filtro = [RegistroTurno.fecha_produccion.between(primero, ultimo), RegistroTurno.opero]
    if turno:
        filtro.append(Turno.clave == turno)

    registros = list(sesion.scalars(
        select(RegistroTurno).join(Turno).where(*filtro)
        .options(selectinload(RegistroTurno.paros).selectinload(EventoParo.causa).selectinload(CausaParo.area),
                 selectinload(RegistroTurno.paros).selectinload(EventoParo.causa).selectinload(CausaParo.subarea))
    ))
    no_vaciados = dict(sesion.execute(
        select(ProduccionParte.registro_turno_id, func.sum(ProduccionParte.moldes_no_vaciados))
        .where(ProduccionParte.registro_turno_id.in_([r.id for r in registros]))
        .group_by(ProduccionParte.registro_turno_id)
    ).all()) if registros else {}

    tm = TiempoMuerto(anio=anio, mes=mes_, turno=turno, alcance=alcance, turnos=len(registros))
    areas: dict[tuple, FilaPareto] = {}
    causas: dict[tuple, FilaPareto] = {}
    cats_por_fecha: dict[date, dict[int, str]] = {}
    for reg in registros:
        cats = cats_por_fecha.setdefault(reg.fecha_produccion, categorias_vigentes(sesion, reg.fecha_produccion))
        for e in reg.paros:
            categoria = cats[e.causa.area_id]
            tm.por_categoria[categoria] += e.minutos
            if categoria not in incluir:
                continue
            a = e.causa.area
            fa = areas.setdefault((a.id,), FilaPareto(a.nombre, "", categoria, 0, 0))
            fa.minutos += e.minutos
            fa.eventos += 1
            detalle = f"{a.nombre} · {e.causa.subarea.nombre}" if e.causa.subarea else a.nombre
            fc = causas.setdefault((e.causa_id,), FilaPareto(e.causa.nombre, detalle, categoria, 0, 0))
            fc.minutos += e.minutos
            fc.eventos += 1
        nv = no_vaciados.get(reg.id) or 0
        if nv:
            minutos = dh.minutos_de_moldes(nv, cap.ritmo_del_turno(sesion, reg))
            tm.por_categoria["por_equipo"] += minutos
            if "por_equipo" in incluir:
                for destino, clave in ((areas, ("por_equipo",)), (causas, ("por_equipo",))):
                    f = destino.setdefault(clave, FilaPareto(AREA_POR_EQUIPO, f"{AREA_POR_EQUIPO} (no vaciados × ciclo)",
                                                             "por_equipo", 0, 0))
                    f.minutos += minutos
                    f.eventos += 1  # turnos con moldes no vaciados

    tm.areas = _pareto(areas)
    tm.causas = _pareto(causas)
    tm.total = sum(f.minutos for f in tm.areas)
    return tm
