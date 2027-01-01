"""Tiempo muerto: Pareto del mes por área y por causa (Fase 2, paso 3c)."""

from datetime import date

import pytest
from sqlalchemy import select

from amsa_ht.db.modelos import AreaParo, CausaParo, NumeroParte, Turno
from amsa_ht.servicios import captura as cap
from amsa_ht.servicios import categorias, paros, tiempo_muerto

HOY = date(2026, 10, 31)


@pytest.fixture
def base(sesion):
    sesion.add(NumeroParte(codigo="2023388", modelo="C/B 388", impresiones=3))
    ids = {}
    for orden, (area, cat, causas) in enumerate([
        ("Mantenimiento", "no_planificado", ["Hornos", "Molino"]),
        ("Calidad", "no_planificado", ["Inspección de molde"]),
        ("Programado", "planificado", ["Cambio de modelo"]),
        ("Moldes no vaciados", "por_equipo", ["Moldes no vaciados"]),
    ], start=1):
        a = AreaParo(nombre=area, categoria=cat, orden=orden)
        sesion.add(a)
        sesion.flush()
        ids[area] = a.id
        for n in causas:
            c = CausaParo(area_id=a.id, nombre=n)
            sesion.add(c)
            sesion.flush()
            ids[n] = c.id
    sesion.commit()
    return ids


def _turno(sesion, ids, fecha, clave, no_vaciados=0, paros_=(), opero=True):
    turno_id = sesion.scalar(select(Turno.id).where(Turno.clave == clave))
    r = cap.abrir_turno(sesion, fecha, str(turno_id), hoy=HOY)
    cap.agregar_parte(sesion, cap.obtener(sesion, r.id), {
        "codigo": "2023388", "moldes_programados": "1000", "moldes_vaciados": "1000",
        "moldes_no_vaciados": str(no_vaciados), "desecho_corazon": "0"})
    for causa, minutos in paros_:
        paros.agregar(sesion, paros.cargar(sesion, r.id), {
            "modo": "acumulado", "inicio": "", "fin": "", "minutos": str(minutos),
            "causa_id": str(ids[causa]), "observaciones": ""})
    if not opero:
        cap.actualizar_datos(sesion, cap.obtener(sesion, r.id), "", False)
    return r.id


@pytest.fixture
def mes_sep(sesion, base):
    _turno(sesion, base, "2026-09-01", "1", no_vaciados=39,      # 39 × 60/195 = 12 min por equipo
           paros_=[("Hornos", 60), ("Inspección de molde", 20), ("Cambio de modelo", 15)])
    _turno(sesion, base, "2026-09-01", "2", paros_=[("Hornos", 40), ("Molino", 10)])
    _turno(sesion, base, "2026-09-02", "3", paros_=[("Molino", 30)])
    _turno(sesion, base, "2026-10-01", "1", paros_=[("Hornos", 100)])   # otro mes
    return base


def test_pareto_por_area(sesion, mes_sep):
    tm = tiempo_muerto.mes(sesion, 2026, 9)
    assert [(f.nombre, round(f.minutos)) for f in tm.areas] == [
        ("Mantenimiento", 140), ("Calidad", 20), ("Moldes no vaciados", 12)]
    assert tm.total == pytest.approx(172)
    assert tm.areas[0].pct == pytest.approx(100 * 140 / 172)
    assert tm.areas[-1].pct_acumulado == pytest.approx(100)
    assert tm.areas[0].barra == 100 and tm.areas[1].barra == pytest.approx(100 * 20 / 140)
    assert tm.areas[0].eventos == 4


def test_pareto_por_causa(sesion, mes_sep):
    tm = tiempo_muerto.mes(sesion, 2026, 9)
    assert [(f.nombre, round(f.minutos), f.eventos) for f in tm.causas] == [
        ("Hornos", 100, 2), ("Molino", 40, 2), ("Inspección de molde", 20, 1), ("Moldes no vaciados", 12, 1)]
    assert tm.causas[0].detalle == "Mantenimiento"


