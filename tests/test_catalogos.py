"""Carga de catálogos con un Excel sintético que imita el REPORTE-PRODUCCION-DISA-FUSION."""

from pathlib import Path

import openpyxl
import pytest
from sqlalchemy import select

from amsa_ht.db.modelos import AreaParo, Bitacora, CausaParo, NumeroParte, SubareaParo
from amsa_ht.scripts import cargar_catalogos as script
from amsa_ht.servicios import catalogos as cat

ENCABEZADO_PAROS = {
    # columna: (fila 51 área, fila 52 subárea/causa, fila 53 causa)
    "C": ("HORA DE PROBLEMA EN TURNO", None, None),
    "G": ("MANTENIMIENTO", "MMTO-MOLINO", "ELVADOR DE ADICTIVOS"),
    "H": (None, None, "SISTEMA DEBANDAS"),
    "I": (None, "MTTO- DISA", "MAQUINA DISA"),
    "J": (None, None, "NO BOTA PLACAS SP/PP"),
    "K": ("FALTA MAT. PRIMA", None, "FALTA DE PACA"),
    "L": (None, None, "FALTA ALEACCIONES"),
    "M": ("MOLDES NO VACIADOS", None, None),
    "N": ("CALIDAD", "INSPECCION DE MOLDE", None),
    "O": (None, "PRUEBA DE IMPRESIÓN", None),
    "P": ("CAPACIDAD", "ALTA DEMANDA DE ARENA", None),
    "Q": ("PROGRAMADO", "CAMBIO DE MODELO", None),
    "R": ("OBSERVACIONES", None, None),
    "S": (None, None, "NO DEBE LEERSE"),
}
ENCABEZADO_PARTES = ["Número de Parte", "Modelo  ", "IMPRESI- ONES", "METAL/ IMPRESIÓN (NETO) (KG)",
                     "METAL/MOLDE (KG)", "METAL/SISTEMA (KG)", "ADICION DE INOCULANTE \nPOR MOLDE (grs)",
                     "PESO DE CORAZON", "PESO DE \nMOLDE", "OPERADOR X NUMERO \nDE PARTE", "$ COSTO UNITARIO  PIEZA"]
PARTES = [
    (None, "C1", None, 0, 0, 0, 0, 0, 0, 0, 0, 0),  # fila de relleno: se ignora
    (1, 2023388, "C/B 388", 3, 14.5, 84.2, 40.4, 189.96, 7.04, 500, 2, 15.95),
    (2, "27838R", "Carcaza 838", 2, 18.0, 60.0, 20.0, 120.0, "NA", 480, 1, "#N/A"),
    (3, "NA", "ECOREADOR", 2, 14.8, 39.6, 10, 112, "NA", 230, 0, "#N/A"),
    (4, 10147209.0, "Carrier rough 209", 2, 20.0, 70.0, 30.0, 160.0, 8.0, 500, 1, 30.0),
]


def crear_reporte(ruta: Path, impresiones_388: int = 3) -> Path:
    libro = openpyxl.Workbook()
    libro.active.title = "Glosario"
    hoja = libro.create_sheet("1")
    for col, valores in ENCABEZADO_PAROS.items():
        for fila, v in zip((51, 52, 53), valores):
            if v:
                hoja[f"{col}{fila}"] = v
    for i, texto in enumerate(ENCABEZADO_PARTES):
        hoja.cell(row=9, column=27 + i, value=texto)  # "Número de Parte" en AA9; índice en Z
    for r, fila in enumerate(PARTES, start=11):
        for i, v in enumerate(fila):
            hoja.cell(row=r, column=26 + i, value=v)
    hoja.cell(row=12, column=29, value=impresiones_388)
    libro.save(ruta)
    return ruta


@pytest.fixture
def reporte(tmp_path):
    return crear_reporte(tmp_path / "REPORTE.xlsx")


# ---------------------------------------------------------------- nombres


@pytest.mark.parametrize("original, visible", [
    ("ELVADOR DE ADICTIVOS", "Elevador de aditivos"),
    ("SISTEMA DEBANDAS", "Sistema de bandas"),
    ("NO BOTA PLACAS SP/PP", "No bota placas SP/PP"),
    ("MAQUINA DISA", "Máquina DISA"),
    ("PMC (LENTO, NO REGRESA, ETC)", "PMC (lento, no regresa, etc)"),
    ("VIBRADOR-1    VIBRADOR -2", "Vibrador-1 / vibrador-2"),
    ("PERNOS  GUA D EMODELO SE ATORAN, FLOJOS", "Pernos guía de modelo se atoran, flojos"),
    ("PARO PROG. X PRODUCCION MAYORA 300 MOLDES", "Paro prog. x producción mayor a 300 moldes"),
    ("INOCULADOR FOMET", "Inoculador Fomet"),
])
def test_formatear(original, visible):
    assert cat.formatear(original) == visible


def test_clave_excel_ignora_espacios_y_mayusculas():
    assert cat.clave_excel("Mantenimiento", "MTTO-  DISA", " máquina  disa ") == "MANTENIMIENTO|MTTO- DISA|MÁQUINA DISA"


