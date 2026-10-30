"""Paros del turno. Datos reales: REPORTE de septiembre, 1 sep 2026, 1° turno (filas 60–74)."""

from datetime import date, datetime

import pytest
from sqlalchemy import select

from amsa_ht.db.modelos import AreaParo, AsignacionAcumulado, CausaParo, EventoParo, Turno
from amsa_ht.servicios import captura as cap
from amsa_ht.servicios import paros

CATALOGO = [
    # área, categoría, causas
    ("Mantenimiento", "no_planificado", ["Hornos"]),
    ("Manufacturas", "no_planificado", ["Fechar modelo"]),
    ("Corazones", "no_planificado", ["Corazones mal ensamblados"]),
    ("Moldes no vaciados", "por_equipo", ["Moldes no vaciados"]),
    ("Calidad", "no_planificado", ["Inspección de molde"]),
    ("Programado", "planificado", ["Cambio de modelo", "Pruebas ingeniería"]),
]

# modo, inicio, fin, minutos, causa, observaciones
PAROS_1SEP = [
    ("acumulado", "", "", "23", "Inspección de molde", "revisar molde tiempo acumulado"),
    ("acumulado", "", "", "25", "Pruebas ingeniería", "desplazar fomet tiempo acumulado"),
    ("con_hora", "06:17", "06:25", "", "Fechar modelo", "fechar modelo"),
    ("con_hora", "07:22", "07:50", "", "Hornos", "falta metal x 3 hornos"),
    ("con_hora", "09:05", "09:11", "", "Cambio de modelo", "cambio a p/e 475"),
    ("con_hora", "10:06", "10:13", "", "Corazones mal ensamblados", "rompe perno guia"),
    ("acumulado", "", "", "97", "Hornos", "Falta de metal x baja potencia en hornos tiempo acumulado"),
    ("con_hora", "13:15", "13:21", "", "Cambio de modelo", "C/modelo C/B 388"),
]


@pytest.fixture
def causas(sesion):
    ids = {}
    for orden, (area, categoria, nombres) in enumerate(CATALOGO, start=1):
        a = AreaParo(nombre=area, categoria=categoria, orden=orden)
        sesion.add(a)
        sesion.flush()
        for n in nombres:
            c = CausaParo(area_id=a.id, nombre=n)
            sesion.add(c)
            sesion.flush()
            ids[n] = c.id
    sesion.commit()
    return ids


def _abrir(sesion, clave="1", fecha="2026-09-01"):
    turno_id = sesion.scalar(select(Turno.id).where(Turno.clave == clave))
    r = cap.abrir_turno(sesion, fecha, str(turno_id), hoy=date(2026, 9, 30))
    return paros.cargar(sesion, r.id)


def _datos(causas, modo, inicio, fin, minutos, causa, obs=""):
    return {"modo": modo, "inicio": inicio, "fin": fin, "minutos": minutos,
            "causa_id": str(causas[causa]), "observaciones": obs}


@pytest.fixture
def turno1(sesion, causas):
    return _abrir(sesion)


def test_paros_del_1_sep_como_el_reporte(sesion, causas, turno1):
    for p in PAROS_1SEP:
        paros.agregar(sesion, paros.cargar(sesion, turno1.id), _datos(causas, *p))
    res = paros.resumen(paros.cargar(sesion, turno1.id))
    assert res.por_categoria == {"no_planificado": 163, "por_equipo": 0, "planificado": 37}  # BH19 y DG76
    assert res.total == 200                                                                   # DP75
    assert res.acumulados == 145 and res.por_asignar == 145
    assert res.minutos_turno == 480 and res.ventana == "06:00–14:00"
    assert [f.inicio for f in res.filas][:5] == ["06:17", "07:22", "09:05", "10:06", "13:15"]  # con hora primero
    assert [f.modo for f in res.filas][-3:] == ["acumulado"] * 3


def test_minutos_con_hora_se_calculan(sesion, causas, turno1):
    e = paros.agregar(sesion, turno1, _datos(causas, "con_hora", "07:22", "07:50", "999", "Hornos"))
    assert e.minutos == 28
    assert e.inicio == datetime(2026, 9, 1, 7, 22)


