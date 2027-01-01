"""EGP del turno con sus objetivos y semáforos (Fase 2, paso 3a)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from amsa_ht.db.modelos import RegistroTurno
from amsa_ht.dominio import egp as de
from amsa_ht.dominio import produccion as prod
from amsa_ht.servicios import captura as cap
from amsa_ht.servicios import parametros, paros


@dataclass
class Indicador:
    valor: float | None
    objetivo: float
    estado: str | None


@dataclass
class EgpTurno:
    opero: bool
    calculo: de.Egp | None
    disponibilidad: Indicador | None = None
    rendimiento: Indicador | None = None
    calidad: Indicador | None = None
    egp: Indicador | None = None


def _indicador(valor: float | None, objetivo: float, banda: float) -> Indicador:
    return Indicador(valor, objetivo, prod.estado_semaforo(valor, objetivo, banda))


def tiempos(sesion: Session, registro: RegistroTurno, pct_desecho: float | None = None) -> de.Tiempos | None:
    """Minutos del turno para el EGP; None si la línea no operó (no cuenta)."""
    if not registro.opero:
        return None
    res = cap.resumen(sesion, registro)
    rp = paros.resumen(paros.cargar(sesion, registro.id))
    return de.tiempos_turno(
        minutos_turno=registro.horas_disponibles * 60,
        planificado=rp.por_categoria["planificado"],
        no_planificado=rp.por_categoria["no_planificado"],
        vaciados=res.vaciados, no_vaciados=res.no_vaciados, ritmo_moldes_h=res.ritmo,
        pct_desecho=pct_desecho if pct_desecho is not None
        else parametros.valor_vigente(sesion, "pct_desecho", registro.fecha_produccion),
    )


def indicadores(t: de.Tiempos | None, p: dict[str, float], opero: bool = True) -> EgpTurno:
    if t is None:
        return EgpTurno(opero=opero, calculo=None)
    calc = de.calcular(t, p["pct_desecho"])
    banda = p["banda_ambar_pts"]
    return EgpTurno(
        opero=opero, calculo=calc,
        disponibilidad=_indicador(calc.disponibilidad, p["obj_disponibilidad"], banda),
        rendimiento=_indicador(calc.rendimiento, p["obj_rendimiento"], banda),
        calidad=_indicador(calc.calidad, p["obj_calidad"], banda),
        egp=_indicador(calc.egp, p["obj_egp"], banda),
    )


def del_turno(sesion: Session, registro: RegistroTurno) -> EgpTurno:
    p = parametros.vigentes(sesion, registro.fecha_produccion)
    return indicadores(tiempos(sesion, registro, p["pct_desecho"]), p, opero=registro.opero)
