"""Hora × hora. Paros reales del 1 sep 2026, 1° turno (los de test_paros); los moldes
por hora son de ejemplo (el reporte no los tiene) y suman los 1,031 producidos del turno
(1,017 vaciados + 14 no vaciados)."""

from datetime import datetime

import pytest
from sqlalchemy import select

from amsa_ht.db.modelos import AreaParo, Bitacora, CausaParo, EventoParo, NumeroParte, ProduccionHora, Turno
from amsa_ht.dominio import horas as dh
from amsa_ht.servicios import captura as cap
from amsa_ht.servicios import horas
from amsa_ht.servicios import paros
from test_paros import PAROS_1SEP, _abrir, _datos, causas  # noqa: F401  (causas es fixture)

MOLDES_1SEP = {"h0600": "160", "h0700": "100", "h0800": "157", "h0900": "120",
               "h1000": "165", "h1100": "117", "h1200": "80", "h1300": "132"}


@pytest.fixture
def turno1(sesion, causas):
    r = _abrir(sesion)
    for p in PAROS_1SEP:
        paros.agregar(sesion, paros.cargar(sesion, r.id), _datos(causas, *p))
    return horas.cargar(sesion, r.id)


def _recargar(sesion, r):
    return horas.cargar(sesion, r.id)


def _acumulado(sesion, r, causa):
    return next(e for e in _recargar(sesion, r).paros if e.modo == "acumulado" and e.causa.nombre == causa)


# ---------------------------------------------------------------- intervalos y metas


@pytest.mark.parametrize("clave, rangos, meta", [
    ("1", ["06:00–07:00", "13:00–14:00"], 1560),
    ("2", ["14:00–15:00", "21:00–21:30"], 1463),   # 195 × 7.5 h
    ("3", ["21:30–22:00", "05:00–06:00"], 1658),   # 195 × 8.5 h
])
def test_intervalos_y_meta_por_turno(sesion, causas, clave, rangos, meta):
    r = horas.cargar(sesion, _abrir(sesion, clave=clave, fecha="2026-09-04").id)
    t = horas.tablero(sesion, r)
    assert [t.filas[0].rango, t.filas[-1].rango] == rangos
    assert t.meta_turno == meta == cap.resumen(sesion, r).meta_ritmo
    assert sum(f.minutos for f in t.filas) == r.horas_disponibles * 60


def test_tercer_turno_termina_al_dia_siguiente(sesion, causas):
    r = horas.cargar(sesion, _abrir(sesion, clave="3", fecha="2026-09-04").id)
    ivs = horas.intervalos(r)
    assert len(ivs) == 9
    assert ivs[0] == (datetime(2026, 9, 4, 21, 30), datetime(2026, 9, 4, 22, 0))
    assert ivs[-1] == (datetime(2026, 9, 5, 5, 0), datetime(2026, 9, 5, 6, 0))


def test_paro_que_cruza_la_hora_se_reparte(sesion, causas):
    r = _abrir(sesion, clave="3", fecha="2026-09-04")
    paros.agregar(sesion, r, _datos(causas, "con_hora", "23:50", "00:20", "", "Hornos", "falta metal"))
    t = horas.tablero(sesion, horas.cargar(sesion, r.id))
    h23, h00 = (next(f for f in t.filas if f.clave == k) for k in ("2300", "0000"))
    assert (h23.no_planificado, h00.no_planificado) == (10, 20)
    assert (h23.paros[0].tramo, h23.paros[0].rango) == ("23:50–00:00", "23:50–00:20")
    assert h00.paros[0].tramo == "00:00–00:20"


# ---------------------------------------------------------------- tablero del 1 sep


def test_tablero_del_1_sep(sesion, turno1):
    horas.guardar_moldes(sesion, turno1, MOLDES_1SEP)
    t = horas.tablero(sesion, _recargar(sesion, turno1))
    assert [f.no_planificado for f in t.filas] == [8, 28, 0, 0, 7, 0, 0, 0]
    assert [f.planificado for f in t.filas] == [0, 0, 0, 6, 0, 0, 0, 6]
    # 60 − paros − producidos × 60 ÷ 195 (p. ej. 08:00: 60 − 0 − 48.3 = 12)
    assert [f.t_muerto for f in t.filas] == [3, 1, 12, 17, 2, 24, 35, 13]
    assert [f.revisar for f in t.filas] == [None, None, "falta", "falta", None, "falta", "falta", "falta"]
    assert (t.t_muerto, t.horas_revisar) == (107, 5)
    assert t.moldes == 1031 and t.meta_capturada == 1560
    assert round(t.cumplimiento, 1) == 66.1 and t.estado == "rojo"
    assert {f.estado for f in t.filas} == {"rojo"}   # la mejor hora da 165 de 195 (84.6 %): rojo con objetivo 90 y banda 5
    # Los acumulados (23 + 97 no planificado, 25 planificado) entran al total aunque no tengan hora.
    assert (t.no_planificado, t.planificado, t.por_asignar) == (163, 37, 145)
    assert t.peor_hora.rango == "07:00–08:00"
    assert t.filas[2].acum_real == 417 and t.filas[2].acum_meta == 585


