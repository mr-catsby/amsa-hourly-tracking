"""Captura del turno, parte 2: paros.

- Con hora: inicio y fin dentro del turno; los minutos se calculan.
- Acumulado: solo minutos. Entra completo al total del turno y queda "por
  asignar" hasta que el supervisor lo reparte por hora en Hora × hora.

Las causas del área por equipo ("Moldes no vaciados") no se capturan como paro:
ese tiempo se calcula con los moldes no vaciados × ciclo, para no contarlo dos veces.

El 3° turno cruza la medianoche: una hora menor que su inicio (p. ej. 02:15)
pertenece al día siguiente, pero el paro sigue contando en la fecha del turno.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session, selectinload

from amsa_ht.db.modelos import AreaParo, CausaParo, EventoParo, RegistroTurno, SubareaParo
from amsa_ht.dominio import horas as dh
from amsa_ht.servicios.categorias import categorias_vigentes
from amsa_ht.servicios.captura import CapturaInvalida

CATEGORIA_TEXTO = {"no_planificado": "No planificado", "por_equipo": "Por equipo", "planificado": "Planificado"}
MAX_OBSERVACIONES = 300


# ---------------------------------------------------------------- horario del turno


def ventana(registro: RegistroTurno) -> tuple[datetime, datetime]:
    t = registro.turno
    inicio = datetime.combine(registro.fecha_produccion, t.hora_inicio)
    fin = datetime.combine(registro.fecha_produccion, t.hora_fin)
    if fin <= inicio:
        fin += timedelta(days=1)
    return inicio, fin


def _hora(texto: str, nombre: str) -> time:
    """Hora de 24 h: acepta 07:22, 7:22, 0722 o 722."""
    t = (texto or "").strip().replace(".", ":")
    if not t:
        raise CapturaInvalida(f"Escribe la hora de {nombre}.")
    try:
        if ":" in t:
            h, m = t.split(":")[:2]
        elif t.isdigit() and len(t) in (3, 4):
            h, m = t[:-2], t[-2:]
        else:
            raise ValueError(t)
        return time(int(h), int(m))
    except (ValueError, TypeError):
        raise CapturaInvalida(f"La hora de {nombre} debe tener el formato de 24 h HH:MM (p. ej. 07:22).") from None


def _en_turno(registro: RegistroTurno, hora: time) -> datetime:
    """Convierte una hora del reloj a fecha y hora real dentro del turno."""
    inicio, _ = ventana(registro)
    dt = datetime.combine(registro.fecha_produccion, hora)
    if dt < inicio and registro.turno.hora_fin <= registro.turno.hora_inicio:
        dt += timedelta(days=1)  # madrugada del 3° turno
    return dt


def _fmt(dt: datetime) -> str:
    return dt.strftime("%H:%M")


# ---------------------------------------------------------------- lectura del formulario


def _causa(sesion: Session, texto: str) -> CausaParo:
    try:
        causa = sesion.get(CausaParo, int(texto))
    except (TypeError, ValueError):
        causa = None
    if causa is None or not causa.activa:
        raise CapturaInvalida("Elige la causa del paro.")
    if causa.area.categoria == "por_equipo":
        raise CapturaInvalida(f"«{causa.nombre}» no se captura como paro: su tiempo se calcula con los moldes "
                              "no vaciados × ciclo. Elige otra causa.")
    return causa


def _minutos(texto: str) -> int:
    t = (texto or "").strip()
    if not t:
        raise CapturaInvalida("Escribe los minutos del paro acumulado.")
    try:
        valor = float(t)
    except ValueError:
        raise CapturaInvalida("Los minutos deben ser un número.") from None
    if not valor.is_integer() or valor <= 0:
        raise CapturaInvalida("Los minutos deben ser un número entero mayor que cero.")
    return int(valor)


@dataclass
class _Paro:
    causa: CausaParo
    modo: str
    inicio: datetime | None
    fin: datetime | None
    minutos: int
    observaciones: str | None


def _leer(sesion: Session, registro: RegistroTurno, datos: Mapping[str, str]) -> _Paro:
    modo = (datos.get("modo") or "con_hora").strip()
    if modo not in ("con_hora", "acumulado"):
        raise CapturaInvalida("Elige si el paro tiene hora o es acumulado.")
    causa = _causa(sesion, datos.get("causa_id", ""))
    obs = (datos.get("observaciones") or "").strip() or None
    if obs and len(obs) > MAX_OBSERVACIONES:
        raise CapturaInvalida(f"Las observaciones admiten hasta {MAX_OBSERVACIONES} caracteres.")

    v_ini, v_fin = ventana(registro)
    turno_min = int((v_fin - v_ini).total_seconds() // 60)
    if modo == "acumulado":
        minutos = _minutos(datos.get("minutos", ""))
        if minutos > turno_min:
            raise CapturaInvalida(f"Un paro no puede durar más que el turno ({turno_min} min).")
        return _Paro(causa, modo, None, None, minutos, obs)

    inicio = _en_turno(registro, _hora(datos.get("inicio", ""), "inicio"))
    fin = _en_turno(registro, _hora(datos.get("fin", ""), "fin"))
    if not (v_ini <= inicio < v_fin):
        raise CapturaInvalida(f"El inicio debe estar dentro del turno ({_fmt(v_ini)}–{_fmt(v_fin)}).")
    if fin <= inicio:
        raise CapturaInvalida(f"La hora de fin debe ser posterior a {_fmt(inicio)}.")
    if fin > v_fin:
        raise CapturaInvalida(f"El paro termina después del turno ({_fmt(v_fin)}). Captura hasta las {_fmt(v_fin)}.")
    minutos = int((fin - inicio).total_seconds() // 60)
    return _Paro(causa, modo, inicio, fin, minutos, obs)


def _validar_contra_otros(registro: RegistroTurno, paro: _Paro, excluir_id: int | None = None) -> None:
    otros = [e for e in registro.paros if e.id != excluir_id]
    if paro.modo == "con_hora":
        for e in otros:
            if e.modo == "con_hora" and paro.inicio < e.fin and paro.fin > e.inicio:
                raise CapturaInvalida(f"Se encima con el paro de {_fmt(e.inicio)}–{_fmt(e.fin)}. Corrige las horas.")
    v_ini, v_fin = ventana(registro)
    turno_min = int((v_fin - v_ini).total_seconds() // 60)
    total = sum(e.minutos for e in otros) + paro.minutos
    if total > turno_min:
        raise CapturaInvalida(f"Los paros sumarían {total} min y el turno solo tiene {turno_min} min.")
    if paro.modo == "con_hora":
        _validar_horas(registro, paro, otros)


def _validar_horas(registro: RegistroTurno, paro: _Paro, otros: list[EventoParo]) -> None:
    """Un paro con hora no cabe en una hora que ya llenaron los acumulados asignados."""
    for i_ini, i_fin in dh.cortar(*ventana(registro)):
        nuevo = dh.traslape(paro.inicio, paro.fin, i_ini, i_fin)
        if not nuevo:
            continue
        con_hora = sum(dh.traslape(e.inicio, e.fin, i_ini, i_fin) for e in otros if e.modo == "con_hora")
        asignados = sum(a.minutos for e in otros for a in e.asignaciones if a.intervalo_inicio == i_ini)
        capacidad = dh.minutos(i_ini, i_fin)
        if con_hora + asignados + nuevo > capacidad:
            raise CapturaInvalida(
                f"En {_fmt(i_ini)}–{_fmt(i_fin)} ya hay {asignados} min de acumulados asignados; con este paro "
                f"esa hora sumaría {con_hora + asignados + nuevo} min de {capacidad}. "
                "Devuelve parte del acumulado en Hora × hora."
            )


def _editable(registro: RegistroTurno) -> None:
    if registro.estado == "cerrado":
        raise CapturaInvalida("Este turno ya está cerrado. Calidad o Admin pueden reabrirlo con motivo.")


# ---------------------------------------------------------------- alta, cambio y baja


def agregar(sesion: Session, registro: RegistroTurno, datos: Mapping[str, str],
            usuario_id: int | None = None) -> EventoParo:
    _editable(registro)
    paro = _leer(sesion, registro, datos)
    _validar_contra_otros(registro, paro)
    evento = EventoParo(causa=paro.causa, modo=paro.modo, inicio=paro.inicio, fin=paro.fin,
                        minutos=paro.minutos, observaciones=paro.observaciones, capturado_por_id=usuario_id)
    registro.paros.append(evento)
    sesion.commit()
    return evento


def _evento(registro: RegistroTurno, evento_id: int) -> EventoParo:
    evento = next((e for e in registro.paros if e.id == evento_id), None)
    if evento is None:
        raise LookupError(evento_id)
    return evento


def actualizar(sesion: Session, registro: RegistroTurno, evento_id: int, datos: Mapping[str, str]) -> EventoParo:
    _editable(registro)
    evento = _evento(registro, evento_id)
    paro = _leer(sesion, registro, datos)
    _validar_contra_otros(registro, paro, excluir_id=evento_id)
    if evento.asignaciones and (paro.modo != "acumulado" or paro.minutos < sum(a.minutos for a in evento.asignaciones)):
        raise CapturaInvalida("Este acumulado ya tiene minutos asignados por hora; quita las asignaciones antes de reducirlo.")
    evento.causa, evento.modo, evento.inicio, evento.fin = paro.causa, paro.modo, paro.inicio, paro.fin
    evento.minutos, evento.observaciones = paro.minutos, paro.observaciones
    sesion.commit()
    return evento


def borrar(sesion: Session, registro: RegistroTurno, evento_id: int) -> None:
    _editable(registro)
    registro.paros.remove(_evento(registro, evento_id))
    sesion.commit()


# ---------------------------------------------------------------- consultas para la pantalla


def cargar(sesion: Session, registro_id: int) -> RegistroTurno:
    """El turno con sus paros, causas y áreas (para validar y mostrar)."""
    registro = sesion.scalar(
        select(RegistroTurno)
        .where(RegistroTurno.id == registro_id)
        .options(
            selectinload(RegistroTurno.paros).selectinload(EventoParo.causa).selectinload(CausaParo.area),
            selectinload(RegistroTurno.paros).selectinload(EventoParo.causa).selectinload(CausaParo.subarea),
            selectinload(RegistroTurno.paros).selectinload(EventoParo.asignaciones),
            selectinload(RegistroTurno.turno),
        )
        .execution_options(populate_existing=True)
    )
    if registro is None:
        raise LookupError(registro_id)
    return registro


@dataclass
class FilaParo:
    id: int
    modo: str
    inicio: str
    fin: str
    minutos: int
    causa_id: int
    causa: str
    area: str
    subarea: str | None
    categoria: str
    observaciones: str
    por_asignar: int


@dataclass
class ResumenParos:
    filas: list[FilaParo] = field(default_factory=list)
    por_categoria: dict[str, int] = field(default_factory=lambda: {k: 0 for k in CATEGORIA_TEXTO})
    total: int = 0
    acumulados: int = 0
    por_asignar: int = 0
    minutos_turno: int = 0
    ventana: str = ""


def resumen(registro: RegistroTurno) -> ResumenParos:
    """Paros del turno; cada uno cuenta con la categoría de su área vigente en la fecha del turno."""
    cats = categorias_vigentes(object_session(registro), registro.fecha_produccion)
    v_ini, v_fin = ventana(registro)
    r = ResumenParos(minutos_turno=int((v_fin - v_ini).total_seconds() // 60), ventana=f"{_fmt(v_ini)}–{_fmt(v_fin)}")
    orden = lambda e: (e.modo != "con_hora", e.inicio or datetime.max, e.id)
    for e in sorted(registro.paros, key=orden):
        asignado = sum(a.minutos for a in e.asignaciones)
        por_asignar = e.minutos - asignado if e.modo == "acumulado" else 0
        r.filas.append(FilaParo(
            id=e.id, modo=e.modo, inicio=_fmt(e.inicio) if e.inicio else "", fin=_fmt(e.fin) if e.fin else "",
            minutos=e.minutos, causa_id=e.causa_id, causa=e.causa.nombre, area=e.causa.area.nombre,
            subarea=e.causa.subarea.nombre if e.causa.subarea else None, categoria=cats[e.causa.area_id],
            observaciones=e.observaciones or "", por_asignar=por_asignar,
        ))
        r.por_categoria[cats[e.causa.area_id]] += e.minutos
        r.total += e.minutos
        if e.modo == "acumulado":
            r.acumulados += e.minutos
            r.por_asignar += por_asignar
    return r


@dataclass
class GrupoCausas:
    etiqueta: str
    causas: list[tuple[int, str]]


def opciones_causas(sesion: Session) -> list[GrupoCausas]:
    """Causas activas agrupadas por área y subárea, en el orden de las columnas del reporte."""
    filas = sesion.execute(
        select(CausaParo.id, CausaParo.nombre, AreaParo.nombre, SubareaParo.nombre)
        .join(AreaParo, CausaParo.area_id == AreaParo.id)
        .outerjoin(SubareaParo, CausaParo.subarea_id == SubareaParo.id)
        .where(CausaParo.activa, AreaParo.categoria != "por_equipo")
        .order_by(AreaParo.orden, CausaParo.id)
    ).all()
    grupos: list[GrupoCausas] = []
    for cid, nombre, area, subarea in filas:
        etiqueta = f"{area} · {subarea}" if subarea else area
        if not grupos or grupos[-1].etiqueta != etiqueta:
            grupos.append(GrupoCausas(etiqueta, []))
        grupos[-1].causas.append((cid, nombre))
    return grupos
