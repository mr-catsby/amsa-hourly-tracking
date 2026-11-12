"""Hora × hora: moldes por intervalo, paros repartidos por hora, acumulados
asignados por el supervisor y T. muerto x operación.

El real de cada hora son los moldes PRODUCIDOS (contador de la DISA: vaciados +
no vaciados). La DISA ocupa su ciclo en cada molde que fabrica, se vacíe o no,
así que el T. muerto x operación por hora no confunde un molde no vaciado con
un paro sin registrar. La pérdida por moldes no vaciados es el paro por equipo
del EGP, que se calcula por turno.

Nada de lo que se muestra se guarda calculado: metas, deltas, cumplimiento y
T. muerto salen de los moldes por hora, los paros y el ritmo del turno.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from amsa_ht.db.modelos import (
    AsignacionAcumulado,
    Bitacora,
    CausaParo,
    EventoParo,
    ProduccionHora,
    RegistroTurno,
    Turno,
)
from amsa_ht.dominio import horas as dh
from amsa_ht.dominio import produccion as prod
from amsa_ht.servicios import parametros
from amsa_ht.servicios.captura import CapturaInvalida, linea_principal, ritmo_del_turno, turnos_activos
from amsa_ht.servicios.categorias import categorias_vigentes
from amsa_ht.servicios.paros import ventana


def _fmt(dt: datetime) -> str:
    return dt.strftime("%H:%M")


def clave(dt: datetime) -> str:
    """Identifica el intervalo dentro del turno por su hora de inicio (no se repite en un turno)."""
    return dt.strftime("%H%M")


def intervalos(registro: RegistroTurno) -> list[tuple[datetime, datetime]]:
    return dh.cortar(*ventana(registro))


def _editable(registro: RegistroTurno) -> None:
    if registro.estado == "cerrado":
        raise CapturaInvalida("Este turno ya está cerrado. Calidad o Admin pueden reabrirlo con motivo.")


def _intervalo(registro: RegistroTurno, texto: str | None) -> tuple[datetime, datetime]:
    for ini, fin in intervalos(registro):
        if clave(ini) == (texto or "").strip():
            return ini, fin
    raise CapturaInvalida("Elige la hora del turno.")


def _entero(texto: str | None, vacio: str, nombre: str) -> int | None:
    t = (texto or "").strip().replace(",", "")
    if not t:
        if vacio:
            raise CapturaInvalida(vacio)
        return None
    try:
        valor = float(t)
    except ValueError:
        raise CapturaInvalida(f"{nombre} deben ser un número entero.") from None
    if not valor.is_integer():
        raise CapturaInvalida(f"{nombre} deben ser un número entero, sin decimales.")
    if valor < 0:
        raise CapturaInvalida(f"{nombre} no pueden ser negativos.")
    return int(valor)


# ---------------------------------------------------------------- lectura


def cargar(sesion: Session, registro_id: int) -> RegistroTurno:
    paros = selectinload(RegistroTurno.paros)
    registro = sesion.scalar(
        select(RegistroTurno)
        .where(RegistroTurno.id == registro_id)
        .options(
            selectinload(RegistroTurno.horas),
            selectinload(RegistroTurno.produccion),
            selectinload(RegistroTurno.turno),
            selectinload(RegistroTurno.linea),
            paros.selectinload(EventoParo.causa).selectinload(CausaParo.area),
            paros.selectinload(EventoParo.causa).selectinload(CausaParo.subarea),
            paros.selectinload(EventoParo.asignaciones),
        )
        .execution_options(populate_existing=True)
    )
    if registro is None:
        raise LookupError(registro_id)
    return registro


def buscar(sesion: Session, fecha: date, turno_id: int) -> RegistroTurno | None:
    return sesion.scalar(select(RegistroTurno).where(
        RegistroTurno.fecha_produccion == fecha, RegistroTurno.turno_id == turno_id,
        RegistroTurno.linea_id == linea_principal(sesion).id))


def turnos_del_dia(sesion: Session, fecha: date) -> list[tuple[Turno, int | None]]:
    """Los turnos de esa fecha y, si ya se abrieron, su id (para las pestañas 1° · 2° · 3°)."""
    abiertos = dict(sesion.execute(
        select(RegistroTurno.turno_id, RegistroTurno.id).where(
            RegistroTurno.fecha_produccion == fecha, RegistroTurno.linea_id == linea_principal(sesion).id)
    ).all())
    return [(t, abiertos.get(t.id)) for t in turnos_activos(sesion)]


# ---------------------------------------------------------------- ritmo del turno


def fijar_ritmo(sesion: Session, registro: RegistroTurno, texto: str, usuario_id: int | None = None) -> None:
    """Ritmo al que corrió la DISA en el turno; mueve metas, ciclo y T. muerto. Queda en la bitácora."""
    _editable(registro)
    d = parametros.DEFINICIONES["ritmo_moldes_h"]
    t = (texto or "").strip()
    if not t:
        raise CapturaInvalida("Escribe el ritmo del turno en moldes por hora.")
    try:
        valor = parametros.validar("ritmo_moldes_h", float(t))
    except ValueError:  # no es número, tiene decimales o está fuera del rango de Configuración
        raise CapturaInvalida(
            f"El ritmo debe ser un número entero entre {d.minimo:g} y {d.maximo:g} moldes/h.") from None
    anterior = ritmo_del_turno(sesion, registro)
    nuevo = int(valor)
    if nuevo == anterior and registro.ritmo_moldes_h is not None:
        return
    registro.ritmo_moldes_h = nuevo
    sesion.add(Bitacora(tabla="registro_turno", registro_id=registro.id, accion="cambio",
                        antes={"ritmo_moldes_h": anterior}, despues={"ritmo_moldes_h": nuevo},
                        usuario_id=usuario_id, motivo="Ritmo del turno en Hora × hora"))
    sesion.commit()


# ---------------------------------------------------------------- moldes por hora


def guardar_moldes(sesion: Session, registro: RegistroTurno, datos: Mapping[str, str]) -> None:
    """Campos h0600, h0700…: vacío = sin captura. Se valida todo antes de guardar."""
    _editable(registro)
    ritmo_max = parametros.DEFINICIONES["ritmo_moldes_h"].maximo
    cambios = []
    for ini, fin in intervalos(registro):
        nombre = "h" + clave(ini)
        if nombre not in datos:
            continue
        rango = f"{_fmt(ini)}–{_fmt(fin)}"
        valor = _entero(datos[nombre], "", f"Los moldes de {rango}")
        tope = dh.maximo_creible(dh.minutos(ini, fin), ritmo_max)
        if valor is not None and valor > tope:
            raise CapturaInvalida(f"En {rango} capturaste {valor:,} moldes; la DISA da como máximo unos {tope} "
                                  "en ese intervalo. Revisa el número.")
        cambios.append((ini, fin, valor))

    existentes = {h.inicio: h for h in registro.horas}
    for ini, fin, valor in cambios:
        hora = existentes.get(ini)
        if valor is None:
            if hora is not None:
                registro.horas.remove(hora)
        elif hora is not None:
            hora.moldes, hora.fin = valor, fin
        else:
            registro.horas.append(ProduccionHora(inicio=ini, fin=fin, moldes=valor))
    sesion.commit()


# ---------------------------------------------------------------- acumulados por hora


def carga(registro: RegistroTurno, ini: datetime, fin: datetime) -> int:
    """Minutos de paro que ya ocupan el intervalo: paros con hora más acumulados asignados."""
    con_hora = sum(dh.traslape(e.inicio, e.fin, ini, fin) for e in registro.paros if e.modo == "con_hora")
    asignados = sum(a.minutos for e in registro.paros for a in e.asignaciones if a.intervalo_inicio == ini)
    return con_hora + asignados


def asignar(sesion: Session, registro: RegistroTurno, datos: Mapping[str, str]) -> AsignacionAcumulado:
    _editable(registro)
    try:
        evento_id = int(datos.get("evento_id", ""))
    except ValueError:
        evento_id = None
    evento = next((e for e in registro.paros if e.id == evento_id and e.modo == "acumulado"), None)
    if evento is None:
        raise CapturaInvalida("Elige el paro acumulado.")
    ini, fin = _intervalo(registro, datos.get("hora"))
    minutos = _entero(datos.get("minutos"), "Escribe los minutos a asignar.", "Los minutos")
    if minutos == 0:
        raise CapturaInvalida("Los minutos deben ser mayores que cero.")

    por_asignar = evento.minutos - sum(a.minutos for a in evento.asignaciones)
    if por_asignar <= 0:
        raise CapturaInvalida(f"El acumulado de {evento.causa.nombre} ya está asignado completo.")
    if minutos > por_asignar:
        raise CapturaInvalida(f"Solo quedan {por_asignar} min por asignar de {evento.causa.nombre}.")
    libres = dh.minutos(ini, fin) - carga(registro, ini, fin)
    if minutos > libres:
        raise CapturaInvalida(f"En {_fmt(ini)}–{_fmt(fin)} solo quedan {libres} min sin paro.")

    asignacion = next((a for a in evento.asignaciones if a.intervalo_inicio == ini), None)
    if asignacion is not None:
        asignacion.minutos += minutos
    else:
        asignacion = AsignacionAcumulado(intervalo_inicio=ini, minutos=minutos)
        evento.asignaciones.append(asignacion)
    sesion.commit()
    return asignacion


def devolver(sesion: Session, registro: RegistroTurno, asignacion_id: int) -> None:
    """Regresa los minutos de esa hora a 'por asignar'."""
    _editable(registro)
    for e in registro.paros:
        for a in e.asignaciones:
            if a.id == asignacion_id:
                e.asignaciones.remove(a)
                sesion.commit()
                return
    raise LookupError(asignacion_id)


# ---------------------------------------------------------------- tablero para la pantalla


@dataclass
class ParoEnHora:
    evento_id: int
    modo: str
    rango: str
    tramo: str | None  # el pedazo que cae en esta hora, si el paro sigue en otra
    minutos: int
    causa: str
    area: str
    categoria: str
    observaciones: str
    asignacion_id: int | None = None


@dataclass
class FilaHora:
    clave: str
    rango: str
    minutos: int
    meta: int
    moldes: int | None
    delta: int | None
    acum_real: int | None
    acum_meta: int
    no_planificado: int  # paros que no son planificados (el paro por equipo no se captura por hora)
    planificado: int
    libres: int
    t_muerto: int | None
    revisar: str | None  # "falta": paro sin registrar · "sobra": más moldes o más paro de lo que da el ritmo
    cumplimiento: float | None
    estado: str | None
    paros: list[ParoEnHora] = field(default_factory=list)


@dataclass
class Acumulado:
    evento_id: int
    causa: str
    area: str
    categoria: str
    observaciones: str
    minutos: int
    asignado: int
    por_asignar: int
    asignaciones: list[tuple[int, str, int]] = field(default_factory=list)  # (id, rango, minutos)


@dataclass
class Tablero:
    ventana: str
    ritmo: int
    ritmo_config: int
    ciclo_s: float
    tolerancia: int
    filas: list[FilaHora] = field(default_factory=list)
    acumulados: list[Acumulado] = field(default_factory=list)
    meta_turno: int = 0
    meta_capturada: int = 0
    moldes: int = 0
    horas_capturadas: int = 0
    cumplimiento: float | None = None
    estado: str | None = None
    no_planificado: int = 0
    planificado: int = 0
    por_asignar: int = 0
    por_asignar_np: int = 0
    por_asignar_p: int = 0
    t_muerto: int | None = None
    horas_revisar: int = 0
    producidos_captura: int = 0  # vaciados + no vaciados de Captura
    peor_hora: FilaHora | None = None

    @property
    def cuadra(self) -> bool | None:
        """¿La suma por hora coincide con los producidos de Captura? None si falta una de las dos."""
        if not self.horas_capturadas or not self.producidos_captura:
            return None
        return self.moldes == self.producidos_captura


def _paros_en_hora(registro: RegistroTurno, ini: datetime, fin: datetime, cats: dict[int, str]) -> list[ParoEnHora]:
    lista = []
    for e in sorted(registro.paros, key=lambda x: (x.modo != "con_hora", x.inicio or datetime.max, x.id)):
        comun = dict(evento_id=e.id, causa=e.causa.nombre, area=e.causa.area.nombre,
                     categoria=cats[e.causa.area_id], observaciones=e.observaciones or "")
        if e.modo == "con_hora":
            m = dh.traslape(e.inicio, e.fin, ini, fin)
            if m:
                rango = f"{_fmt(e.inicio)}–{_fmt(e.fin)}"
                tramo = None if m == e.minutos else f"{_fmt(max(e.inicio, ini))}–{_fmt(min(e.fin, fin))}"
                lista.append(ParoEnHora(modo="con_hora", rango=rango, tramo=tramo, minutos=m, **comun))
        else:
            for a in e.asignaciones:
                if a.intervalo_inicio == ini:
                    lista.append(ParoEnHora(modo="acumulado", rango="acumulado", tramo=None, minutos=a.minutos,
                                            asignacion_id=a.id, **comun))
    return lista


def tablero(sesion: Session, registro: RegistroTurno) -> Tablero:
    p = parametros.vigentes(sesion, registro.fecha_produccion)
    ritmo = ritmo_del_turno(sesion, registro)
    v_ini, v_fin = ventana(registro)
    t = Tablero(ventana=f"{_fmt(v_ini)}–{_fmt(v_fin)}", ritmo=ritmo, ritmo_config=int(p["ritmo_moldes_h"]),
                ciclo_s=parametros.tiempo_ciclo_s(ritmo), tolerancia=int(p["tolerancia_t_muerto_min"]))
    moldes_por_hora = {h.inicio: h.moldes for h in registro.horas}
    cats = categorias_vigentes(sesion, registro.fecha_produccion)

    acum_real = acum_meta = 0
    for ini, fin in intervalos(registro):
        mins = dh.minutos(ini, fin)
        meta = dh.meta(ritmo, mins)
        moldes = moldes_por_hora.get(ini)
        paros = _paros_en_hora(registro, ini, fin, cats)
        np_ = sum(x.minutos for x in paros if x.categoria != "planificado")
        pl = sum(x.minutos for x in paros if x.categoria == "planificado")
        acum_meta += meta
        t_muerto = revisar = cumpl = None
        if moldes is not None:
            acum_real += moldes
            t.moldes += moldes
            t.meta_capturada += meta
            t.horas_capturadas += 1
            t_muerto = dh.t_muerto_operacion(mins, np_ + pl, moldes, ritmo)
            revisar = "falta" if t_muerto >= t.tolerancia else "sobra" if t_muerto <= -t.tolerancia else None
            cumpl = prod.cumplimiento(moldes, meta)
        t.filas.append(FilaHora(
            clave=clave(ini), rango=f"{_fmt(ini)}–{_fmt(fin)}", minutos=mins, meta=meta, moldes=moldes,
            delta=None if moldes is None else moldes - meta, acum_real=None if moldes is None else acum_real,
            acum_meta=acum_meta, no_planificado=np_, planificado=pl, libres=mins - np_ - pl, t_muerto=t_muerto,
            revisar=revisar, cumplimiento=cumpl,
            estado=prod.estado_semaforo(cumpl, p["obj_cumplimiento"], p["banda_ambar_pts"]), paros=paros,
        ))
        t.meta_turno += meta
        t.no_planificado += np_
        t.planificado += pl

    fin_de = dict(intervalos(registro))
    for e in sorted((e for e in registro.paros if e.modo == "acumulado"), key=lambda x: x.id):
        asignado = sum(a.minutos for a in e.asignaciones)
        a = Acumulado(evento_id=e.id, causa=e.causa.nombre, area=e.causa.area.nombre,
                      categoria=cats[e.causa.area_id], observaciones=e.observaciones or "",
                      minutos=e.minutos, asignado=asignado, por_asignar=e.minutos - asignado)
        for x in sorted(e.asignaciones, key=lambda x: x.intervalo_inicio):
            fin = fin_de.get(x.intervalo_inicio, x.intervalo_inicio)
            a.asignaciones.append((x.id, f"{_fmt(x.intervalo_inicio)}–{_fmt(fin)}", x.minutos))
        t.acumulados.append(a)
        t.por_asignar += a.por_asignar
        if a.categoria == "planificado":
            t.por_asignar_p += a.por_asignar
        else:
            t.por_asignar_np += a.por_asignar
    # Los acumulados sin asignar entran al total del turno aunque todavía no tengan hora.
    t.no_planificado += t.por_asignar_np
    t.planificado += t.por_asignar_p

    capturadas = [f for f in t.filas if f.t_muerto is not None]
    if capturadas:
        t.t_muerto = sum(f.t_muerto for f in capturadas)
        t.horas_revisar = sum(1 for f in capturadas if f.revisar)
        t.cumplimiento = prod.cumplimiento(t.moldes, t.meta_capturada)
        t.estado = prod.estado_semaforo(t.cumplimiento, p["obj_cumplimiento"], p["banda_ambar_pts"])
    t.peor_hora = max((f for f in t.filas if f.no_planificado), key=lambda f: f.no_planificado, default=None)
    t.producidos_captura = sum(prod.producidos(x.moldes_vaciados, x.moldes_no_vaciados) for x in registro.produccion)
    return t
