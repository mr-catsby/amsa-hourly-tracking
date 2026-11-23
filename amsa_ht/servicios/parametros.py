"""Parámetros configurables con vigencia: ritmo, desecho, objetivos del semáforo.

El tiempo de ciclo NO es un parámetro: se deriva del ritmo (3600 ÷ moldes/h),
así que mover el ritmo en Configuración mueve también el ciclo y las metas.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from amsa_ht.db.modelos import Bitacora, Parametro


@dataclass(frozen=True)
class Definicion:
    nombre: str
    unidad: str
    defecto: float
    minimo: float
    maximo: float
    entero: bool = False


DEFINICIONES: dict[str, Definicion] = {
    "ritmo_moldes_h": Definicion("Ritmo estándar DISA", "moldes/h", 195, 190, 220, entero=True),
    # Regla por hora: moldes a este ritmo + paros no pueden pasar de los minutos de la hora.
    "ritmo_maximo_moldes_h": Definicion("Ritmo máximo DISA (regla por hora)", "moldes/h", 220, 195, 260, entero=True),
    "pct_desecho": Definicion("Desecho objetivo", "%", 2.0, 0, 20),
    "obj_disponibilidad": Definicion("Objetivo de disponibilidad", "%", 85.0, 0, 100),
    "obj_rendimiento": Definicion("Objetivo de rendimiento", "%", 90.0, 0, 150),
    "obj_calidad": Definicion("Objetivo de calidad", "%", 98.0, 0, 100),
    "obj_egp": Definicion("Objetivo de EGP", "%", 74.97, 0, 100),
    "obj_egp_calculado": Definicion("EGP = D × R × C", "sí/no", 1, 0, 1, entero=True),
    "obj_cumplimiento": Definicion("Objetivo de cumplimiento", "%", 90.0, 0, 150),
    "banda_ambar_pts": Definicion("Banda ámbar del semáforo", "pts", 5.0, 0, 20),
    "tolerancia_t_muerto_min": Definicion("Tolerancia T. muerto x op. por hora", "min", 5, 0, 30, entero=True),
}


class ParametroInvalido(ValueError):
    pass


def validar(clave: str, valor: float) -> float:
    if clave not in DEFINICIONES:
        raise ParametroInvalido(f"Parámetro desconocido: {clave}")
    d = DEFINICIONES[clave]
    if d.entero and float(valor) != int(valor):
        raise ParametroInvalido(f"{d.nombre} debe ser un número entero.")
    if not d.minimo <= valor <= d.maximo:
        raise ParametroInvalido(
            f"{d.nombre} debe estar entre {d.minimo:g} y {d.maximo:g} {d.unidad}."
        )
    return float(valor)


def valor_vigente(sesion: Session, clave: str, fecha: date) -> float:
    valor = sesion.scalar(
        select(Parametro.valor)
        .where(Parametro.clave == clave, Parametro.vigente_desde <= fecha)
        .order_by(Parametro.vigente_desde.desc())
        .limit(1)
    )
    if valor is None:
        return DEFINICIONES[clave].defecto
    return valor


def vigentes(sesion: Session, fecha: date) -> dict[str, float]:
    valores = {clave: valor_vigente(sesion, clave, fecha) for clave in DEFINICIONES}
    if valores["obj_egp_calculado"]:
        valores["obj_egp"] = round(
            valores["obj_disponibilidad"] * valores["obj_rendimiento"] * valores["obj_calidad"] / 10_000, 2
        )
    return valores


def tiempo_ciclo_s(ritmo_moldes_h: float) -> float:
    return 3600 / ritmo_moldes_h


def meta_moldes(ritmo_moldes_h: float, horas: float) -> int:
    """Meta del intervalo, redondeada hacia arriba en .5 (195 × 7.5 h = 1,463)."""
    return int(ritmo_moldes_h * horas + 0.5)


def fijar(
    sesion: Session,
    clave: str,
    valor: float,
    vigente_desde: date,
    motivo: str,
    usuario_id: int | None = None,
) -> Parametro:
    """Guarda un valor nuevo con su vigencia y lo deja en la bitácora."""
    valor = validar(clave, valor)
    if not motivo.strip():
        raise ParametroInvalido("Escribe el motivo del cambio.")
    anterior = valor_vigente(sesion, clave, vigente_desde)
    existente = sesion.scalar(
        select(Parametro).where(Parametro.clave == clave, Parametro.vigente_desde == vigente_desde)
    )
    if existente:
        existente.valor, existente.motivo, existente.creado_por_id = valor, motivo, usuario_id
        registro = existente
    else:
        registro = Parametro(clave=clave, valor=valor, vigente_desde=vigente_desde,
                             motivo=motivo, creado_por_id=usuario_id)
        sesion.add(registro)
    sesion.flush()
    sesion.add(
        Bitacora(
            tabla="parametro", registro_id=registro.id, accion="cambio" if existente else "alta",
            antes={"clave": clave, "valor": anterior},
            despues={"clave": clave, "valor": valor, "vigente_desde": vigente_desde.isoformat()},
            usuario_id=usuario_id, motivo=motivo,
        )
    )
    sesion.commit()
    return registro
