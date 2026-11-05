"""Carga de catálogos desde el REPORTE-PRODUCCION-DISA-FUSION (.xlsx).

Lee una hoja de día y toma:
- el encabezado de paros (3 filas: área, subárea, causa) que empieza en la fila
  de "HORA DE PROBLEMA EN TURNO";
- la lista de pesos por número de parte que empieza en "Número de Parte".

Es idempotente: se puede correr cada mes. Crea lo que falta, no borra nada y
deja en la bitácora cada cambio a un número de parte existente. Las causas que
ya existen no se tocan, para respetar correcciones hechas en la app: se reconocen
por su encabezado de Excel (tabla encabezado_excel), aunque se hayan renombrado,
movido o fusionado en Configuración.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from amsa_ht.db.modelos import AreaParo, Bitacora, CausaParo, EncabezadoExcel, NumeroParte, SubareaParo

# ---------------------------------------------------------------- reglas del reporte

# Cómo cuenta cada área en el EGP (hoja Glosario del reporte).
AREAS = {
    "MANTENIMIENTO": ("Mantenimiento", "no_planificado"),
    "PRODUCCION": ("Producción", "no_planificado"),
    "MANUFACTURAS": ("Manufacturas", "no_planificado"),
    "CORAZONES": ("Corazones", "no_planificado"),
    "FALTA MAT. PRIMA": ("Falta de materia prima", "no_planificado"),
    "MOLDES NO VACIADOS": ("Moldes no vaciados", "por_equipo"),
    "CALIDAD": ("Calidad", "no_planificado"),
    "CAPACIDAD": ("Capacidad", "planificado"),
    "PROGRAMADO": ("Programado", "planificado"),
}

SUBAREAS = {
    "MMTO-MOLINO": "Mtto-Molino",
    "MTTO- DISA": "Mtto-DISA",
    "MTTO-DISA": "Mtto-DISA",
    "MTTO-HORNOS-FOMET-FUSION": "Mtto-Hornos-Fomet-Fusión",
    "MTTO-SERVICIOS": "Mtto-Servicios",
    "PRODUCCCION-DISA": "Producción-DISA",
    "PRODUCCION-DISA": "Producción-DISA",
    "PRODUCCION-FUSION": "Producción-Fusión",
    "MASCARA": "Máscara",
    "MODELOS": "Modelos",
    "DEFECTUOSOS": "Defectuosos",
}

# Errores de captura evidentes en los encabezados (se corrigen solo en el nombre visible).
CORRECCIONES = {
    "ELVADOR": "ELEVADOR",
    "ADICTIVOS": "ADITIVOS",
    "DEBANDAS": "DE BANDAS",
    "AJSUTE": "AJUSTE",
    "PRODUCCCION": "PRODUCCION",
    "DESMODEO": "DESMOLDEO",
    "ALEACCIONES": "ALEACIONES",
    "GUA D EMODELO": "GUIA DE MODELO",
    "MAYORA": "MAYOR A",
    "VIBRADOR -2": "VIBRADOR-2",
}

ACENTOS = {
    "PRODUCCION": "PRODUCCIÓN", "INSPECCION": "INSPECCIÓN", "MAQUINA": "MÁQUINA",
    "ANALISIS": "ANÁLISIS", "QUIMICO": "QUÍMICO", "LINEA": "LÍNEA", "MASCARA": "MÁSCARA",
    "PORTAMASCARAS": "PORTAMÁSCARAS", "PROGRAMACION": "PROGRAMACIÓN", "ALIMENTACION": "ALIMENTACIÓN",
    "CORAZON": "CORAZÓN", "PERLITICO": "PERLÍTICO", "FERRITICO": "FERRÍTICO", "TUBERIA": "TUBERÍA",
    "HUMEDA": "HÚMEDA", "CARBON": "CARBÓN", "FRIO": "FRÍO", "DIFICILES": "DIFÍCILES", "GRUA": "GRÚA",
    "INGENIERIA": "INGENIERÍA", "FUSION": "FUSIÓN", "GUIA": "GUÍA",
}

# Siglas y nombres propios que conservan su forma.
FORMA_FIJA = {
    "disa": "DISA", "pmc": "PMC", "sp/pp": "SP/PP", "dhl": "DHL", "h80": "H80", "v-3": "V-3",
    "fomet": "Fomet", "simpson": "Simpson", "aisco": "Aisco",
}

VALORES_VACIOS = {"", "NA", "N/A", "#N/A", "-", "*"}


def _limpiar(texto: Any) -> str:
    t = str(texto).replace("\n", " ")
    t = re.sub(r"\s{3,}", " / ", t)  # tres o más espacios eran un salto de línea en la celda
    return re.sub(r"\s+", " ", t).strip()


def igual(a: Any, b: Any) -> bool:
    """Igualdad que ignora el ruido de los decimales del Excel (146.35199999999998 = 146.352)."""
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
    return a == b


def clave_excel(area: str, subarea: str | None, causa: str) -> str:
    return "|".join(_limpiar(x).upper() for x in (area, subarea or "", causa))


def formatear(texto: str) -> str:
    """'ELVADOR DE ADICTIVOS' → 'Elevador de aditivos'; respeta siglas como DISA o SP/PP."""
    t = _limpiar(texto).upper()
    for mal, bien in CORRECCIONES.items():
        t = re.sub(rf"(?<![\w]){re.escape(mal)}(?![\w])", bien, t)
    for sin, con in ACENTOS.items():
        t = re.sub(rf"\b{sin}\b", con, t)
    t = t.lower()
    for minus, forma in FORMA_FIJA.items():
        t = re.sub(rf"(?<![\w]){re.escape(minus)}(?![\w])", forma, t)
    for i, c in enumerate(t):
        if c.isalpha():
            return t[:i] + c.upper() + t[i + 1:]
    return t


# ---------------------------------------------------------------- lectura del Excel


@dataclass(frozen=True)
class CausaLeida:
    area: str
    subarea: str | None
    causa: str
    columna: int


@dataclass(frozen=True)
class ParteLeida:
    fila: int
    codigo: str
    modelo: str
    valores: dict[str, Any]


@dataclass
class Lectura:
    hoja: str
    causas: list[CausaLeida] = field(default_factory=list)
    partes: list[ParteLeida] = field(default_factory=list)
    omitidas: list[tuple[int, str]] = field(default_factory=list)


class ReporteInvalido(ValueError):
    pass


CAMPOS_PARTE = [
    # (columna relativa a "Número de Parte", campo, palabra que debe tener el encabezado)
    (1, "modelo", "MODELO"),
    (2, "impresiones", "IMPRESI"),
    (3, "metal_impresion_kg", "IMPRESI"),
    (4, "metal_molde_kg", "MOLDE"),
    (5, "metal_sistema_kg", "SISTEMA"),
    (6, "inoculante_molde_g", "INOCULANTE"),
    (7, "peso_corazon_kg", "CORAZON"),
    (8, "peso_molde_kg", "MOLDE"),
    (9, "operadores", "OPERADOR"),
    (10, "costo_unitario", "COSTO"),
]
ENTEROS = {"impresiones", "operadores"}


def _hojas_de_dia(nombres: Iterable[str]) -> list[str]:
    return [n for n in nombres if n.strip().isdigit()]


def _texto(v: Any) -> str:
    return "" if v is None else _limpiar(v)


def _numero(v: Any, entero: bool) -> float | int | None:
    if v is None or (isinstance(v, str) and v.strip().upper() in VALORES_VACIOS):
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return int(round(n)) if entero else n


def _codigo(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    t = str(v).strip()
    return None if t.upper() in VALORES_VACIOS else t


def leer_reporte(ruta: Path, hoja: str | None = None) -> Lectura:
    import openpyxl

    libro = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
    try:
        if hoja is None:
            dias = _hojas_de_dia(libro.sheetnames)
            if not dias:
                raise ReporteInvalido("El archivo no tiene hojas de día (1, 2, 3…).")
            hoja = dias[0]
        if hoja not in libro.sheetnames:
            raise ReporteInvalido(f"No existe la hoja «{hoja}».")
        filas = [list(f) for f in libro[hoja].iter_rows(min_row=1, max_row=160, values_only=True)]
    finally:
        libro.close()

    lectura = Lectura(hoja=hoja)
    _leer_causas(filas, lectura)
    _leer_partes(filas, lectura)
    return lectura


def _buscar(filas: list[list[Any]], texto: str) -> tuple[int, int]:
    for r, fila in enumerate(filas):
        for c, v in enumerate(fila):
            if v is not None and _texto(v).upper() == texto:
                return r, c
    raise ReporteInvalido(f"No encontré «{texto}» en la hoja; ¿es un REPORTE-PRODUCCION-DISA-FUSION?")


def _leer_causas(filas: list[list[Any]], lectura: Lectura) -> None:
    r0, _ = _buscar(filas, "HORA DE PROBLEMA EN TURNO")
    f_area, f_sub, f_causa = (filas[r] if r < len(filas) else [] for r in (r0, r0 + 1, r0 + 2))
    ancho = max(len(f_area), len(f_sub), len(f_causa))
    celda = lambda f, c: _texto(f[c]) if c < len(f) else ""

    inicio = next((c for c in range(ancho) if celda(f_area, c).upper() == "MANTENIMIENTO"), None)
    if inicio is None:
        raise ReporteInvalido("No encontré el área MANTENIMIENTO en el encabezado de paros.")

    area = subarea = None
    for c in range(inicio, ancho):
        a, s, k = celda(f_area, c), celda(f_sub, c), celda(f_causa, c)
        if a.upper() == "OBSERVACIONES":
            break
        if a:
            area, subarea = a, None
        if not area:
            continue
        if k:  # causa en la 3a fila; la 2a, si trae algo, es la subárea
            if s:
                subarea = s
            lectura.causas.append(CausaLeida(area, subarea, k, c))
        elif s:  # el área no usa subáreas: la causa viene en la 2a fila
            lectura.causas.append(CausaLeida(area, None, s, c))
        elif a:  # área sin desglose (Moldes no vaciados): la causa es el área
            lectura.causas.append(CausaLeida(area, None, a, c))


def _leer_partes(filas: list[list[Any]], lectura: Lectura) -> None:
    r0, c0 = _buscar(filas, "NÚMERO DE PARTE")
    encabezado = filas[r0]
    for desp, campo, palabra in CAMPOS_PARTE:
        texto = _texto(encabezado[c0 + desp]).upper() if c0 + desp < len(encabezado) else ""
        if palabra not in texto.replace("Ó", "O"):
            raise ReporteInvalido(
                f"La columna de «{campo}» no está donde se esperaba (encabezado: «{texto}»)."
            )
    for r in range(r0 + 1, len(filas)):
        fila = filas[r]
        indice = fila[c0 - 1] if c0 - 1 < len(fila) else None
        if not isinstance(indice, (int, float)):
            continue  # filas de relleno o la fila "C1"
        codigo = _codigo(fila[c0] if c0 < len(fila) else None)
        modelo = _texto(fila[c0 + 1]) if c0 + 1 < len(fila) else ""
        if codigo is None:
            if modelo:
                lectura.omitidas.append((r + 1, f"«{modelo}» no tiene número de parte"))
            continue
        valores = {
            campo: _numero(fila[c0 + desp] if c0 + desp < len(fila) else None, campo in ENTEROS)
            for desp, campo, _ in CAMPOS_PARTE
            if campo != "modelo"
        }
        lectura.partes.append(ParteLeida(r + 1, codigo, modelo or codigo, valores))


# ---------------------------------------------------------------- guardado


@dataclass
class Resultado:
    hoja: str
    areas_nuevas: int = 0
    subareas_nuevas: int = 0
    causas_nuevas: int = 0
    causas_existentes: int = 0
    encabezados_vinculados: int = 0
    partes_nuevas: int = 0
    partes_actualizadas: int = 0
    partes_sin_cambio: int = 0
    partes_respetadas: int = 0  # con cambios en el Excel que se decidió no aplicar
    omitidas: list[tuple[int, str]] = field(default_factory=list)
    nombres: list[tuple[str, str]] = field(default_factory=list)  # (encabezado original, nombre visible)


def guardar(sesion: Session, lectura: Lectura, usuario_id: int | None = None,
            confirmar: bool = True, decisiones: dict[str, int | None] | None = None,
            respetar_partes: set[str] | None = None) -> Resultado:
    """Guarda la lectura. Con confirmar=False deja todo sin confirmar (para simular y deshacer).

    decisiones: para cada encabezado nuevo, el id de la causa existente a la que se vincula,
    o None para crearlo como causa nueva (lo que pasa con los que no vienen en el dict).
    Si al crear ya existe una causa con el mismo nombre en esa área y subárea, se vincula a ella.
    respetar_partes: códigos cuyos cambios en el Excel no se aplican (se conserva lo de la app).
    """
    decisiones = decisiones or {}
    respetar_partes = respetar_partes or set()
    res = Resultado(hoja=lectura.hoja, omitidas=list(lectura.omitidas))
    areas = {a.nombre: a for a in sesion.scalars(select(AreaParo))}
    subareas = {(s.area_id, s.nombre): s for s in sesion.scalars(select(SubareaParo))}
    claves = set(sesion.scalars(select(EncabezadoExcel.clave)))

    for orden, (original, (nombre, categoria)) in enumerate(AREAS.items(), start=1):
        if nombre not in areas:
            areas[nombre] = AreaParo(nombre=nombre, categoria=categoria, orden=orden)
            sesion.add(areas[nombre])
            res.areas_nuevas += 1
    sesion.flush()

    for leida in lectura.causas:
        nombre_area, categoria = AREAS.get(leida.area.upper(), (formatear(leida.area), "no_planificado"))
        area = areas.get(nombre_area)
        if area is None:
            area = areas[nombre_area] = AreaParo(nombre=nombre_area, categoria=categoria, orden=len(areas) + 1)
            sesion.add(area)
            sesion.flush()
            res.areas_nuevas += 1

        subarea = None
        if leida.subarea:
            nombre_sub = SUBAREAS.get(leida.subarea.upper(), formatear(leida.subarea))
            subarea = subareas.get((area.id, nombre_sub))
            if subarea is None:
                subarea = subareas[(area.id, nombre_sub)] = SubareaParo(area_id=area.id, nombre=nombre_sub)
                sesion.add(subarea)
                sesion.flush()
                res.subareas_nuevas += 1

        clave = clave_excel(leida.area, leida.subarea, leida.causa)
        nombre_causa = formatear(leida.causa)
        res.nombres.append((leida.causa, nombre_causa))
        if clave in claves:
            res.causas_existentes += 1
            continue
        destino = sesion.get(CausaParo, decisiones[clave]) if decisiones.get(clave) else None
        if destino is None:
            destino = sesion.scalar(select(CausaParo).where(
                CausaParo.area_id == area.id, func.lower(CausaParo.nombre) == nombre_causa.lower(),
                CausaParo.subarea_id.is_(None) if subarea is None else CausaParo.subarea_id == subarea.id))
        if destino is not None:
            sesion.add(EncabezadoExcel(clave=clave, causa_id=destino.id))
            sesion.flush()
            sesion.add(Bitacora(tabla="encabezado_excel", registro_id=destino.id, accion="alta",
                                despues={"clave": clave, "causa": destino.nombre}, usuario_id=usuario_id,
                                motivo=f"Vinculado al cargar el reporte, hoja {lectura.hoja}"))
            res.encabezados_vinculados += 1
        else:
            sesion.add(CausaParo(area_id=area.id, subarea_id=subarea.id if subarea else None,
                                 nombre=nombre_causa, encabezados=[EncabezadoExcel(clave=clave)]))
            res.causas_nuevas += 1
        sesion.flush()
        claves.add(clave)

    existentes = {p.codigo: p for p in sesion.scalars(select(NumeroParte))}
    for leida in lectura.partes:
        parte = existentes.get(leida.codigo)
        nuevos = {"modelo": leida.modelo, **leida.valores}
        nuevos["impresiones"] = nuevos["impresiones"] or 0
        if parte is None:
            parte = NumeroParte(codigo=leida.codigo, **nuevos)
            sesion.add(parte)
            existentes[leida.codigo] = parte
            res.partes_nuevas += 1
            continue
        antes = {k: getattr(parte, k) for k in nuevos if not igual(getattr(parte, k), nuevos[k])}
        if not antes:
            res.partes_sin_cambio += 1
            continue
        if leida.codigo in respetar_partes:
            res.partes_respetadas += 1
            continue
        for k in antes:
            setattr(parte, k, nuevos[k])
        sesion.flush()
        sesion.add(Bitacora(tabla="numero_parte", registro_id=parte.id, accion="cambio", antes=antes,
                            despues={k: nuevos[k] for k in antes}, usuario_id=usuario_id,
                            motivo=f"Carga de catálogos, hoja {lectura.hoja}, fila {leida.fila}"))
        res.partes_actualizadas += 1

    if confirmar:
        sesion.commit()
    else:
        sesion.flush()
    return res


def cargar_desde_excel(sesion: Session, ruta: Path, hoja: str | None = None,
                       usuario_id: int | None = None) -> Resultado:
    return guardar(sesion, leer_reporte(ruta, hoja), usuario_id)
