"""Captura del turno, parte 1: abrir el turno y registrar moldes por número de parte.

Los errores se lanzan como CapturaInvalida con un mensaje que dice cómo corregir;
la pantalla lo muestra tal cual.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Mapping

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from amsa_ht.db.modelos import Linea, NumeroParte, ProduccionParte, RegistroTurno, Turno
from amsa_ht.dominio import horas as dh
from amsa_ht.dominio import produccion as prod
from amsa_ht.servicios import parametros


class CapturaInvalida(ValueError):
    pass


# ---------------------------------------------------------------- turno


def turnos_activos(sesion: Session) -> list[Turno]:
    return list(sesion.scalars(select(Turno).where(Turno.activo).order_by(Turno.orden)))


def turno_sugerido(sesion: Session, ahora: datetime) -> tuple[date, Turno]:
    """Fecha de producción y turno en curso. El 3° pertenece al día en que empieza."""
    turnos = turnos_activos(sesion)
    hora = ahora.time()
    for t in turnos:
        if t.hora_inicio < t.hora_fin:
            if t.hora_inicio <= hora < t.hora_fin:
                return ahora.date(), t
        else:  # cruza la medianoche
            if hora >= t.hora_inicio:
                return ahora.date(), t
            if hora < t.hora_fin:
                return ahora.date() - timedelta(days=1), t
    return ahora.date(), turnos[0]


def linea_principal(sesion: Session) -> Linea:
    linea = sesion.scalar(select(Linea).where(Linea.activa).order_by(Linea.id))
    if linea is None:
        raise CapturaInvalida("No hay una línea activa configurada.")
    return linea


def _fecha(texto: str) -> date:
    try:
        return date.fromisoformat((texto or "").strip())
    except ValueError:
        raise CapturaInvalida("Escribe la fecha de producción.") from None


def abrir_turno(sesion: Session, fecha_txt: str, turno_id_txt: str, team_leader: str = "",
                hoy: date | None = None, usuario_id: int | None = None) -> RegistroTurno:
    """Abre el turno si no existe; si ya existe, lo regresa (y actualiza el team leader si se escribió)."""
    fecha = _fecha(fecha_txt)
    hoy = hoy or date.today()
    if fecha > hoy:
        raise CapturaInvalida("No se puede capturar un turno con fecha futura.")
    try:
        turno = sesion.get(Turno, int(turno_id_txt))
    except (TypeError, ValueError):
        turno = None
    if turno is None or not turno.activo:
        raise CapturaInvalida("Elige el turno.")
    linea = linea_principal(sesion)
    tl = (team_leader or "").strip() or None

    registro = sesion.scalar(
        select(RegistroTurno).where(
            RegistroTurno.fecha_produccion == fecha,
            RegistroTurno.turno_id == turno.id,
            RegistroTurno.linea_id == linea.id,
        )
    )
    if registro is None:
        registro = RegistroTurno(fecha_produccion=fecha, turno_id=turno.id, linea_id=linea.id,
                                 team_leader=tl, horas_disponibles=turno.horas_disponibles, creado_por_id=usuario_id)
        sesion.add(registro)
    elif tl and registro.estado == "borrador":
        registro.team_leader = tl
    sesion.commit()
    return registro


def obtener(sesion: Session, registro_id: int) -> RegistroTurno:
    registro = sesion.scalar(
        select(RegistroTurno)
        .where(RegistroTurno.id == registro_id)
        .options(selectinload(RegistroTurno.produccion).selectinload(ProduccionParte.numero_parte),
                 selectinload(RegistroTurno.turno), selectinload(RegistroTurno.linea))
        .execution_options(populate_existing=True)
    )
    if registro is None:
        raise LookupError(registro_id)
    return registro


def _editable(registro: RegistroTurno) -> None:
    if registro.estado == "cerrado":
        raise CapturaInvalida("Este turno ya está cerrado. Calidad o Admin pueden reabrirlo con motivo.")


def actualizar_datos(sesion: Session, registro: RegistroTurno, team_leader: str, opero: bool) -> None:
    _editable(registro)
    registro.team_leader = (team_leader or "").strip() or None
    registro.opero = opero
    sesion.commit()


def recientes(sesion: Session, limite: int = 12) -> list[tuple[RegistroTurno, int]]:
    filas = sesion.execute(
        select(RegistroTurno, func.coalesce(func.sum(ProduccionParte.moldes_vaciados), 0))
        .outerjoin(ProduccionParte)
        .join(Turno)
        .options(selectinload(RegistroTurno.turno))
        .group_by(RegistroTurno.id)
        .order_by(RegistroTurno.fecha_produccion.desc(), Turno.orden.desc())
        .limit(limite)
    ).all()
    return [(r, int(v)) for r, v in filas]


# ---------------------------------------------------------------- producción por número de parte

CAMPOS = {
    "moldes_programados": ("Programados", False),
    "moldes_vaciados": ("Vaciados", True),
    "moldes_no_vaciados": ("No vaciados", False),
    "desecho_corazon": ("Desecho corazón", False),
}


def _entero(texto: str | None, nombre: str, requerido: bool) -> int | None:
    t = (texto or "").strip().replace(",", "")
    if not t:
        if requerido:
            raise CapturaInvalida(f"Escribe los moldes {nombre.lower()}.")
        return None
    try:
        valor = float(t)
    except ValueError:
        raise CapturaInvalida(f"«{nombre}» debe ser un número.") from None
    if not valor.is_integer():
        raise CapturaInvalida(f"«{nombre}» debe ser un número entero, sin decimales.")
    if valor < 0:
        raise CapturaInvalida(f"«{nombre}» no puede ser negativo.")
    return int(valor)


def _cantidades(datos: Mapping[str, str]) -> dict[str, int | None]:
    valores = {campo: _entero(datos.get(campo), nombre, req) for campo, (nombre, req) in CAMPOS.items()}
    valores["moldes_no_vaciados"] = valores["moldes_no_vaciados"] or 0
    valores["desecho_corazon"] = valores["desecho_corazon"] or 0
    return valores


def _parte_por_codigo(sesion: Session, texto: str) -> NumeroParte:
    codigo = (texto or "").split("—")[0].strip()
    if not codigo:
        raise CapturaInvalida("Elige el número de parte.")
    parte = sesion.scalar(select(NumeroParte).where(NumeroParte.codigo == codigo))
    if parte is None or not parte.activo:
        raise CapturaInvalida(f"No existe el número de parte «{codigo}». Revisa el código o agrégalo al catálogo.")
    return parte


def agregar_parte(sesion: Session, registro: RegistroTurno, datos: Mapping[str, str]) -> ProduccionParte:
    _editable(registro)
    parte = _parte_por_codigo(sesion, datos.get("codigo", ""))
    if any(p.numero_parte_id == parte.id for p in registro.produccion):
        raise CapturaInvalida(f"El número de parte {parte.codigo} ya está en este turno: corrige su fila.")
    fila = ProduccionParte(numero_parte=parte, **_cantidades(datos))
    registro.produccion.append(fila)
    sesion.commit()
    return fila


def _fila(registro: RegistroTurno, produccion_id: int) -> ProduccionParte:
    fila = next((p for p in registro.produccion if p.id == produccion_id), None)
    if fila is None:
        raise LookupError(produccion_id)
    return fila


def actualizar_parte(sesion: Session, registro: RegistroTurno, produccion_id: int,
                     datos: Mapping[str, str]) -> ProduccionParte:
    _editable(registro)
    fila = _fila(registro, produccion_id)
    valores = _cantidades(datos)
    if fila.moldes_programados is not None:
        # Ya capturados: solo Calidad o Admin los corrigen, con motivo (servicios/cierre.py).
        if "moldes_programados" in datos and valores["moldes_programados"] != fila.moldes_programados:
            raise CapturaInvalida(f"Los programados de {fila.numero_parte.codigo} ya se capturaron: solo Calidad "
                                  "o Admin los corrigen, con motivo, en «Correcciones».")
        valores["moldes_programados"] = fila.moldes_programados
    for campo, valor in valores.items():
        setattr(fila, campo, valor)
    sesion.commit()
    return fila


def borrar_parte(sesion: Session, registro: RegistroTurno, produccion_id: int) -> None:
    _editable(registro)
    fila = _fila(registro, produccion_id)
    registro.produccion.remove(fila)
    sesion.commit()


# ---------------------------------------------------------------- resumen para la pantalla


@dataclass
class FilaResumen:
    id: int
    codigo: str
    modelo: str
    impresiones: int
    programados: int | None
    vaciados: int
    no_vaciados: int
    desecho: int
    producidos: int
    piezas: int
    eficiencia: float | None


@dataclass
class Resumen:
    filas: list[FilaResumen] = field(default_factory=list)
    programados: int = 0
    vaciados: int = 0
    no_vaciados: int = 0
    desecho: int = 0
    producidos: int = 0
    piezas: int = 0
    eficiencia: float | None = None
    cumplimiento: float | None = None
    estado_cumplimiento: str | None = None
    objetivo_cumplimiento: float = 0
    meta_ritmo: int = 0
    ritmo: float = 0
    paro_equipo_min: int = 0  # no vaciados × ciclo: el paro por equipo se calcula, no se captura


def ritmo_del_turno(sesion: Session, registro: RegistroTurno) -> int:
    """El ritmo que el supervisor fijó en Hora × hora o, si no lo tocó, el de Configuración."""
    if registro.ritmo_moldes_h:
        return registro.ritmo_moldes_h
    return int(parametros.valor_vigente(sesion, "ritmo_moldes_h", registro.fecha_produccion))

def ritmo_maximo_del_turno(sesion: Session, registro:RegistroTurno) -> int:
    """Tope de la regla por hora: El ritmo máximo de configuración, nunca menor que el ritmo del turno."""
    maximo = int(parametros.valor_vigente(sesion, "ritmo_maximo_moldes_h", registro.fecha_produccion))
    return max(maximo, ritmo_del_turno(sesion, registro))

def resumen(sesion: Session, registro: RegistroTurno) -> Resumen:
    p = parametros.vigentes(sesion, registro.fecha_produccion)
    ritmo = ritmo_del_turno(sesion, registro)
    r = Resumen(ritmo=ritmo, objetivo_cumplimiento=p["obj_cumplimiento"],
                meta_ritmo=parametros.meta_moldes(ritmo, registro.horas_disponibles))
    for f in sorted(registro.produccion, key=lambda x: x.id):
        np_ = f.numero_parte
        r.filas.append(FilaResumen(
            id=f.id, codigo=np_.codigo, modelo=np_.modelo, impresiones=np_.impresiones,
            programados=f.moldes_programados, vaciados=f.moldes_vaciados, no_vaciados=f.moldes_no_vaciados,
            desecho=f.desecho_corazon, producidos=prod.producidos(f.moldes_vaciados, f.moldes_no_vaciados),
            piezas=prod.piezas_vaciadas(f.moldes_vaciados, np_.impresiones),
            eficiencia=prod.eficiencia_moldeo(f.moldes_vaciados, f.moldes_no_vaciados),
        ))
    for f in r.filas:
        r.programados += f.programados or 0
        r.vaciados += f.vaciados
        r.no_vaciados += f.no_vaciados
        r.desecho += f.desecho
        r.producidos += f.producidos
        r.piezas += f.piezas
    r.eficiencia = prod.eficiencia_moldeo(r.vaciados, r.no_vaciados)
    r.paro_equipo_min = dh.redondear(dh.minutos_de_moldes(r.no_vaciados, ritmo))
    r.cumplimiento = prod.cumplimiento(r.vaciados, r.programados)
    r.estado_cumplimiento = prod.estado_semaforo(r.cumplimiento, p["obj_cumplimiento"], p["banda_ambar_pts"])
    return r


def catalogo_partes(sesion: Session) -> list[NumeroParte]:
    return list(sesion.scalars(select(NumeroParte).where(NumeroParte.activo).order_by(NumeroParte.codigo)))
