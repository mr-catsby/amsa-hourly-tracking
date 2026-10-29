"""Cálculos de producción por número de parte y del turno (columnas del REPORTE-PRODUCCION)."""

from __future__ import annotations


def producidos(vaciados: int, no_vaciados: int) -> int:
    """Total producidos (col. R) = vaciados (L) + no vaciados (O)."""
    return vaciados + no_vaciados


def piezas_vaciadas(vaciados: int, impresiones: int) -> int:
    """Piezas vaciadas (col. U) = moldes vaciados × impresiones del modelo."""
    return vaciados * impresiones


def eficiencia_moldeo(vaciados: int, no_vaciados: int) -> float | None:
    """% eficiencia de moldeo (col. AA) = vaciados ÷ producidos × 100.

    Para el total del turno se usa con las sumas (ponderado por moldes), no el
    promedio de los porcentajes de cada parte.
    """
    total = vaciados + no_vaciados
    return None if total == 0 else 100 * vaciados / total


def cumplimiento(real: int, programado: int | None) -> float | None:
    """% de cumplimiento = moldes vaciados ÷ moldes programados × 100."""
    return None if not programado else 100 * real / programado


def estado_semaforo(valor: float | None, objetivo: float, banda: float) -> str | None:
    """'verde' si alcanza el objetivo, 'ambar' dentro de la banda, 'rojo' por debajo."""
    if valor is None:
        return None
    if valor >= objetivo:
        return "verde"
    if valor >= objetivo - banda:
        return "ambar"
    return "rojo"