@pytest.mark.parametrize("texto, hora", [("0722", "07:22"), ("722", "07:22"), ("7:22", "07:22"), ("13.15", "13:15")])
def test_formatos_de_hora(sesion, causas, turno1, texto, hora):
    e = paros.agregar(sesion, turno1, _datos(causas, "con_hora", texto, "13:59", "", "Hornos"))
    assert e.inicio.strftime("%H:%M") == hora


@pytest.mark.parametrize("modo, inicio, fin, minutos, mensaje", [
    ("con_hora", "", "07:50", "", "hora de inicio"),
    ("con_hora", "07:22", "", "", "hora de fin"),
    ("con_hora", "7h22", "07:50", "", "formato de 24 h"),
    ("con_hora", "25:00", "07:50", "", "formato de 24 h"),
    ("con_hora", "05:50", "06:10", "", "dentro del turno"),
    ("con_hora", "07:50", "07:22", "", "posterior a 07:50"),
    ("con_hora", "13:50", "14:20", "", "termina después del turno"),
    ("acumulado", "", "", "", "minutos del paro acumulado"),
    ("acumulado", "", "", "0", "mayor que cero"),
    ("acumulado", "", "", "12.5", "entero"),
    ("acumulado", "", "", "481", "más que el turno"),
])
def test_validaciones(sesion, causas, turno1, modo, inicio, fin, minutos, mensaje):
    with pytest.raises(cap.CapturaInvalida, match=mensaje):
        paros.agregar(sesion, turno1, _datos(causas, modo, inicio, fin, minutos, "Hornos"))


def test_causa_obligatoria(sesion, causas, turno1):
    datos = _datos(causas, "con_hora", "07:22", "07:50", "", "Hornos")
    datos["causa_id"] = ""
    with pytest.raises(cap.CapturaInvalida, match="Elige la causa"):
        paros.agregar(sesion, turno1, datos)


def test_moldes_no_vaciados_no_es_causa_de_paro(sesion, causas, turno1):
    with pytest.raises(cap.CapturaInvalida, match="no se captura como paro: su tiempo se calcula con los moldes no vaciados"):
        paros.agregar(sesion, turno1, _datos(causas, "acumulado", "", "", "10", "Moldes no vaciados"))


def test_no_se_enciman(sesion, causas, turno1):
    paros.agregar(sesion, turno1, _datos(causas, "con_hora", "07:22", "07:50", "", "Hornos"))
    with pytest.raises(cap.CapturaInvalida, match="Se encima con el paro de 07:22–07:50"):
        paros.agregar(sesion, paros.cargar(sesion, turno1.id), _datos(causas, "con_hora", "07:40", "08:00", "", "Fechar modelo"))
    paros.agregar(sesion, paros.cargar(sesion, turno1.id), _datos(causas, "con_hora", "07:50", "08:00", "", "Fechar modelo"))


def test_paros_no_suman_mas_que_el_turno(sesion, causas, turno1):
    paros.agregar(sesion, turno1, _datos(causas, "acumulado", "", "", "470", "Hornos"))
    with pytest.raises(cap.CapturaInvalida, match="sumarían 490 min"):
        paros.agregar(sesion, paros.cargar(sesion, turno1.id), _datos(causas, "con_hora", "07:00", "07:20", "", "Hornos"))


def test_tercer_turno_cruza_la_medianoche(sesion, causas):
    r = _abrir(sesion, clave="3", fecha="2026-09-04")  # viernes 21:30 → sábado 06:00
    e = paros.agregar(sesion, r, _datos(causas, "con_hora", "23:50", "00:20", "", "Hornos"))
    assert (e.inicio, e.fin, e.minutos) == (datetime(2026, 9, 4, 23, 50), datetime(2026, 9, 5, 0, 20), 30)
    e2 = paros.agregar(sesion, paros.cargar(sesion, r.id), _datos(causas, "con_hora", "05:30", "06:00", "", "Hornos"))
    assert e2.inicio == datetime(2026, 9, 5, 5, 30)
    assert paros.resumen(paros.cargar(sesion, r.id)).minutos_turno == 510
    with pytest.raises(cap.CapturaInvalida, match="dentro del turno"):
        paros.agregar(sesion, paros.cargar(sesion, r.id), _datos(causas, "con_hora", "21:00", "21:40", "", "Hornos"))