def test_asignar_acumulado_cuadra_la_hora(sesion, turno1):
    horas.guardar_moldes(sesion, turno1, MOLDES_1SEP)
    hornos = _acumulado(sesion, turno1, "Hornos")
    horas.asignar(sesion, _recargar(sesion, turno1), {"evento_id": str(hornos.id), "hora": "1200", "minutos": "35"})
    t = horas.tablero(sesion, _recargar(sesion, turno1))
    h12 = t.filas[6]
    assert (h12.no_planificado, h12.t_muerto, h12.revisar) == (35, 0, None)
    assert h12.paros[0].modo == "acumulado" and h12.paros[0].causa == "Hornos"
    assert t.por_asignar == 110 and t.no_planificado == 163   # el total del turno no cambia
    assert next(a for a in t.acumulados if a.causa == "Hornos").asignaciones[0][1:] == ("12:00–13:00", 35)


def test_asignar_de_mas_en_una_hora_se_marca(sesion, turno1):
    horas.guardar_moldes(sesion, turno1, MOLDES_1SEP)
    hornos = _acumulado(sesion, turno1, "Hornos")
    horas.asignar(sesion, _recargar(sesion, turno1), {"evento_id": str(hornos.id), "hora": "1000", "minutos": "30"})
    h10 = horas.tablero(sesion, _recargar(sesion, turno1)).filas[4]
    assert (h10.t_muerto, h10.revisar) == (-28, "sobra")   # 165 moldes no caben en 23 min sin paro


def test_misma_hora_se_suma(sesion, turno1):
    hornos = _acumulado(sesion, turno1, "Hornos")
    for m in ("20", "15"):
        horas.asignar(sesion, _recargar(sesion, turno1), {"evento_id": str(hornos.id), "hora": "1200", "minutos": m})
    e = _acumulado(sesion, turno1, "Hornos")
    assert [(a.intervalo_inicio, a.minutos) for a in e.asignaciones] == [(datetime(2026, 9, 1, 12, 0), 35)]


@pytest.mark.parametrize("causa, hora, minutos, mensaje", [
    ("Hornos", "0700", "40", "En 07:00–08:00 solo quedan 32 min sin paro"),
    ("Inspección de molde", "1200", "30", "Solo quedan 23 min por asignar de Inspección de molde"),
    ("Hornos", "1200", "", "Escribe los minutos"),
    ("Hornos", "1200", "0", "mayores que cero"),
    ("Hornos", "1200", "7.5", "sin decimales"),
    ("Hornos", "1430", "10", "Elige la hora"),
])
def test_validaciones_de_asignacion(sesion, turno1, causa, hora, minutos, mensaje):
    e = _acumulado(sesion, turno1, causa)
    with pytest.raises(cap.CapturaInvalida, match=mensaje):
        horas.asignar(sesion, _recargar(sesion, turno1), {"evento_id": str(e.id), "hora": hora, "minutos": minutos})


def test_solo_se_asignan_acumulados(sesion, turno1):
    con_hora = next(e for e in turno1.paros if e.modo == "con_hora")
    with pytest.raises(cap.CapturaInvalida, match="Elige el paro acumulado"):
        horas.asignar(sesion, turno1, {"evento_id": str(con_hora.id), "hora": "0600", "minutos": "5"})


def test_devolver_regresa_a_por_asignar(sesion, turno1):
    hornos = _acumulado(sesion, turno1, "Hornos")
    a = horas.asignar(sesion, _recargar(sesion, turno1), {"evento_id": str(hornos.id), "hora": "1200", "minutos": "35"})
    horas.devolver(sesion, _recargar(sesion, turno1), a.id)
    assert horas.tablero(sesion, _recargar(sesion, turno1)).por_asignar == 145
    with pytest.raises(LookupError):
        horas.devolver(sesion, _recargar(sesion, turno1), a.id)


