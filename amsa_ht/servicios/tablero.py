"""Tablero del mes: EGP por día y por mes (Fase 2, paso 3b).

El día y el mes suman los minutos de sus turnos (dominio/egp.Tiempos) y de ahí
sacan D, R, C y EGP: un turno largo pesa más que uno corto y nunca se
promedian porcentajes. Cuentan los turnos capturados en que la línea operó,
en borrador o cerrados; el tablero dice cuántos siguen en borrador.
El 3° turno cuenta en el día en que empieza (fecha de producción).
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from amsa_ht.db.modelos import RegistroTurno, Turno
from amsa_ht.dominio import egp as de
from amsa_ht.servicios import egp, parametros


@dataclass
class CeldaTurno:
    registro_id: int
    clave: str
    estado: str
    indicadores: egp.EgpTurno


@dataclass
class Dia:
    fecha: date
    turnos: dict[str, CeldaTurno] = field(default_factory=dict)
    tiempos: de.Tiempos | None = None
    indicadores: egp.EgpTurno | None = None


@dataclass
class TableroMes:
    anio: int
    mes: int
    claves_turno: list[tuple[str, str]]  # (clave, nombre) en orden
    dias: list[Dia]
    indicadores: egp.EgpTurno
    turnos_contados: int = 0
    turnos_borrador: int = 0
    turnos_sin_operar: int = 0

    @property
    def anterior(self) -> tuple[int, int]:
        return (self.anio - 1, 12) if self.mes == 1 else (self.anio, self.mes - 1)

    @property
    def siguiente(self) -> tuple[int, int]:
        return (self.anio + 1, 1) if self.mes == 12 else (self.anio, self.mes + 1)


def leer_mes(texto: str | None, hoy: date) -> tuple[int, int]:
    """'2026-09' → (2026, 9); vacío o mal escrito → el mes de hoy."""
    try:
        anio, mes = (int(x) for x in (texto or "").split("-"))
        if 2000 <= anio <= 2100 and 1 <= mes <= 12:
            return anio, mes
    except ValueError:
        pass
    return hoy.year, hoy.month


def mes(sesion: Session, anio: int, mes_: int, hoy: date | None = None) -> TableroMes:
    hoy = hoy or date.today()
    primero = date(anio, mes_, 1)
    ultimo = date(anio, mes_, calendar.monthrange(anio, mes_)[1])
    turnos = list(sesion.scalars(select(Turno).where(Turno.activo).order_by(Turno.orden)))
    registros = list(sesion.scalars(
        select(RegistroTurno)
        .join(Turno)
        .where(RegistroTurno.fecha_produccion.between(primero, ultimo))
        .order_by(RegistroTurno.fecha_produccion, Turno.orden)
    ))

    dias: dict[date, Dia] = {}
    total = de.Tiempos()
    contados = borrador = sin_operar = 0
    for reg in registros:
        p = parametros.vigentes(sesion, reg.fecha_produccion)
        t = egp.tiempos(sesion, reg, p["pct_desecho"])
        dia = dias.setdefault(reg.fecha_produccion, Dia(reg.fecha_produccion))
        dia.turnos[reg.turno.clave] = CeldaTurno(reg.id, reg.turno.clave, reg.estado,
                                                 egp.indicadores(t, p, opero=reg.opero))
        if t is None:
            sin_operar += 1
            continue
        contados += 1
        borrador += reg.estado == "borrador"
        dia.tiempos = t if dia.tiempos is None else dia.tiempos + t
        total = total + t

    for dia in dias.values():
        dia.indicadores = egp.indicadores(dia.tiempos, parametros.vigentes(sesion, dia.fecha))

    # Objetivos del mes: los vigentes al cierre del mes, o hoy si el mes sigue en curso.
    p_mes = parametros.vigentes(sesion, min(ultimo, max(hoy, primero)))
    return TableroMes(
        anio=anio, mes=mes_,
        claves_turno=[(t.clave, t.nombre) for t in turnos],
        dias=[dias[f] for f in sorted(dias)],
        indicadores=egp.indicadores(total if contados else None, p_mes),
        turnos_contados=contados, turnos_borrador=borrador, turnos_sin_operar=sin_operar,
    )