def test_editar_y_quitar(sesion, causas, turno1):
    e = paros.agregar(sesion, turno1, _datos(causas, "con_hora", "07:22", "07:50", "", "Hornos", "falta metal"))
    paros.actualizar(sesion, paros.cargar(sesion, turno1.id), e.id,
                     _datos(causas, "acumulado", "", "", "30", "Fechar modelo", "corregido"))
    e = sesion.get(EventoParo, e.id)
    assert (e.modo, e.inicio, e.minutos, e.observaciones) == ("acumulado", None, 30, "corregido")
    paros.borrar(sesion, paros.cargar(sesion, turno1.id), e.id)
    assert sesion.scalar(select(EventoParo)) is None


def test_no_reduce_un_acumulado_ya_asignado(sesion, causas, turno1):
    e = paros.agregar(sesion, turno1, _datos(causas, "acumulado", "", "", "97", "Hornos"))
    sesion.add(AsignacionAcumulado(evento_paro_id=e.id, intervalo_inicio=datetime(2026, 9, 1, 12, 0), minutos=35))
    sesion.commit()
    with pytest.raises(cap.CapturaInvalida, match="asignados por hora"):
        paros.actualizar(sesion, paros.cargar(sesion, turno1.id), e.id, _datos(causas, "acumulado", "", "", "20", "Hornos"))
    assert paros.resumen(paros.cargar(sesion, turno1.id)).por_asignar == 62


def test_turno_cerrado(sesion, causas, turno1):
    turno1.estado = "cerrado"
    sesion.commit()
    with pytest.raises(cap.CapturaInvalida, match="cerrado"):
        paros.agregar(sesion, paros.cargar(sesion, turno1.id), _datos(causas, "acumulado", "", "", "5", "Hornos"))


def test_opciones_agrupadas(sesion, causas):
    grupos = paros.opciones_causas(sesion)
    assert [g.etiqueta for g in grupos][:2] == ["Mantenimiento", "Manufacturas"]
    assert "Moldes no vaciados" not in [g.etiqueta for g in grupos]   # se calcula, no se captura
    assert grupos[-1].causas == [(causas["Cambio de modelo"], "Cambio de modelo"), (causas["Pruebas ingeniería"], "Pruebas ingeniería")]


# ---------------------------------------------------------------- pantalla


def test_paros_en_pantalla(cliente):
    with cliente.app.state.fabrica() as s:
        a = AreaParo(nombre="Mantenimiento", categoria="no_planificado", orden=1)
        s.add(a)
        s.flush()
        s.add(CausaParo(area_id=a.id, nombre="Hornos"))
        s.commit()
        causa_id = s.scalar(select(CausaParo.id))
        turno_id = s.scalar(select(Turno.id).where(Turno.clave == "1"))
    url = cliente.post("/captura/abrir", data={"fecha": "2026-09-01", "turno_id": str(turno_id)},
                       follow_redirects=False).headers["location"]

    r = cliente.post(f"{url}/paros", data={"modo": "con_hora", "inicio": "07:22", "fin": "07:50", "minutos": "",
                                           "causa_id": str(causa_id), "observaciones": "falta metal x 3 hornos"},
                     follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("#paros")
    cliente.post(f"{url}/paros", data={"modo": "acumulado", "inicio": "", "fin": "", "minutos": "97",
                                       "causa_id": str(causa_id), "observaciones": ""})
    texto = cliente.get(url).text
    assert "falta metal x 3 hornos" in texto
    assert "125 <span class=\"unidad\">min</span>" in texto          # tarjeta de paro no planificado
    assert "97 min acumulados por asignar" in texto

    r = cliente.post(f"{url}/paros", data={"modo": "con_hora", "inicio": "07:40", "fin": "08:00", "minutos": "",
                                           "causa_id": str(causa_id), "observaciones": "se encima"})
    assert r.status_code == 400
    assert "Se encima con el paro de 07:22–07:50" in r.text
    assert 'value="se encima"' in r.text
