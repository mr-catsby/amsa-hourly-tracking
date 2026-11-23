"""Cálculos puros del hora × hora.

- Los intervalos se cortan en horas cerradas del reloj: el 2° turno termina con
  21:00–21:30 y el 3° empieza con 21:30–22:00.
- Un paro con hora se reparte entre los intervalos que toca, por minutos de traslape.
- T. muerto x operación = minutos del intervalo − paros − moldes producidos × 60 ÷ ritmo.
  Es el mismo concepto del EGP (tiempo operativo que los moldes no explican)
  aplicado a cada hora. Puede salir negativo: más moldes de los que da el ritmo
  en el tiempo sin paro (la DISA corrió más rápido o sobra paro en esa hora).

Regla por hora (entrega 2f-1): los moldes al ritmo MÁXIMO de la DISA más los minutos de
paro no pueden pasar de los minutos del intervalo. Si no caben, el tiempo se está
contando dos veces (es lo que hoy lleva al rendimiento arriba de 100%) y la hora
no se guarda. Si caben solo a un ritmo entre el estándar y el máximo, se guardan
marcadas "arriba del estándar" para que CALIDAD las revise.

Las comparaciones de la regla se hacen con enteros (moldes x 60 contra minutos x
ritmo) para que un caso justo en el límite no dependa del redondeo.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta


def cortar(inicio: datetime, fin: datetime) -> list[tuple[datetime, datetime]]:
    """Parte la ventana [inicio, fin) en intervalos que terminan en hora cerrada."""
    intervalos = []
    actual = inicio
    while actual < fin:
        siguiente = min(actual.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1), fin)
        intervalos.append((actual, siguiente))
        actual = siguiente
    return intervalos


def minutos(inicio: datetime, fin: datetime) -> int:
    return int((fin - inicio).total_seconds() // 60)


def traslape(a_ini: datetime, a_fin: datetime, b_ini: datetime, b_fin: datetime) -> int:
    """Minutos en común entre dos tramos."""
    return max(0, minutos(max(a_ini, b_ini), min(a_fin, b_fin)))


def redondear(valor: float) -> int:
    """Redondeo de planta: .5 hacia arriba, también para negativos (−2.5 → −2)."""
    return math.floor(valor + 0.5)


def meta(ritmo_moldes_h: float, minutos_intervalo: int) -> int:
    """Moldes que da la DISA al ritmo en ese intervalo (195 en 60 min, 98 en 30 min)."""
    return redondear(ritmo_moldes_h * minutos_intervalo / 60)


def minutos_de_moldes(moldes: int, ritmo_moldes_h: float) -> float:
    """Tiempo que toman los moldes al ritmo: moldes × ciclo."""
    return moldes * 60 / ritmo_moldes_h


def t_muerto_operacion(minutos_intervalo: int, minutos_paro: int, moldes: int, ritmo_moldes_h: float) -> int:
    return redondear(minutos_intervalo - minutos_paro - minutos_de_moldes(moldes, ritmo_moldes_h))


#------------------------------------------------------------ regla por hora


def cabe(minutos_intervalo: int, minutos_paro: int, moldes:int, ritmo_maximo: int) -> bool:
    """¿Locs moldes al ritmo máximo más el paro caben en el intervalo?"""
    return moldes * 60 <= (minutos_intervalo - minutos_paro) * ritmo_maximo


def paro_maximo(minutos_intervalo: int, moldes: int | None, ritmo_maximo: int) -> int:
    """Minutos de paro que caben como máximo en el intervalo con esos moldes (sin moldes, todo el intervalo)."""
    if not moldes:
        return minutos_intervalo
    return max(0, (minutos_intervalo * ritmo_maximo - moldes * 60) // ritmo_maximo)


def minutos_minimos(moldes: int, ritmo_maximo: int) -> int:
    """Lo menos que tardan esos moldes (al ritmo máximo), redondeado hacia arriba."""
    return math.ceil(moldes * 60 / ritmo_maximo)


def ritmo_implicito(minutos_intervalo: int, minutos_paro: int, moldes: int) -> int | None:
    """Ritmo al que tuvo que moldear la DISA para hacer esos moldes en el tiempo sin paro."""
    operando = minutos_intervalo - minutos_paro
    return redondear(moldes * 60 / operando) if operando > 0 else None


@dataclass(frozen=True)
class Evaluacion:
    