def test_totales_por_categoria_siempre_completos(sesion, mes_sep):
    tm = tiempo_muerto.mes(sesion, 2026, 9)
    assert tm.por_categoria["no_planificado"] == 160
    assert tm.por_categoria["planificado"] == 15
    assert tm.por_categoria["por_equipo"] == pytest.approx(12)
    assert tm.turnos == 3


def test_alcance_planificado_y_todos(sesion, mes_sep):
    assert [f.nombre for f in tiempo_muerto.mes(sesion, 2026, 9, alcance="planificado").areas] == ["Programado"]
    todos = tiempo_muerto.mes(sesion, 2026, 9, alcance="todos")
    assert todos.total == pytest.approx(187)
    assert tiempo_muerto.mes(sesion, 2026, 9, alcance="otra-cosa").alcance == "perdidas"


def test_filtro_por_turno(sesion, mes_sep):
    tm = tiempo_muerto.mes(sesion, 2026, 9, turno="2")
    assert [(f.nombre, f.minutos) for f in tm.causas] == [("Hornos", 40), ("Molino", 10)]
    assert tm.turnos == 1


def test_turno_sin_operar_no_cuenta(sesion, base):
    _turno(sesion, base, "2026-09-03", "1", no_vaciados=39, paros_=[("Hornos", 50)], opero=False)
    tm = tiempo_muerto.mes(sesion, 2026, 9)
    assert tm.areas == [] and tm.turnos == 0


def test_usa_la_categoria_vigente_en_la_fecha(sesion, mes_sep):
    # Desde el 2 sep, Calidad cuenta como planificado: el turno del 1 sep no se reclasifica.
    categorias.programar(sesion, {"area_id": str(mes_sep["Calidad"]), "categoria": "planificado",
                                  "vigente_desde": "2026-09-02", "motivo": "prueba", "confirmar": "si"},
                         actor_id=None, hoy=HOY)
    assert "Calidad" in [f.nombre for f in tiempo_muerto.mes(sesion, 2026, 9).areas]
    categorias.programar(sesion, {"area_id": str(mes_sep["Calidad"]), "categoria": "planificado",
                                  "vigente_desde": "2026-09-01", "motivo": "prueba", "confirmar": "si"},
                         actor_id=None, hoy=HOY)
    assert "Calidad" not in [f.nombre for f in tiempo_muerto.mes(sesion, 2026, 9).areas]


def test_pantalla(cliente):
    texto = cliente.get("/tiempomuerto?mes=2026-09").text
    assert "Tiempo muerto · septiembre 2026" in texto
    assert 'aria-current="page"' in texto and 'href="/tiempomuerto"' in texto
    assert "No hay paros de este tipo en el mes" in texto


def test_pantalla_con_datos(cliente):
    with cliente.app.state.fabrica() as s:
        s.add(NumeroParte(codigo="2023388", modelo="C/B 388", impresiones=3))
        a = AreaParo(nombre="Mantenimiento", categoria="no_planificado", orden=1)
        s.add(a)
        s.flush()
        c = CausaParo(area_id=a.id, nombre="Hornos")
        s.add(c)
        s.commit()
        causa_id = c.id
        turno_id = s.scalar(select(Turno.id).where(Turno.clave == "1"))
    url = cliente.post("/captura/abrir", data={"fecha": "2026-09-01", "turno_id": str(turno_id), "team_leader": ""},
                       follow_redirects=False).headers["location"]
    r = cliente.post(f"{url}/paros", data={"modo": "con_hora", "inicio": "07:22", "fin": "07:50", "minutos": "",
                                          "causa_id": str(causa_id), "observaciones": ""}, follow_redirects=False)
    assert r.status_code == 303
    texto = cliente.get("/tiempomuerto?mes=2026-09").text
    assert "Hornos" in texto and "Mantenimiento" in texto and "100.0" in texto
