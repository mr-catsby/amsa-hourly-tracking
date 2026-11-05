"""Carga del REPORTE-PRODUCCION desde Configuración, en dos pasos.

1. Subir el archivo: se guarda en la carpeta de datos (cargas/) y se muestra qué
   cambiaría sin tocar la base: encabezados de paro nuevos, números de parte
   nuevos y cambios en los existentes.
2. Aplicar: para cada encabezado nuevo, crear una causa o vincularlo a una que ya
   existe (p. ej. si en el Excel corrigieron la ortografía de una columna).

Los archivos subidos se borran al aplicar, y los que quedan sin aplicar, al día siguiente.
"""

from __future__ import annotations

import difflib
import re
import secrets
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from amsa_ht.db.modelos import CausaParo, EncabezadoExcel, NumeroParte
from amsa_ht.servicios import catalogos as cat
from amsa_ht.servicios.captura import CapturaInvalida

CARPETA = "cargas"
MAX_BYTES = 20 * 1024 * 1024
VIGENCIA_S = 24 * 60 * 60
_TOKEN = re.compile(r"^[0-9a-f]{16}$")
EXTENSIONES = (".xlsx", ".xlsm")


class CargaInvalida(CapturaInvalida):
    pass


# ---------------------------------------------------------------- archivo


def _carpeta(dir_datos: Path) -> Path:
    c = dir_datos / CARPETA
    c.mkdir(exist_ok=True)
    return c


def guardar_archivo(dir_datos: Path, nombre: str, contenido: bytes) -> str:
    if not (nombre or "").lower().endswith(EXTENSIONES):
        raise CargaInvalida("Sube el reporte en Excel (.xlsx).")
    if not contenido:
        raise CargaInvalida("El archivo está vacío.")
    if len(contenido) > MAX_BYTES:
        raise CargaInvalida("El archivo pesa más de 20 MB; ¿es el REPORTE-PRODUCCION?")
    carpeta = _carpeta(dir_datos)
    limite = time.time() - VIGENCIA_S
    for viejo in carpeta.glob("*.xlsx"):
        if viejo.stat().st_mtime < limite:
            viejo.unlink(missing_ok=True)
    token = secrets.token_hex(8)
    (carpeta / f"{token}.xlsx").write_bytes(contenido)
    return token


def ruta(dir_datos: Path, token: str) -> Path:
    archivo = _carpeta(dir_datos) / f"{token}.xlsx"
    if not _TOKEN.match(token or "") or not archivo.exists():
        raise CargaInvalida("Esa carga ya no está disponible; sube el reporte otra vez.")
    return archivo


def leer(dir_datos: Path, token: str, hoja: str | None = None) -> cat.Lectura:
    try:
        return cat.leer_reporte(ruta(dir_datos, token), (hoja or "").strip() or None)
    except cat.ReporteInvalido as e:
        raise CargaInvalida(str(e)) from None
    except CargaInvalida:
        raise
    except Exception:  # archivo dañado o que no es Excel
        raise CargaInvalida("No pude abrir el archivo como Excel. ¿Es el REPORTE-PRODUCCION-DISA-FUSION?") from None


def descartar(dir_datos: Path, token: str) -> None:
    try:
        ruta(dir_datos, token).unlink(missing_ok=True)
    except CargaInvalida:
        pass


# ---------------------------------------------------------------- vista previa


@dataclass
class EncabezadoNuevo:
    indice: int
    clave: str
    original: str
    area: str
    subarea: str | None
    nombre: str
    sugerida_id: int | None
    sugerencia: str = ""  # "mismo nombre" (se propone vincular) o "parecido" (solo se señala)
    sugerida_nombre: str = ""


@dataclass
class CambioParte:
    codigo: str
    modelo: str
    cambios: list[tuple[str, object, object]]  # (campo, antes, después)


@dataclass
class Vista:
    hoja: str
    encabezados_nuevos: list[EncabezadoNuevo] = field(default_factory=list)
    encabezados_conocidos: int = 0
    partes_nuevas: list[cat.ParteLeida] = field(default_factory=list)
    partes_cambiadas: list[CambioParte] = field(default_factory=list)
    partes_sin_cambio: int = 0
    omitidas: list[tuple[int, str]] = field(default_factory=list)

    @property
    def sin_cambios(self) -> bool:
        return not (self.encabezados_nuevos or self.partes_nuevas or self.partes_cambiadas)


