"""Tablero del mes: EGP por día y mes (Fase 2, paso 3b)."""

from datetime import date

import pytest
from sqlalchemy import select

from amsa_ht.db.modelos import AreaParo, CausaParo, NumeroParte, Turno
from amsa_ht.dominio import egp as de
from amsa_ht.servicios import captura as cap
from amsa_ht.servicios import paros, tablero

HOY = date(2026, 9, 30)


@pytest.fixture
def base(sesion):
    sesion.add(NumeroParte(codigo="2023388", modelo="C/B 388", impresiones=3))
    a = AreaParo(nombre="Mantenimiento", categoria="no_planificado", orden=1)
    b = AreaParo(nombre="Programado", categoria="planificado", orden=2)
    sesion.add_all([a, b])
    sesion.flush()
    c1, c2 = CausaParo(area_id=a.id, nombre="Hornos"), CausaParo(area_id=b.id, nombre="Cambio de modelo")
    sesion.add_all([c1, c2])
    sesion.commit()
    return {"no_planificado": c1.id, "planificado": c2.id}


def _turno(sesion, causas, fecha, clave, vaciados, no_vaciados=0, no_planificado=0, planificado=0, opero=True):
    turno_id = sesion.scalar(select(Turno.id).where(Turno.clave == clave))
    r = cap.abrir_turno(sesion, fecha, str(turno_id), hoy=HOY)
    cap.agregar_parte(sesion, cap.obtener(sesion, r.id), {
        "codigo": "2023388", "moldes_programados": str(vaciados), "moldes_vaciados": str(vaciados),
        "moldes_no_vaciados": str(no_vaciados), "desecho_corazon": "0"})
    for cat, minutos in (("no_planificado", no_planificado), ("planificado", planificado)):
        if minutos:
            paros.agregar(sesion, paros.cargar(sesion, r.id), {
                "modo": "acumulado", "inicio": "", "fin": "", "minutos": str(minutos),
                "causa_id": str(causas[cat]), "observaciones": ""})
    if not opero:
        cap.actualizar_datos(sesion, cap.obtener(sesion, r.id), "", False)
    return r.id


def _esperado(*turnos):
    """turnos = (minutos, planificado, no planificado, vaciados, no vaciados) a 195 moldes/h y 2 % de desecho."""
    total = de.Tiempos()
    for t in turnos:
        total = total + de.tiempos_turno(*t, 195, 2.0)
    return de.calcular(total)


def test_mes_suma_minutos_de_dias_y_turnos(sesion, base):
    _turno(sesion, base, "2026-09-01", "1", 1200, 10, no_planificado=60)
    _turno(sesion, base, "2026-09-01", "2", 1300, 0, planificado=30)
    _turno(sesion, base, "2026-09-02", "3", 1500, 20, no_planificado=15)
    tab = tablero.mes(sesion, 2026, 9, hoy=HOY)

    assert [d.fecha.day for d in tab.dias] == [1, 2]
    assert tab.turnos_contados == 3 and tab.turnos_borrador == 3 and tab.turnos_sin_operar == 0

    dia1 = _esperado((480, 0, 60, 1200, 10), (450, 30, 0, 1300, 0))
    assert tab.dias[0].indicadores.egp.valor == pytest.approx(dia1.egp)
    assert tab.dias[0].indicadores.disponibilidad.valor == pytest.approx(dia1.disponibilidad)
    assert set(tab.dias[0].turnos) == {"1", "2"}

    mes = _esperado((480, 0, 60, 1200, 10), (450, 30, 0, 1300, 0), (510, 0, 15, 1500, 20))
    assert tab.indicadores.egp.valor == pytest.approx(mes.egp)
    assert tab.indicadores.rendimiento.valor == pytest.approx(mes.rendimiento)
    assert tab.indicadores.calidad.valor == pytest.approx(98.0)