def test_paro_con_hora_no_cabe_en_hora_llena(sesion, causas, turno1):
    hornos = _acumulado(sesion, turno1, "Hornos")
    horas.asignar(sesion, _recargar(sesion, turno1), {"evento_id": str(hornos.id), "hora": "1200", "minutos": "45"})
    with pytest.raises(cap.CapturaInvalida, match="ya hay 45 min de acumulados asignados; con este paro esa hora sumaría 65 min de 60"):
        paros.agregar(sesion, paros.cargar(sesion, turno1.id), _datos(causas, "con_hora", "12:10", "12:30", "", "Hornos"))
    paros.agregar(sesion, paros.cargar(sesion, turno1.id), _datos(causas, "con_hora", "12:10", "12:25", "", "Hornos"))


# ---------------------------------------------------------------- moldes por hora


def test_moldes_vacio_borra_la_captura(sesion, turno1):
    horas.guardar_moldes(sesion, turno1, {"h0600": "160", "h0700": "1,00"})
    horas.guardar_moldes(sesion, _recargar(sesion, turno1), {"h0600": "", "h0700": "100"})
    filas = sesion.scalars(select(ProduccionHora)).all()
    assert [(h.inicio.hour, h.moldes) for h in filas] == [(7, 100)]


@pytest.mark.parametrize("valor, mensaje", [
    ("-5", "no pueden ser negativos"),
    ("12.5", "sin decimales"),
    ("diez", "número entero"),
    ("1600", "como máximo unos 264"),
])
def test_moldes_invalidos_no_guardan_nada(sesion, turno1, valor, mensaje):
    with pytest.raises(cap.CapturaInvalida, match=mensaje):
        horas.guardar_moldes(sesion, turno1, {"h0600": "160", "h0700": valor})
    sesion.rollback()
    assert sesion.scalar(select(ProduccionHora)) is None


def test_suma_por_hora_contra_captura(sesion, turno1):
    sesion.add(NumeroParte(codigo="2002475", modelo="Soporte", impresiones=6))
    sesion.commit()
    cap.agregar_parte(sesion, cap.obtener(sesion, turno1.id), {"codigo": "2002475", "moldes_vaciados": "1017",
                                                                "moldes_no_vaciados": "14"})
    horas.guardar_moldes(sesion, _recargar(sesion, turno1), MOLDES_1SEP)
    assert horas.tablero(sesion, _recargar(sesion, turno1)).cuadra is True
    horas.guardar_moldes(sesion, _recargar(sesion, turno1), {"h1300": "130"})
    t = horas.tablero(sesion, _recargar(sesion, turno1))
    assert (t.cuadra, t.moldes, t.producidos_captura) == (False, 1029, 1031)   # vaciados + no vaciados


# ---------------------------------------------------------------- ritmo del turno


def test_ritmo_del_turno_mueve_metas_y_t_muerto(sesion, turno1):
    horas.guardar_moldes(sesion, turno1, MOLDES_1SEP)
    horas.fijar_ritmo(sesion, _recargar(sesion, turno1), "210")
    r = _recargar(sesion, turno1)
    t = horas.tablero(sesion, r)
    assert (t.ritmo, t.ritmo_config, round(t.ciclo_s, 2)) == (210, 195, 17.14)
    assert t.filas[0].meta == 210 and t.meta_turno == 1680
    assert t.filas[2].t_muerto == dh.redondear(60 - 157 * 60 / 210) == 15
    assert cap.resumen(sesion, cap.obtener(sesion, r.id)).meta_ritmo == 1680
    b = sesion.scalar(select(Bitacora).where(Bitacora.tabla == "registro_turno"))
    assert (b.antes, b.despues) == ({"ritmo_moldes_h": 195}, {"ritmo_moldes_h": 210})
    horas.fijar_ritmo(sesion, r, "210")   # sin cambio: no deja otra entrada
    assert len(sesion.scalars(select(Bitacora).where(Bitacora.tabla == "registro_turno")).all()) == 1


@pytest.mark.parametrize("valor", ["189", "221", "205.5", "rápido"])
def test_ritmo_fuera_de_rango(sesion, turno1, valor):
    with pytest.raises(cap.CapturaInvalida, match="entero entre 190 y 220"):
        horas.fijar_ritmo(sesion, turno1, valor)


