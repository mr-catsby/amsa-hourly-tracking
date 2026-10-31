"""Cierre del turno, reapertura y corrección de moldes programados.

- Cerrar: cualquier rol que captura. Antes se revisa el turno: lo que impide
  cerrar (pendientes) y lo que solo avisa (se cierra confirmando). Cerrado, nadie
  lo edita; la bitácora guarda quién, cuándo y los totales al cierre.
- Reabrir: solo Calidad o Admin, con motivo.
- Programados: el supervisor los captura una vez; después solo Calidad o Admin
  los corrigen, con motivo, aunque el turno esté cerrado. Cumplimiento y demás
  indicadores se recalculan solos porque nunca se guardan.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from amsa_ht.db.modelos import Bitacora, RegistroTurno, Usuario
from amsa_ht.servicios import captura as cap
from amsa_ht.servicios import horas, paros
from amsa_ht.servicios.captura import CapturaInvalida
from amsa_ht.servicios.usuarios import UsuarioActual

MAX_MOTIVO = 300


def _ahora() -> datetime:
    return datetime.now().replace(microsecond=0)


def _motivo(texto: str | None) -> str:
    t = " ".join((texto or "").split())
    if len(t) < 5:
        raise CapturaInvalida("Escribe el motivo (al menos 5 caracteres): queda en la bitácora.")
    if len(t) > MAX_MOTIVO:
        raise CapturaInvalida(f"El motivo admite hasta {MAX_MOTIVO} caracteres.")
    return t


# ---------------------------------------------------------------- revisión antes de cerrar


@dataclass
class Revision:
    pendientes: list[str] = field(default_factory=list)  # impiden cerrar
    avisos: list[str] = field(default_factory=list)      # se cierra confirmando

    @property
    def puede_cerrar(self) -> bool:
        return not self.pendientes


def revisar(sesion: Session, registro_id: int) -> Revision:
    rev = Revision()
    registro = cap.obtener(sesion, registro_id)
    res = cap.resumen(sesion, registro)
    t = horas.tablero(sesion, horas.cargar(sesion, registro_id))
    if registro.opero:
        if not res.filas:
            rev.pendientes.append("Captura la producción por número de parte.")
        sin_programados = [f.codigo for f in res.filas if f.programados is None]
        if sin_programados:
            rev.pendientes.append(f"Faltan moldes programados en {', '.join(sin_programados)}.")
    if t.por_asignar:
        rev.pendientes.append(f"Asigna a una hora los {t.por_asignar} min de paros acumulados (Hora × hora).")
    if registro.opero:
        faltan = len(t.filas) - t.horas_capturadas
        if faltan == len(t.filas):
            rev.avisos.append("No se capturó el Hora × hora.")
        elif faltan:
            rev.avisos.append(f"Faltan moldes en {faltan} {'hora' if faltan == 1 else 'horas'} del Hora × hora.")
        if t.cuadra is False:
            rev.avisos.append(f"La suma por hora ({t.moldes:,}) no coincide con los producidos de Captura "
                              f"({t.producidos_captura:,}).")
        if t.horas_revisar:
            rev.avisos.append(f"{t.horas_revisar} {'hora' if t.horas_revisar == 1 else 'horas'} con T. muerto "
                              "x operación por revisar.")
    return rev


# ---------------------------------------------------------------- cerrar y reabrir


def cerrar(sesion: Session, registro_id: int, usuario_id: int | None, confirmar: bool = False) -> RegistroTurno:
    registro = cap.obtener(sesion, registro_id)
    if registro.estado == "cerrado":
        raise CapturaInvalida("Este turno ya está cerrado.")
    rev = revisar(sesion, registro_id)
    if rev.pendientes:
        raise CapturaInvalida("Antes de cerrar: " + " ".join(rev.pendientes))
    if rev.avisos and not confirmar:
        raise CapturaInvalida("Revisa los avisos y marca «Cierro el turno con estos avisos».")
    res = cap.resumen(sesion, registro)
    rp = paros.resumen(paros.cargar(sesion, registro_id))
    registro = cap.obtener(sesion, registro_id)
    registro.estado, registro.cerrado_por_id, registro.cerrado_en = "cerrado", usuario_id, _ahora()
    sesion.add(Bitacora(
        tabla="registro_turno", registro_id=registro.id, accion="cambio", antes={"estado": "borrador"},
        despues={"estado": "cerrado", "programados": res.programados, "vaciados": res.vaciados,
                 "no_vaciados": res.no_vaciados, "paros_min": rp.total, "avisos": rev.avisos},
        usuario_id=usuario_id, motivo="Cierre de turno"))
    sesion.commit()
    return registro


def reabrir(sesion: Session, registro_id: int, usuario: UsuarioActual, motivo: str) -> RegistroTurno:
    if not usuario.puede("reabrir_turno"):
        raise CapturaInvalida("Solo Calidad o Admin reabren un turno cerrado.")
    registro = cap.obtener(sesion, registro_id)
    if registro.estado != "cerrado":
        raise CapturaInvalida("El turno no está cerrado.")
    motivo = _motivo(motivo)
    antes = {"estado": "cerrado", "cerrado_por_id": registro.cerrado_por_id,
             "cerrado_en": registro.cerrado_en.isoformat(sep=" ") if registro.cerrado_en else None}
    registro.estado, registro.cerrado_por_id, registro.cerrado_en = "borrador", None, None
    sesion.add(Bitacora(tabla="registro_turno", registro_id=registro.id, accion="cambio", antes=antes,
                        despues={"estado": "borrador"}, usuario_id=usuario.id, motivo=motivo))
    sesion.commit()
    return registro


# ---------------------------------------------------------------- corrección de programados


def corregir_programados(sesion: Session, registro_id: int, produccion_id: int, valor: str, motivo: str,
                         usuario: UsuarioActual) -> None:
    if not usuario.puede("corregir_programados"):
        raise CapturaInvalida("Solo Calidad o Admin corrigen moldes programados.")
    registro = cap.obtener(sesion, registro_id)
    fila = next((p for p in registro.produccion if p.id == produccion_id), None)
    if fila is None:
        raise LookupError(produccion_id)
    nuevo = cap._entero(valor, "Programados", True)
    motivo = _motivo(motivo)
    if nuevo == fila.moldes_programados:
        raise CapturaInvalida(f"Los programados de {fila.numero_parte.codigo} ya son {nuevo:,}: no hay nada que corregir.")
    comun = {"numero_parte": fila.numero_parte.codigo, "registro_turno_id": registro.id}
    sesion.add(Bitacora(tabla="produccion_parte", registro_id=fila.id, accion="cambio",
                        antes={"moldes_programados": fila.moldes_programados, **comun},
                        despues={"moldes_programados": nuevo, **comun}, usuario_id=usuario.id, motivo=motivo))
    fila.moldes_programados = nuevo
    sesion.commit()


# ---------------------------------------------------------------- historial del turno


@dataclass
class Movimiento:
    fecha: datetime
    quien: str
    que: str
    motivo: str


def _describir(b: Bitacora) -> str:
    antes, despues = b.antes or {}, b.despues or {}
    if b.tabla == "produccion_parte":
        return (f"Programados de {despues.get('numero_parte')}: {antes.get('moldes_programados')} → "
                f"{despues.get('moldes_programados')}")
    if "ritmo_moldes_h" in despues:
        return f"Ritmo del turno: {antes.get('ritmo_moldes_h')} → {despues['ritmo_moldes_h']} moldes/h"
    if despues.get("estado") == "cerrado":
        return f"Cerró el turno · {despues.get('vaciados', 0):,} vaciados, {despues.get('paros_min', 0):,} min de paro"
    if despues.get("estado") == "borrador":
        return "Reabrió el turno"
    return "Cambio"


def historial(sesion: Session, registro: RegistroTurno) -> list[Movimiento]:
    """Cierres, reaperturas, cambios de ritmo y correcciones de programados de este turno, lo más nuevo primero."""
    ids_filas = [p.id for p in registro.produccion]
    condicion = and_(Bitacora.tabla == "registro_turno", Bitacora.registro_id == registro.id)
    if ids_filas:
        condicion = or_(condicion, and_(Bitacora.tabla == "produccion_parte", Bitacora.registro_id.in_(ids_filas)))
    filas = sesion.execute(
        select(Bitacora, Usuario.nombre).outerjoin(Usuario, Bitacora.usuario_id == Usuario.id)
        .where(condicion).order_by(Bitacora.id.desc())
    ).all()
    return [Movimiento(b.fecha, nombre or "—", _describir(b), b.motivo or "") for b, nombre in filas]