def previsualizar(sesion: Session, lectura: cat.Lectura) -> Vista:
    """Lo que haría la carga, sin escribir nada."""
    v = Vista(hoja=lectura.hoja, omitidas=list(lectura.omitidas))
    claves = set(sesion.scalars(select(EncabezadoExcel.clave)))
    vistas: set[str] = set()
    for leida in lectura.causas:
        clave = cat.clave_excel(leida.area, leida.subarea, leida.causa)
        if clave in claves:
            v.encabezados_conocidos += 1
            continue
        if clave in vistas:
            continue
        vistas.add(clave)
        area, _ = cat.AREAS.get(leida.area.upper(), (cat.formatear(leida.area), "no_planificado"))
        subarea = cat.SUBAREAS.get(leida.subarea.upper(), cat.formatear(leida.subarea)) if leida.subarea else None
        nombre = cat.formatear(leida.causa)
        sugerida, tipo = sugerencia(sesion, area, nombre)
        v.encabezados_nuevos.append(EncabezadoNuevo(len(v.encabezados_nuevos), clave, leida.causa, area, subarea,
                                                    nombre, sugerida, tipo,
                                                    sesion.get(CausaParo, sugerida).nombre if sugerida else ""))

    existentes = {p.codigo: p for p in sesion.scalars(select(NumeroParte))}
    for leida in lectura.partes:
        p = existentes.get(leida.codigo)
        if p is None:
            v.partes_nuevas.append(leida)
            continue
        nuevos = {"modelo": leida.modelo, **leida.valores}
        nuevos["impresiones"] = nuevos["impresiones"] or 0
        cambios = [(k, getattr(p, k), n) for k, n in nuevos.items() if not cat.igual(getattr(p, k), n)]
        if cambios:
            v.partes_cambiadas.append(CambioParte(p.codigo, p.modelo, cambios))
        else:
            v.partes_sin_cambio += 1
    return v


_SIN_PESO = {"de", "del", "la", "las", "el", "los", "x", "y", "en", "por", "a", "con", "al"}


def _normal(texto: str) -> str:
    """'Grúa de hornos' → 'grua hornos': sin acentos, signos ni palabras de enlace."""
    t = unicodedata.normalize("NFKD", texto.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(p for p in re.findall(r"[a-z0-9]+", t) if p not in _SIN_PESO)


def sugerencia(sesion: Session, area: str, nombre: str) -> tuple[int | None, str]:
    """Causa activa a la que probablemente corresponde un encabezado nuevo.

    "mismo nombre": igual sin acentos ni palabras de enlace (se propone vincular).
    "parecido": muy similar en la misma área (se señala, pero se propone crear).
    """
    activas = sesion.scalars(select(CausaParo).where(CausaParo.activa)).all()
    buscado = _normal(nombre)
    iguales = sorted((c for c in activas if _normal(c.nombre) == buscado), key=lambda c: c.area.nombre != area)
    if iguales:
        return iguales[0].id, "mismo nombre"
    parecidas = sorted(((difflib.SequenceMatcher(None, buscado, _normal(c.nombre)).ratio(), c.id)
                        for c in activas if c.area.nombre == area), reverse=True)
    if parecidas and parecidas[0][0] >= 0.85:
        return parecidas[0][1], "parecido"
    return None, ""


# ---------------------------------------------------------------- aplicar


def aplicar(sesion: Session, lectura: cat.Lectura, form: Mapping[str, str], usuario_id: int | None) -> cat.Resultado:
    """form["d<indice>"] = "crear" o el id de la causa a la que se vincula ese encabezado;
    form["p_<código>"] = "si" para aplicar los cambios del Excel a ese número de parte (sin marcar, se respeta lo de la app)."""
    vista = previsualizar(sesion, lectura)
    decisiones: dict[str, int | None] = {}
    for e in vista.encabezados_nuevos:
        eleccion = (form.get(f"d{e.indice}") or "crear").strip()
        if eleccion == "crear":
            decisiones[e.clave] = None
            continue
        try:
            causa = sesion.get(CausaParo, int(eleccion))
        except ValueError:
            causa = None
        if causa is None:
            raise CargaInvalida(f"Elige qué hacer con el encabezado «{e.original}».")
        decisiones[e.clave] = causa.id
    respetar = {c.codigo for c in vista.partes_cambiadas if form.get(f"p_{c.codigo}") != "si"}
    return cat.guardar(sesion, lectura, usuario_id, decisiones=decisiones, respetar_partes=respetar)