def test_mes_no_es_promedio_de_dias(sesion, base):
    _turno(sesion, base, "2026-09-01", "1", 400, no_planificado=60, planificado=240)  # día corto: pesa menos
    _turno(sesion, base, "2026-09-02", "1", 1500)                      # día bueno
    tab = tablero.mes(sesion, 2026, 9, hoy=HOY)
    promedio = sum(d.indicadores.egp.valor for d in tab.dias) / 2
    esperado = _esperado((480, 240, 60, 400, 0), (480, 0, 0, 1500, 0)).egp
    assert tab.indicadores.egp.valor == pytest.approx(esperado)
    assert tab.indicadores.egp.valor != pytest.approx(promedio)


def test_turno_sin_operar_no_cuenta(sesion, base):
    _turno(sesion, base, "2026-09-01", "1", 1200)
    _turno(sesion, base, "2026-09-01", "2", 0, opero=False)
    tab = tablero.mes(sesion, 2026, 9, hoy=HOY)
    assert tab.turnos_contados == 1 and tab.turnos_sin_operar == 1
    assert tab.dias[0].turnos["2"].indicadores.opero is False
    assert tab.dias[0].indicadores.egp.valor == pytest.approx(_esperado((480, 0, 0, 1200, 0)).egp)


def test_solo_el_mes_pedido(sesion, base):
    _turno(sesion, base, "2026-08-31", "3", 1500)   # 3° del 31 ago cuenta en agosto aunque termine en septiembre
    _turno(sesion, base, "2026-09-01", "1", 1200)
    assert [d.fecha for d in tablero.mes(sesion, 2026, 9, hoy=HOY).dias] == [date(2026, 9, 1)]
    assert [d.fecha for d in tablero.mes(sesion, 2026, 8, hoy=HOY).dias] == [date(2026, 8, 31)]


def test_mes_vacio(sesion, base):
    tab = tablero.mes(sesion, 2026, 9, hoy=HOY)
    assert tab.dias == [] and tab.turnos_contados == 0 and tab.indicadores.egp is None


@pytest.mark.parametrize("texto, esperado", [
    ("2026-09", (2026, 9)), ("", (2026, 9)), ("septiembre", (2026, 9)), ("2026-13", (2026, 9)),
])
def test_leer_mes(texto, esperado):
    assert tablero.leer_mes(texto, HOY) == esperado


def test_mes_anterior_y_siguiente(sesion, base):
    t = tablero.mes(sesion, 2026, 1, hoy=HOY)
    assert t.anterior == (2025, 12) and t.siguiente == (2026, 2)


def test_pantalla_resumen_muestra_el_mes(cliente):
    with cliente.app.state.fabrica() as s:
        s.add(NumeroParte(codigo="2023388", modelo="C/B 388", impresiones=3))
        s.commit()
        turno_id = s.scalar(select(Turno.id).where(Turno.clave == "1"))
    r = cliente.post("/captura/abrir", data={"fecha": "2026-09-01", "turno_id": str(turno_id), "team_leader": ""},
                     follow_redirects=False)
    url = r.headers["location"]
    cliente.post(f"{url}/partes", data={"codigo": "2023388", "moldes_programados": "1500", "moldes_vaciados": "1500",
                                        "moldes_no_vaciados": "0", "desecho_corazon": "0"}, follow_redirects=False)
    texto = cliente.get("/?mes=2026-09").text
    assert "EGP de septiembre 2026" in texto
    egp = _esperado((480, 0, 0, 1500, 0)).egp
    assert f"{egp:.1f} %" in texto
    assert "1 turnos cuentan (1 todavía en borrador)" in texto
    assert f'href="{url}#egp"' in texto
    assert "agosto" in texto and "octubre" in texto


def test_pantalla_resumen_mes_sin_datos(cliente):
    texto = cliente.get("/?mes=2026-02").text
    assert "EGP de febrero 2026" in texto and "Todavía no hay turnos capturados en este mes" in texto
