"""Captura, parte 1. Los números son los del REPORTE de septiembre, 1 sep 2026, 1° turno."""

from datetime import date, datetime

import pytest
from sqlalchemy import select

from amsa_ht.db.modelos import NumeroParte, ProduccionParte, RegistroTurno, Turno
from amsa_ht.dominio import produccion as prod
from amsa_ht.servicios import captura as cap

PARTES = [("10158587", "Diff case rough 287", 6), ("2002475", "P/E TRAC LOOK", 6), ("2023388", "C/B 388", 3)]
# código, programados, vaciados, no vaciados, desecho corazón (filas 14–16 de la hoja "1")
TURNO_1 = [("10158587", 624, 407, 1, 9), ("2002475", 791, 516, 7, 4), ("2023388", 145, 94, 6, 13)]


@pytest.fixture
def con_partes(sesion):
    sesion.add_all(NumeroParte(codigo=c, modelo=m, impresiones=i) for c, m, i in PARTES)
    sesion.commit()
    return sesion


def _id_turno(sesion, clave):
    return sesion.scalar(select(Turno.id).where(Turno.clave == clave))


def _datos(prog, vac, novac, des, codigo=""):
    return {"codigo": codigo, "moldes_programados": str(prog), "moldes_vaciados": str(vac),
            "moldes_no_vaciados": str(novac), "desecho_corazon": str(des)}


# ---------------------------------------------------------------- dominio


def test_calculos_de_produccion():
    assert prod.producidos(407, 1) == 408
    assert prod.piezas_vaciadas(407, 6) == 2442                    # col. U del reporte
    assert round(prod.eficiencia_moldeo(407, 1), 2) == 99.75       # col. AA
    assert prod.eficiencia_moldeo(0, 0) is None
    assert prod.cumplimiento(1017, None) is None


@pytest.mark.parametrize("valor, estado", [(92, "verde"), (90, "verde"), (86, "ambar"), (85, "ambar"), (84.9, "rojo"), (None, None)])
def test_semaforo(valor, estado):
    assert prod.estado_semaforo(valor, 90, 5) == estado


# ---------------------------------------------------------------- turno sugerido y abrir


@pytest.mark.parametrize("ahora, fecha, clave", [
    (datetime(2026, 9, 1, 6, 0), date(2026, 9, 1), "1"),
    (datetime(2026, 9, 1, 13, 59), date(2026, 9, 1), "1"),
    (datetime(2026, 9, 1, 15, 0), date(2026, 9, 1), "2"),
    (datetime(2026, 9, 4, 21, 45), date(2026, 9, 4), "3"),   # viernes 21:45 → 3° del viernes
    (datetime(2026, 9, 5, 5, 30), date(2026, 9, 4), "3"),    # sábado 05:30 → sigue siendo el 3° del viernes
])
def test_turno_sugerido(sesion, ahora, fecha, clave):
    f, t = cap.turno_sugerido(sesion, ahora)
    assert (f, t.clave) == (fecha, clave)


def test_abrir_turno_no_duplica(sesion):
    t1 = _id_turno(sesion, "1")
    a = cap.abrir_turno(sesion, "2026-09-01", str(t1), "CESAR", hoy=date(2026, 9, 1))
    b = cap.abrir_turno(sesion, "2026-09-01", str(t1), "", hoy=date(2026, 9, 1))
    assert a.id == b.id and b.team_leader == "CESAR" and b.horas_disponibles == 8.0
    assert len(list(sesion.scalars(select(RegistroTurno)))) == 1


@pytest.mark.parametrize("fecha, turno, mensaje", [
    ("", "1", "fecha"),
    ("2026-09-02", "1", "futura"),
    ("2026-09-01", "99", "turno"),
])
def test_abrir_turno_invalido(sesion, fecha, turno, mensaje):
    with pytest.raises(cap.CapturaInvalida, match=mensaje):
        cap.abrir_turno(sesion, fecha, turno, hoy=date(2026, 9, 1))


# ---------------------------------------------------------------- producción por número de parte


@pytest.fixture
def registro(con_partes):
    return cap.abrir_turno(con_partes, "2026-09-01", str(_id_turno(con_partes, "1")), "CESAR", hoy=date(2026, 9, 1))


def test_resumen_como_el_reporte(con_partes, registro):
    for codigo, prog, vac, novac, des in TURNO_1:
        cap.agregar_parte(con_partes, registro, _datos(prog, vac, novac, des, codigo))
    res = cap.resumen(con_partes, cap.obtener(con_partes, registro.id))
    assert (res.programados, res.vaciados, res.no_vaciados, res.producidos) == (1560, 1017, 14, 1031)
    assert res.piezas == 5820 and res.desecho == 26                 # U23 y X23 del reporte
    assert round(res.eficiencia, 2) == 98.64                        # ponderado por moldes
    assert round(res.cumplimiento, 1) == 65.2 and res.estado_cumplimiento == "rojo"
    assert res.meta_ritmo == 1560
    assert res.paro_equipo_min == 4                                  # 14 no vaciados × 18.5 s = 4.3 min