def test_turno_cerrado_no_se_edita(sesion, turno1):
    turno1.estado = "cerrado"
    sesion.commit()
    for accion in (lambda r: horas.guardar_moldes(sesion, r, {"h0600": "160"}),
                   lambda r: horas.fijar_ritmo(sesion, r, "200")):
        with pytest.raises(cap.CapturaInvalida, match="cerrado"):
            accion(_recargar(sesion, turno1))


def test_turnos_del_dia(sesion, causas):
    r = _abrir(sesion, clave="2")
    dia = horas.turnos_del_dia(sesion, r.fecha_produccion)
    assert [(t.clave, rid) for t, rid in dia] == [("1", None), ("2", r.id), ("3", None)]


# ---------------------------------------------------------------- pantalla


@pytest.fixture
def turno_en_pantalla(cliente):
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
    rid = int(url.rsplit("/", 1)[1])
    cliente.post(f"{url}/paros", data={"modo": "acumulado", "minutos": "97", "causa_id": str(causa_id),
                                       "observaciones": "baja potencia"})
    return rid, causa_id, turno_id


def test_pantalla_hora_x_hora(cliente, turno_en_pantalla):
    rid, causa_id, turno_id = turno_en_pantalla
    base = f"/horaxhora/{rid}"
    texto = cliente.get(base).text
    assert "Hora × hora · 1° turno, 1 sep 2026" in texto
    assert texto.count('class="fila-hora" id="h') == 8
    assert 'href="/horaxhora"' in texto and 'aria-current="page" class="nav-item activa">Hora × hora' in texto

    r = cliente.post(f"{base}/moldes", data=MOLDES_1SEP, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("#horas")
    r = cliente.post(f"{base}/moldes", data={"h0600": "1600"})
    assert r.status_code == 400 and "como máximo unos 264" in r.text and 'value="1600"' in r.text

    with cliente.app.state.fabrica() as s:
        eid = s.scalar(select(EventoParo.id))
    r = cliente.post(f"{base}/asignar", data={"evento_id": str(eid), "hora": "1200", "minutos": "35"},
                     follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("#acumulados")
    r = cliente.post(f"{base}/asignar", data={"evento_id": str(eid), "hora": "1200", "minutos": "30"})
    assert r.status_code == 400 and "solo quedan 25 min sin paro" in r.text

    texto = cliente.get(base).text
    assert "62 min por asignar" in texto
    assert "35 min" in texto and "Devolver" in texto

    r = cliente.post(f"{base}/ritmo", data={"ritmo": "230"})
    assert r.status_code == 400 and "entre 190 y 220" in r.text and 'value="230"' in r.text
    cliente.post(f"{base}/ritmo", data={"ritmo": "200"})
    assert "ritmo 200 moldes/h" in cliente.get(base).text
    assert "meta por ritmo: 1,600 moldes (200 moldes/h)" in cliente.get(f"/captura/{rid}").text


def test_registrar_paro_desde_la_hora(cliente, turno_en_pantalla):
    rid, causa_id, _ = turno_en_pantalla
    base = f"/horaxhora/{rid}"
    texto = cliente.get(f"{base}?registrar=0700").text
    assert "Nuevo paro en 07:00–08:00" in texto and 'name="inicio" inputmode="numeric" maxlength="5" placeholder="HH:MM" value="07:00"' in texto
    r = cliente.post(f"{base}/paros", data={"hora": "0700", "inicio": "07:22", "fin": "07:50", "causa_id": str(causa_id),
                                            "observaciones": "falta metal x 3 hornos"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("#h0700")
    r = cliente.post(f"{base}/paros", data={"hora": "0700", "inicio": "07:40", "fin": "08:10", "causa_id": str(causa_id)})
    assert r.status_code == 400 and "Se encima con el paro de 07:22–07:50" in r.text
    assert "Nuevo paro en 07:00–08:00" in r.text and 'value="08:10"' in r.text
    texto = cliente.get(base).text
    assert "falta metal x 3 hornos" in texto and "28 min" in texto


def test_buscar_turno(cliente, turno_en_pantalla):
    rid, _, turno_id = turno_en_pantalla
    r = cliente.get(f"/horaxhora?fecha=2026-09-01&turno_id={turno_id}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/horaxhora/{rid}"
    r = cliente.get(f"/horaxhora?fecha=2026-09-02&turno_id={turno_id}")
    assert r.status_code == 400 and "no está abierto" in r.text
    assert f'href="/horaxhora/{rid}"' in cliente.get("/horaxhora").text