# ---------------------------------------------------------------- lectura y guardado


def test_lee_el_reporte(reporte):
    lectura = cat.leer_reporte(reporte)
    assert lectura.hoja == "1"
    assert len(lectura.causas) == 11
    assert all(c.causa != "NO DEBE LEERSE" for c in lectura.causas)
    assert [p.codigo for p in lectura.partes] == ["2023388", "27838R", "10147209"]
    assert lectura.omitidas == [(14, "«ECOREADOR» no tiene número de parte")]


def test_guarda_catalogos(sesion, reporte):
    res = cat.cargar_desde_excel(sesion, reporte)
    assert (res.areas_nuevas, res.subareas_nuevas, res.causas_nuevas, res.partes_nuevas) == (9, 2, 11, 3)

    categorias = dict(sesion.execute(select(AreaParo.nombre, AreaParo.categoria)).all())
    assert categorias["Moldes no vaciados"] == "por_equipo"
    assert categorias["Capacidad"] == categorias["Programado"] == "planificado"
    assert categorias["Falta de materia prima"] == "no_planificado"
    assert set(sesion.scalars(select(SubareaParo.nombre))) == {"Mtto-Molino", "Mtto-DISA"}

    elevador = sesion.scalar(select(CausaParo).where(CausaParo.nombre == "Elevador de aditivos"))
    assert [e.clave for e in elevador.encabezados] == ["MANTENIMIENTO|MMTO-MOLINO|ELVADOR DE ADICTIVOS"]
    assert elevador.subarea.nombre == "Mtto-Molino"
    inspeccion = sesion.scalar(select(CausaParo).where(CausaParo.nombre == "Inspección de molde"))
    assert inspeccion.subarea_id is None and inspeccion.area.nombre == "Calidad"
    assert sesion.scalar(select(CausaParo).where(CausaParo.nombre == "Moldes no vaciados")) is not None

    carcaza = sesion.scalar(select(NumeroParte).where(NumeroParte.codigo == "27838R"))
    assert carcaza.peso_corazon_kg is None and carcaza.costo_unitario is None
    assert carcaza.impresiones == 2


def test_cargar_dos_veces_no_duplica(sesion, reporte):
    cat.cargar_desde_excel(sesion, reporte)
    res = cat.cargar_desde_excel(sesion, reporte)
    assert (res.areas_nuevas, res.causas_nuevas, res.partes_nuevas, res.partes_actualizadas) == (0, 0, 0, 0)
    assert res.causas_existentes == 11 and res.partes_sin_cambio == 3


def test_cambio_en_parte_queda_en_bitacora(sesion, reporte, tmp_path):
    cat.cargar_desde_excel(sesion, reporte)
    res = cat.cargar_desde_excel(sesion, crear_reporte(tmp_path / "OCT.xlsx", impresiones_388=4))
    assert res.partes_actualizadas == 1
    assert sesion.scalar(select(NumeroParte.impresiones).where(NumeroParte.codigo == "2023388")) == 4
    entrada = sesion.scalar(select(Bitacora).where(Bitacora.tabla == "numero_parte"))
    assert entrada.antes == {"impresiones": 3} and entrada.despues == {"impresiones": 4}


def test_respeta_nombres_corregidos_en_la_app(sesion, reporte):
    cat.cargar_desde_excel(sesion, reporte)
    causa = sesion.scalar(select(CausaParo).where(CausaParo.nombre == "Falta de paca"))
    causa.nombre = "Falta de paca de chatarra"
    sesion.commit()
    cat.cargar_desde_excel(sesion, reporte)
    assert sesion.get(CausaParo, causa.id).nombre == "Falta de paca de chatarra"


def test_simular_no_guarda(sesion, reporte):
    cat.guardar(sesion, cat.leer_reporte(reporte), confirmar=False)
    sesion.rollback()
    assert sesion.scalar(select(CausaParo)) is None


def test_archivo_sin_formato(tmp_path):
    ruta = tmp_path / "otro.xlsx"
    libro = openpyxl.Workbook()
    libro.active.title = "1"
    libro.save(ruta)
    with pytest.raises(cat.ReporteInvalido):
        cat.leer_reporte(ruta)


# ---------------------------------------------------------------- script y pantalla


def test_script(reporte, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("AMSA_HT_DATOS", str(tmp_path / "datos"))
    assert script.main([str(reporte), "--ver-nombres"]) == 0
    salida = capsys.readouterr().out
    assert "Causas nuevas ........... 11" in salida
    assert "Elevador de aditivos" in salida
    assert (tmp_path / "datos" / "amsa_ht.db").is_file()


def test_script_archivo_inexistente(tmp_path):
    assert script.main([str(tmp_path / "no-existe.xlsx")]) == 2


def test_inicio_muestra_catalogos(cliente, reporte):
    assert "Sin catálogos" in cliente.get("/").text
    with cliente.app.state.fabrica() as s:
        cat.cargar_desde_excel(s, reporte)
    texto = cliente.get("/").text
    assert "9 áreas · 2 subáreas · 11 causas · 3 números de parte" in texto
    assert "Por equipo" in texto