def test_acepta_codigo_con_modelo_del_catalogo(con_partes, registro):
    cap.agregar_parte(con_partes, registro, _datos(145, 94, 6, 13, "2023388 — C/B 388"))
    assert con_partes.scalar(select(ProduccionParte.moldes_vaciados)) == 94


@pytest.mark.parametrize("datos, mensaje", [
    (_datos(10, 5, 0, 0, ""), "Elige el número de parte"),
    (_datos(10, 5, 0, 0, "999"), "No existe el número de parte «999»"),
    (_datos(10, "", 0, 0, "2023388"), "Escribe los moldes vaciados"),
    (_datos(10, -3, 0, 0, "2023388"), "no puede ser negativo"),
    (_datos(10, 4.5, 0, 0, "2023388"), "entero"),
    (_datos(10, "abc", 0, 0, "2023388"), "debe ser un número"),
])
def test_validaciones_al_agregar(con_partes, registro, datos, mensaje):
    with pytest.raises(cap.CapturaInvalida, match=mensaje):
        cap.agregar_parte(con_partes, registro, datos)


def test_no_repite_numero_de_parte(con_partes, registro):
    cap.agregar_parte(con_partes, registro, _datos(145, 94, 6, 13, "2023388"))
    with pytest.raises(cap.CapturaInvalida, match="ya está en este turno"):
        cap.agregar_parte(con_partes, cap.obtener(con_partes, registro.id), _datos(1, 1, 0, 0, "2023388"))


def test_editar_y_quitar(con_partes, registro):
    fila = cap.agregar_parte(con_partes, registro, _datos(145, 94, 6, 13, "2023388"))
    r = cap.obtener(con_partes, registro.id)
    cap.actualizar_parte(con_partes, r, fila.id, _datos("", 100, 0, 0))
    assert (fila.moldes_programados, fila.moldes_vaciados) == (None, 100)
    cap.borrar_parte(con_partes, cap.obtener(con_partes, registro.id), fila.id)
    assert con_partes.scalar(select(ProduccionParte)) is None


def test_turno_cerrado_no_se_edita(con_partes, registro):
    registro.estado = "cerrado"
    con_partes.commit()
    with pytest.raises(cap.CapturaInvalida, match="cerrado"):
        cap.agregar_parte(con_partes, cap.obtener(con_partes, registro.id), _datos(1, 1, 0, 0, "2023388"))


# ---------------------------------------------------------------- pantalla


@pytest.fixture
def cliente_con_partes(cliente):
    with cliente.app.state.fabrica() as s:
        s.add_all(NumeroParte(codigo=c, modelo=m, impresiones=i) for c, m, i in PARTES)
        s.commit()
    return cliente


def _abrir(cliente, fecha="2026-09-01", clave="1"):
    with cliente.app.state.fabrica() as s:
        turno_id = _id_turno(s, clave)
    r = cliente.post("/captura/abrir", data={"fecha": fecha, "turno_id": str(turno_id), "team_leader": "CESAR"},
                     follow_redirects=False)
    assert r.status_code == 303
    return r.headers["location"]


def test_pantalla_elegir_turno(cliente):
    texto = cliente.get("/captura").text
    assert "Abrir turno" in texto and 'aria-current="page"' in texto
    assert "Todavía no hay turnos capturados" in texto


def test_flujo_completo_en_pantalla(cliente_con_partes):
    c = cliente_con_partes
    url = _abrir(c)
    for codigo, prog, vac, novac, des in TURNO_1:
        r = c.post(f"{url}/partes", data=_datos(prog, vac, novac, des, codigo), follow_redirects=False)
        assert r.status_code == 303
    texto = c.get(url).text
    assert "1,017" in texto and "5,820" in texto and "98.6 %" in texto and "65.2 %" in texto
    assert "Fuera de meta" in texto
    assert "CESAR" in texto
    assert "1,017" in c.get("/captura").text  # aparece en turnos recientes


def test_error_se_muestra_en_pantalla(cliente_con_partes):
    url = _abrir(cliente_con_partes)
    r = cliente_con_partes.post(f"{url}/partes", data=_datos(1, 1, 0, 0, "999"))
    assert r.status_code == 400
    assert "No existe el número de parte «999»" in r.text
    assert 'value="999"' in r.text  # conserva lo que se escribió


def test_fecha_futura_en_pantalla(cliente):
    with cliente.app.state.fabrica() as s:
        turno_id = _id_turno(s, "1")
    r = cliente.post("/captura/abrir", data={"fecha": "2999-01-01", "turno_id": str(turno_id), "team_leader": ""})
    assert r.status_code == 400 and "fecha futura" in r.text


def test_turno_inexistente(cliente):
    assert cliente.get("/captura/9999").status_code == 404


def test_guardar_datos_del_turno(cliente_con_partes):
    url = _abrir(cliente_con_partes)
    cliente_con_partes.post(f"{url}/datos", data={"team_leader": "JORGE", "opero": "no"})
    texto = cliente_con_partes.get(url).text
    assert 'value="JORGE"' in texto
    assert 'value="no" checked' in texto
