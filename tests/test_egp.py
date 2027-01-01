"""EGP del turno (Fase 2, paso 3a). Datos reales: REPORTE de septiembre, 1 sep 2026, 1° turno."""

from datetime import date

import pytest
from sqlalchemy import select

from amsa_ht.db.modelos import AreaParo, CausaParo, NumeroParte, Turno
from amsa_ht.dominio import egp as de
from amsa_ht.servicios import captura as cap
from amsa_ht.servicios import egp, parametros, paros

from tests.test_captura import PARTES, TURNO_1, _datos as _parte
from tests.test_paros import CATALOGO, PAROS_1SEP, _datos as _paro


# ---------------------------------------------------------------- dominio


def test_formula_basica():
    # 480 min, 30 planificados, 45 no planificados, 1,200 vaciados y 39 no vaciados a 195 moldes/h
    t = de.tiempos_turno(480, 30, 45, 1200, 39, 195, 2.0)
    assert t.planeado == 450
    assert round(t.por_equipo, 4) == 12.0            # 39 × 60/195
    assert round(t.operativo, 4) == 393.0
    r = de.calcular(t, pct_desecho=2.0)
    assert round(r.disponibilidad, 2) == 87.33       # 393 ÷ 450
    assert round(r.rendimiento, 2) == 93.95          # 369.23 ÷ 393
    assert round(r.calidad, 6) == 98.0
    assert round(r.egp, 2) == round(87.3333 * 93.9530 * 98 / 10_000, 2)


def test_egp_es_tiempo_neto_entre_planeado_por_calidad():
    t = de.tiempos_turno(450, 0, 60, 1000, 20, 200, 2.0)
    r = de.calcular(t, 2.0)
    assert r.egp == pytest.approx(100 * t.neto / t.planeado * 0.98)


def test_planificado_no_resta_disponibilidad():
    sin = de.calcular(de.tiempos_turno(480, 0, 0, 1500, 0, 195, 2), 2)
    con = de.calcular(de.tiempos_turno(480, 60, 0, 1300, 0, 195, 2), 2)
    assert sin.disponibilidad == con.disponibilidad == 100


def test_todo_planificado_no_divide_entre_cero():
    r = de.calcular(de.tiempos_turno(480, 480, 0, 0, 0, 195, 2), 2)
    assert (r.disponibilidad, r.rendimiento, r.egp) == (None, None, None)


def test_sin_tiempo_operativo_egp_cero():
    r = de.calcular(de.tiempos_turno(480, 0, 480, 0, 0, 195, 2), 2)
    assert (r.disponibilidad, r.rendimiento, r.egp) == (0, None, 0)


def test_dia_y_mes_suman_minutos_no_promedian():
    a = de.tiempos_turno(480, 0, 240, 780, 0, 195, 2)   # 50 % de D
    b = de.tiempos_turno(450, 0, 0, 1462, 0, 195, 2)    # 100 % de D
    total = de.calcular(a + b, 2)
    assert total.tiempos.turno == 930
    assert round(total.disponibilidad, 2) == round(100 * 690 / 930, 2)


# ---------------------------------------------------------------- servicio con datos reales


@pytest.fixture
def turno_1sep(sesion):
    sesion.add_all(NumeroParte(codigo=c, modelo=m, impresiones=i) for c, m, i in PARTES)
    causas = {}
    for orden, (area, categoria, nombres) in enumerate(CATALOGO, start=1):
        a = AreaParo(nombre=area, categoria=categoria, orden=orden)
        sesion.add(a)
        sesion.flush()
        for n in nombres:
            c = CausaParo(area_id=a.id, nombre=n)
            sesion.add(c)
            sesion.flush()
            causas[n] = c.id
    sesion.commit()
    turno_id = sesion.scalar(select(Turno.id).where(Turno.clave == "1"))
    r = cap.abrir_turno(sesion, "2026-09-01", str(turno_id), "CESAR", hoy=date(2026, 9, 1))
    for codigo, prog, vac, novac, des in TURNO_1:
        cap.agregar_parte(sesion, cap.obtener(sesion, r.id), _parte(prog, vac, novac, des, codigo))
    for p in PAROS_1SEP:
        paros.agregar(sesion, paros.cargar(sesion, r.id), _paro(causas, *p))
    return cap.obtener(sesion, r.id)


def test_egp_del_1_sep(sesion, turno_1sep):
    e = egp.del_turno(sesion, turno_1sep)
    t = e.calculo.tiempos
    assert (t.turno, t.planificado, t.no_planificado) == (480, 37, 163)
    assert round(t.por_equipo, 2) == 4.31                # 14 no vaciados × 18.46 s
    assert round(t.neto, 1) == 312.9                     # 1,017 vaciados × 18.46 s
    assert round(e.disponibilidad.valor, 1) == 62.2      # 275.7 ÷ 443
    assert round(e.rendimiento.valor, 1) == 113.5        # más moldes que tiempo sin paro: sobra paro
    assert round(e.egp.valor, 1) == 69.2                 # 312.9 ÷ 443 × 98 %
    assert e.disponibilidad.estado == "rojo" and e.rendimiento.estado == "verde"
    assert e.egp.objetivo == 74.97 and e.egp.estado == "rojo"


def test_usa_el_ritmo_del_turno(sesion, turno_1sep):
    turno_1sep.ritmo_moldes_h = 220
    sesion.commit()
    e = egp.del_turno(sesion, cap.obtener(sesion, turno_1sep.id))
    assert round(e.calculo.tiempos.neto, 2) == round(1017 * 60 / 220, 2)


def test_usa_el_desecho_vigente(sesion, turno_1sep):
    parametros.fijar(sesion, "pct_desecho", 3.0, date(2026, 9, 1), "prueba")
    assert round(egp.del_turno(sesion, turno_1sep).calidad.valor, 6) == 97.0


def test_turno_que_no_opero_no_cuenta(sesion, turno_1sep):
    turno_1sep.opero = False
    sesion.commit()
    e = egp.del_turno(sesion, cap.obtener(sesion, turno_1sep.id))
    assert e.opero is False and e.calculo is None and e.egp is None


# ---------------------------------------------------------------- pantalla


def test_pantalla_muestra_el_egp(cliente):
    from tests.test_captura import _abrir
    with cliente.app.state.fabrica() as s:
        s.add_all(NumeroParte(codigo=c, modelo=m, impresiones=i) for c, m, i in PARTES)
        s.commit()
    url = _abrir(cliente)
    for codigo, prog, vac, novac, des in TURNO_1:
        cliente.post(f"{url}/partes", data=_parte(prog, vac, novac, des, codigo), follow_redirects=False)
    texto = cliente.get(url).text
    assert "EGP DEL TURNO" in texto
    # sin paros: D = (480 − 4.3) ÷ 480; EGP = 312.9 ÷ 480 × 98 %
    assert "63.9 %" in texto and "objetivo 74.97 %" in texto
    assert "D 99.1 %" in texto and "C 98.0 %" in texto
