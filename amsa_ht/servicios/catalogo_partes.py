"""Catálogo de números de parte (Configuración → Números de parte).

Agregar, editar y desactivar partes. El código no se edita: es como la carga del
reporte reconoce la parte. Las piezas de cada turno se calculan con las
impresiones del catálogo, así que cambiar las impresiones de una parte que ya
tiene turnos capturados también cambia sus piezas: en ese caso se pide motivo.
Todo cambio queda en la bitácora.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from amsa_ht.db.modelos import Bitacora, NumeroParte, ProduccionParte
from amsa_ht.servicios.captura import CapturaInvalida

MAX_MOTIVO = 300

# (campo, etiqueta, tipo, obligatorio) en el orden de las columnas de partes del REPORTE-PRODUCCION.
CAMPOS: list[tuple[str, str, str, bool]] = [
    ("impresiones", "Impresiones", "entero", True),
    ("metal_impresion_kg", "Metal/impresión kg", "decimal", False),
    ("metal_molde_kg", "Metal/molde kg", "decimal", False),
    ("metal_sistema_kg", "Metal/sistema kg", "decimal", False),
    ("inoculante_molde_g", "Inoculante/molde g", "decimal", False),
    ("peso_corazon_kg", "Peso corazón kg", "decimal", False),
    ("peso_molde_kg", "Peso molde kg", "decimal", False),
    ("operadores", "Operadores", "entero", False),
    ("costo_unitario", "Costo $/pieza", "decimal", False),
]
MINIMOS = {"impresiones": 1}


class ParteInvalida(CapturaInvalida):
    pass


# ---------------------------------------------------------------- consulta


@dataclass
class FilaParte:
    parte: NumeroParte
    turnos: int


def turnos_por_parte(sesion: Session) -> dict[int, int]:
    return dict(sesion.execute(select(ProduccionParte.numero_parte_id, func.count())
                               .group_by(ProduccionParte.numero_parte_id)).all())


def lista(sesion: Session, texto: str = "") -> list[FilaParte]:
    """Activos primero, por código; el texto busca en código y modelo."""
    turnos = turnos_por_parte(sesion)
    buscar = (texto or "").strip().lower()
    partes = sesion.scalars(select(NumeroParte).order_by(NumeroParte.activo.desc(), NumeroParte.codigo))
    return [FilaParte(p, turnos.get(p.id, 0)) for p in partes
            if not buscar or buscar in p.codigo.lower() or buscar in p.modelo.lower()]


def obtener(sesion: Session, parte_id: int) -> NumeroParte:
    p = sesion.get(NumeroParte, parte_id)
    if p is None:
        raise LookupError(parte_id)
    return p


# ---------------------------------------------------------------- validación


def _numero(texto: str | None, campo: str, etiqueta: str, tipo: str, obligatorio: bool) -> float | int | None:
    t = (texto or "").strip().replace(",", "").replace("$", "").strip()
    if not t:
        if obligatorio:
            raise ParteInvalida(f"Escribe «{etiqueta}».")
        return None
    try:
        valor = float(t)
    except ValueError:
        raise ParteInvalida(f"«{etiqueta}» debe ser un número.") from None
    if tipo == "entero" and not valor.is_integer():
        raise ParteInvalida(f"«{etiqueta}» debe ser un número entero.")
    if valor < 0:
        raise ParteInvalida(f"«{etiqueta}» no puede ser negativo.")
    if campo in MINIMOS and valor < MINIMOS[campo]:
        raise ParteInvalida(f"«{etiqueta}» debe ser al menos {MINIMOS[campo]}.")
    return int(valor) if tipo == "entero" else valor


def _valores(datos: Mapping[str, str]) -> dict:
    modelo = " ".join((datos.get("modelo") or "").split())
    if not modelo:
        raise ParteInvalida("Escribe el modelo.")
    if len(modelo) > 80:
        raise ParteInvalida("El modelo admite hasta 80 caracteres.")
    return {"modelo": modelo, **{c: _numero(datos.get(c), c, e, t, o) for c, e, t, o in CAMPOS}}


def _foto(p: NumeroParte) -> dict:
    return {"codigo": p.codigo, "modelo": p.modelo, "activo": p.activo, **{c: getattr(p, c) for c, *_ in CAMPOS}}


# ---------------------------------------------------------------- altas y cambios


def agregar(sesion: Session, datos: Mapping[str, str], actor_id: int | None) -> NumeroParte:
    codigo = (datos.get("codigo") or "").strip()
    if not codigo or len(codigo) > 30 or any(ch.isspace() for ch in codigo):
        raise ParteInvalida("Escribe el número de parte, sin espacios (hasta 30 caracteres).")
    otra = sesion.scalar(select(NumeroParte).where(func.lower(NumeroParte.codigo) == codigo.lower()))
    if otra is not None:
        raise ParteInvalida(f"Ya existe el número de parte {otra.codigo}"
                            + ("" if otra.activo else " (desactivado: puedes reactivarlo)") + ".")
    p = NumeroParte(codigo=codigo, **_valores(datos))
    sesion.add(p)
    sesion.flush()
    sesion.add(Bitacora(tabla="numero_parte", registro_id=p.id, accion="alta", despues=_foto(p), usuario_id=actor_id,
                        motivo="Alta en Configuración"))
    sesion.commit()
    return p


def actualizar(sesion: Session, parte_id: int, datos: Mapping[str, str], actor_id: int | None) -> NumeroParte:
    p = obtener(sesion, parte_id)
    nuevos = {**_valores(datos), "activo": datos.get("activo") == "si"}
    antes = {k: getattr(p, k) for k in nuevos if getattr(p, k) != nuevos[k]}
    if not antes:
        return p
    turnos = turnos_por_parte(sesion).get(p.id, 0)
    motivo = " ".join((datos.get("motivo") or "").split()) or None
    if "impresiones" in antes and turnos and (not motivo or len(motivo) < 5):
        raise ParteInvalida(f"{p.codigo} tiene {turnos} turnos capturados: cambiar las impresiones de {p.impresiones} "
                            f"a {nuevos['impresiones']} también cambia sus piezas. Escribe el motivo.")
    if motivo and len(motivo) > MAX_MOTIVO:
        raise ParteInvalida(f"El motivo admite hasta {MAX_MOTIVO} caracteres.")
    for k in antes:
        setattr(p, k, nuevos[k])
    sesion.add(Bitacora(tabla="numero_parte", registro_id=p.id, accion="cambio", antes=antes,
                        despues={k: nuevos[k] for k in antes}, usuario_id=actor_id,
                        motivo=motivo or "Cambio en Configuración"))
    sesion.commit()
    return p
