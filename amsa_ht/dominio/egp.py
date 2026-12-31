"""EGP (eficiencia global de producción) = D × R × C, con los minutos del turno.

- Tiempo planeado = minutos del turno − paros planificados (Capacidad, Programado).
- Tiempo operativo = planeado − paros no planificados − paro por equipo.
  El paro por equipo no se captura: son los moldes no vaciados × ciclo.
- Tiempo neto = moldes vaciados × ciclo.
- D = operativo ÷ planeado; R = neto ÷ operativo; C = 100 − desecho objetivo,
  mientras no se capture el desecho real.

Todo se guarda en minutos para que el día y el mes se calculen sumando
minutos (ponderado por tiempo), nunca promediando porcentajes.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Tiempos:
    """Minutos de uno o varios turnos; se suman para el día y el mes."""

    turno: float = 0
    planificado: float = 0
    no_planificado: float = 0
    por_equipo: float = 0
    neto: float = 0

    def __add__(self, otro: Tiempos) -> Tiempos:
        return Tiempos(
            self.turno + otro.turno,
            self.planificado + otro.planificado,
            self.no_planificado + otro.no_planificado,
            self.por_equipo + otro.por_equipo,
            self.neto + otro.neto,
        )

    @property
    def planeado(self) -> float:
        return self.turno - self.planificado

    @property
    def operativo(self) -> float:
        return self.planeado - self.no_planificado - self.por_equipo


@dataclass(frozen=True)
class Egp:
    tiempos: Tiempos
    disponibilidad: float | None
    rendimiento: float | None
    calidad: float | None
    egp: float | None


def tiempos_turno(minutos_turno: float, planificado: float, no_planificado: float,
                  vaciados: int, no_vaciados: int, ritmo_moldes_h: float) -> Tiempos:
    ciclo_min = 60 / ritmo_moldes_h
    return Tiempos(minutos_turno, planificado, no_planificado, no_vaciados * ciclo_min, vaciados * ciclo_min)


def calcular(t: Tiempos, pct_desecho: float) -> Egp:
    """D, R, C y EGP en %. None cuando no hay tiempo con qué dividir."""
    c = 100 - pct_desecho
    if t.planeado <= 0:
        return Egp(t, None, None, c, None)
    d = 100 * t.operativo / t.planeado
    r = 100 * t.neto / t.operativo if t.operativo > 0 else None
    egp = d * r * c / 10_000 if r is not None else 0.0
    return Egp(t, d, r, c, egp)
