"""Datos iniciales: turnos, línea y parámetros vigentes. Solo inserta lo que falta.

Las áreas, causas y números de parte se cargan desde el REPORTE-PRODUCCION
en la Entrega 1c.
"""

from __future__ import annotations

from datetime import date, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from amsa_ht.db.modelos import Linea, Parametro, Turno
from amsa_ht.servicios.parametros import DEFINICIONES

VIGENCIA_INICIAL = date(2020, 1, 1)

TURNOS = [
    # clave, nombre, inicio, fin, horas disponibles (REPORTE-PRODUCCION, filas 5–7)
    ("1", "1°", time(6, 0), time(14, 0), 8.0),
    ("2", "2°", time(14, 0), time(21, 30), 7.5),
    ("3", "3°", time(21, 30), time(6, 0), 8.5),
]

LINEAS = ["DISA"]


def sembrar(sesion: Session) -> None:
    claves = set(sesion.scalars(select(Turno.clave)))
    for orden, (clave, nombre, ini, fin, horas) in enumerate(TURNOS, start=1):
        if clave not in claves:
            sesion.add(
                Turno(clave=clave, nombre=nombre, hora_inicio=ini, hora_fin=fin,
                      horas_disponibles=horas, orden=orden)
            )

    lineas = set(sesion.scalars(select(Linea.nombre)))
    for nombre in LINEAS:
        if nombre not in lineas:
            sesion.add(Linea(nombre=nombre))

    con_valor = set(sesion.scalars(select(Parametro.clave)))
    for clave, definicion in DEFINICIONES.items():
        if clave not in con_valor:
            sesion.add(
                Parametro(clave=clave, valor=definicion.defecto, vigente_desde=VIGENCIA_INICIAL,
                          motivo="Valor inicial acordado (24 oct 2026)")
            )
    sesion.commit()
