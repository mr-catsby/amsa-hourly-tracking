"""EGP (eficiencia global de producción) = D × R × C, con los minutos del turno.

- Tiempo planeado = minutos del turno − paros planificados (Capacidad, Programado).
- Tiempo operativo = planeado − paros no planificados − paro por equipo.
  El paro por equipo no se captura: son los moldes no vaciados × ciclo.
- Tiempo neto = moldes vaciados × ciclo.
- Tiempo bueno = neto × (100 − desecho objetivo) ÷ 100, mientras no se capture
  el desecho real.
- D = operativo ÷ planeado; R = neto ÷ operativo; C = bueno ÷ neto.
  EGP = D × R × C = bueno ÷ planeado.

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
    bueno: float = 0

    def __add__(self, otro: Tiempos) -> Tiempos:
        return Tiempos(
            self.turno + otro.turno,
            self.planificado + otro.planificado,
            self.no_planificado + otro.no_planificado,
            self.por_equipo + otro.por_equipo,
            self.neto + otro.neto,
            self.bueno + otro.bueno,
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
                  vaciados: int, no_vaciados: int, ritmo_moldes_h: float, pct_desecho: float) -> Tiempos:
    ciclo_min = 60 / ritmo_moldes_h
    neto = vaciados * ciclo_min
    return Tiempos(minutos_turno, planificado, no_planificado, no_vaciados * ciclo_min, neto,
                   neto * (100 - pct_desecho) / 100)


def calcular(t: Tiempos, pct_desecho: float | None = None) -> Egp:
    """D, R, C y EGP en %. None cuando no hay tiempo con qué dividir.

    C sale de los minutos buenos ÷ netos (así el mes pondera el desecho de cada día);
    sin moldes vaciados se usa el desecho objetivo, si se da.
    """
    if t.neto > 0:
        c = 100 * t.bueno / t.neto
    else:
        c = None if pct_desecho is None else 100 - pct_desecho
    if t.planeado <= 0:
        return Egp(t, None, None, c, None)
    d = 100 * t.operativo / t.planeado
    r = 100 * t.neto / t.operativo if t.operativo > 0 else None
    egp = 100 * t.bueno / t.planeado
    return Egp(t, d, r, c, egp)
