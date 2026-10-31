"""Cierre del turno, reapertura y corrección de programados. 1° turno del 1 sep 2026 (datos de test_captura,
test_paros y test_horas)."""

import pytest
from sqlalchemy import select

from amsa_ht.db.modelos import Bitacora, NumeroParte, RegistroTurno, Turno, Usuario
from amsa_ht.servicios import captura as cap
from amsa_ht.servicios import cierre, horas, paros, usuarios
from conftest import ADMIN
from test_captura import PARTES, TURNO_1
from test_captura import _datos as _parte
from test_horas import MOLDES_1SEP
from test_paros import PAROS_1SEP, _abrir, _datos, causas  # noqa: F401  (causas es fixture)


@pytest.fixture
def personas(sesion):
    admin = usuarios.crear_primer_admin(sesion, ADMIN)
    calidad = usuarios.crear(sesion, {"nombre": "Ana Calidad", "usuario": "ana.calidad", "rol": "calidad",
                                      "contrasena": "temporal-123"}, admin.id)
    sup = usuarios.crear(sesion, {"nombre": "Juan Supervisor", "usuario": "juan.sup", "rol": "supervisor",
                                  "contrasena": "temporal-123"}, admin.id)
    return {k: usuarios.actual(u) for k, u in (("admin", admin), ("calidad", calidad), ("supervisor", sup))}


@pytest.fixture
def turno(sesion, causas):
    sesion.add_all(NumeroParte(codigo=c, modelo=m, impresiones=i) for c, m, i in PARTES)
    sesion.commit()
    r = _abrir(sesion)
    for codigo, prog, vac, novac, des in TURNO_1:
        cap.agregar_parte(sesion, cap.obtener(sesion, r.id), _parte(prog, vac, novac, des, codigo))
    for p in PAROS_1SEP:
        paros.agregar(sesion, paros.cargar(sesion, r.id), _datos(causas, *p))
    horas.guardar_moldes(sesion, horas.cargar(sesion, r.id), MOLDES_1SEP)
    return r.id


def _asignar_todo(sesion, rid):
    for causa, hora, minutos in (("Inspección de molde", "1100", 23), ("Pruebas ingeniería", "1200", 25),
                                 ("Hornos", "1200", 35), ("Hornos", "0800", 37), ("Hornos", "0900", 25)):
        r = horas.cargar(sesion, rid)
        e = next(x for x in r.paros if x.modo == "acumulado" and x.causa.nombre == causa)
        horas.asignar(sesion, r, {"evento_id": str(e.id), "hora": hora, "minutos": str(minutos)})


# ---------------------------------------------------------------- revisión


def test_acumulados_sin_hora_impiden_cerrar(sesion, turno, personas):
    rev = cierre.revisar(sesion, turno)
    assert rev.pendientes == ["Asigna a una hora los 145 min de paros acumulados (Hora × hora)."]
    with pytest.raises(cap.CapturaInvalida, match="Antes de cerrar: Asigna a una hora los 145 min"):
        cierre.cerrar(sesion, turno, personas["supervisor"].id)


def test_faltan_produccion_o_programados(sesion, causas):
    sesion.add_all(NumeroParte(codigo=c, modelo=m, impresiones=i) for c, m, i in PARTES)
    sesion.commit()
    r = _abrir(sesion)
    assert cierre.revisar(sesion, r.id).pendientes == ["Captura la producción por número de parte."]
    cap.agregar_parte(sesion, cap.obtener(sesion, r.id), _parte("", 94, 6, 13, "2023388"))
    rev = cierre.revisar(sesion, r.id)
    assert rev.pendientes == ["Faltan moldes programados en 2023388."]
    assert "No se capturó el Hora × hora." in rev.avisos


def test_cerrar_con_avisos_pide_confirmar(sesion, turno, personas):
    _asignar_todo(sesion, turno)
    rev = cierre.revisar(sesion, turno)
    assert rev.puede_cerrar and rev.avisos == ["4 horas con T. muerto x operación por revisar."]   # 08, 09 y 12 de más; 13 por registrar
    with pytest.raises(cap.CapturaInvalida, match="marca «Cierro el turno con estos avisos»"):
        cierre.cerrar(sesion, turno, personas["supervisor"].id)
    r = cierre.cerrar(sesion, turno, personas["supervisor"].id, confirmar=True)
    assert (r.estado, r.cerrado_por_id) == ("cerrado", personas["supervisor"].id) and r.cerrado_en
    b = sesion.scalar(select(Bitacora).where(Bitacora.tabla == "registro_turno"))
    assert b.despues == {"estado": "cerrado", "programados": 1560, "vaciados": 1017, "no_vaciados": 14,
                         "paros_min": 200, "avisos": rev.avisos}
    with pytest.raises(cap.CapturaInvalida, match="ya está cerrado"):
        cierre.cerrar(sesion, turno, personas["supervisor"].id, confirmar=True)


def test_cerrado_nadie_edita(sesion, turno, personas, causas):
    _asignar_todo(sesion, turno)
    cierre.cerrar(sesion, turno, personas["admin"].id, confirmar=True)
    for accion in (lambda: cap.agregar_parte(sesion, cap.obtener(sesion, turno), _parte(1, 1, 0, 0, "10158587")),
                   lambda: paros.agregar(sesion, paros.cargar(sesion, turno), _datos(causas, "acumulado", "", "", "5", "Hornos")),
                   lambda: horas.guardar_moldes(sesion, horas.cargar(sesion, turno), {"h0600": "1"})):
        with pytest.raises(cap.CapturaInvalida, match="Calidad o Admin pueden reabrirlo con motivo"):
            accion()


def test_turno_que_no_opero_cierra_sin_produccion(sesion, causas, personas):
    r = _abrir(sesion, clave="2")
    cap.actualizar_datos(sesion, r, "", opero=False)
    assert cierre.revisar(sesion, r.id).pendientes == [] and cierre.revisar(sesion, r.id).avisos == []
    assert cierre.cerrar(sesion, r.id, personas["supervisor"].id).estado == "cerrado"


# ---------------------------------------------------------------- reabrir


def test_reabrir_solo_calidad_o_admin_con_motivo(sesion, turno, personas):
    _asignar_todo(sesion, turno)
    cierre.cerrar(sesion, turno, personas["supervisor"].id, confirmar=True)
    with pytest.raises(cap.CapturaInvalida, match="Solo Calidad o Admin reabren"):
        cierre.reabrir(sesion, turno, personas["supervisor"], "corregir paro")
    with pytest.raises(cap.CapturaInvalida, match="Escribe el motivo"):
        cierre.reabrir(sesion, turno, personas["calidad"], "  ok ")
    r = cierre.reabrir(sesion, turno, personas["calidad"], "Falta un paro de Hornos a las 08:00")
    assert (r.estado, r.cerrado_por_id, r.cerrado_en) == ("borrador", None, None)
    assert [m.que for m in cierre.historial(sesion, r)][:2] == [
        "Reabrió el turno", "Cerró el turno · 1,017 vaciados, 200 min de paro"]
    with pytest.raises(cap.CapturaInvalida, match="no está cerrado"):
        cierre.reabrir(sesion, turno, personas["calidad"], "otra vez sin cierre")


# ---------------------------------------------------------------- programados


def test_supervisor_no_cambia_programados_ya_capturados(sesion, turno):
    r = cap.obtener(sesion, turno)
    fila = next(p for p in r.produccion if p.numero_parte.codigo == "10158587")
    with pytest.raises(cap.CapturaInvalida, match="solo Calidad o Admin los corrigen"):
        cap.actualizar_parte(sesion, r, fila.id, _parte(500, 407, 1, 9))
    sesion.rollback()
    datos = _parte(624, 410, 1, 9)
    cap.actualizar_parte(sesion, cap.obtener(sesion, turno), fila.id, datos)      # mismo valor: pasa
    del datos["moldes_programados"]                                                # campo deshabilitado en pantalla
    cap.actualizar_parte(sesion, cap.obtener(sesion, turno), fila.id, datos)
    assert sesion.get(type(fila), fila.id).moldes_programados == 624


def test_calidad_corrige_programados_aunque_este_cerrado(sesion, turno, personas):
    _asignar_todo(sesion, turno)
    cierre.cerrar(sesion, turno, personas["supervisor"].id, confirmar=True)
    fila = next(p for p in cap.obtener(sesion, turno).produccion if p.numero_parte.codigo == "10158587")
    for quien, valor, motivo, mensaje in ((personas["supervisor"], "600", "cambio de programa", "Solo Calidad o Admin"),
                                          (personas["calidad"], "600", "", "Escribe el motivo"),
                                          (personas["calidad"], "624", "cambio de programa", "ya son 624"),
                                          (personas["calidad"], "-1", "cambio de programa", "no puede ser negativo")):
        with pytest.raises(cap.CapturaInvalida, match=mensaje):
            cierre.corregir_programados(sesion, turno, fila.id, valor, motivo, quien)
        sesion.rollback()
    cierre.corregir_programados(sesion, turno, fila.id, "600", "Planeación bajó el programa a 600", personas["calidad"])
    res = cap.resumen(sesion, cap.obtener(sesion, turno))
    assert res.programados == 1536 and round(res.cumplimiento, 1) == 66.2          # 1,017 ÷ 1,536: se recalcula solo
    b = sesion.scalar(select(Bitacora).where(Bitacora.tabla == "produccion_parte"))
    assert (b.antes["moldes_programados"], b.despues["moldes_programados"], b.usuario_id) == (624, 600, personas["calidad"].id)
    m = cierre.historial(sesion, cap.obtener(sesion, turno))[0]
    assert (m.quien, m.que, m.motivo) == ("Ana Calidad", "Programados de 10158587: 624 → 600",
                                          "Planeación bajó el programa a 600")


# ---------------------------------------------------------------- pantalla


def _entrar(cliente, usuario, contrasena="temporal-123"):
    cliente.post("/salir")
    cliente.post("/entrar", data={"usuario": usuario, "contrasena": contrasena})
    cliente.post("/cuenta/contrasena", data={"actual": contrasena, "nueva": "clave-propia-1", "confirmar": "clave-propia-1"})


def test_cerrar_y_reabrir_en_pantalla(cliente):
    with cliente.app.state.fabrica() as s:
        turno_id = s.scalar(select(Turno.id).where(Turno.clave == "1"))
        s.add(NumeroParte(codigo="2023388", modelo="C/B 388", impresiones=3))
        s.commit()
    url = cliente.post("/captura/abrir", data={"fecha": "2026-09-01", "turno_id": str(turno_id)},
                       follow_redirects=False).headers["location"]
    cliente.post(f"{url}/partes", data=_parte(145, 94, 6, 13, "2023388"))
    texto = cliente.get(url).text
    assert 'disabled title="Ya capturados: los corrige Calidad o Admin, con motivo"' in texto
    assert "No se capturó el Hora × hora." in texto and "Cierro el turno con estos avisos" in texto

    r = cliente.post(f"{url}/cerrar", data={})
    assert r.status_code == 400 and "Revisa los avisos" in r.text
    r = cliente.post(f"{url}/cerrar", data={"confirmar": "si"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("#cierre")
    texto = cliente.get(url).text
    assert "Cerrado por Admin de prueba" in texto and "Reabrir turno" in texto and "Cerró el turno" in texto

    rid = int(url.rsplit("/", 1)[1])
    with cliente.app.state.fabrica() as s:
        pid = s.scalar(select(RegistroTurno).where(RegistroTurno.id == rid)).produccion[0].id
    r = cliente.post(f"{url}/programados", data={"produccion_id": str(pid), "valor": "150", "motivo": "x"})
    assert r.status_code == 400 and "Escribe el motivo" in r.text and 'value="150"' in r.text
    r = cliente.post(f"{url}/programados", data={"produccion_id": str(pid), "valor": "150", "motivo": "Ajuste de Planeación"},
                     follow_redirects=False)
    assert r.status_code == 303
    assert "Programados de 2023388: 145 → 150" in cliente.get(url).text

    r = cliente.post(f"{url}/reabrir", data={"motivo": "Falta un paro de Hornos"}, follow_redirects=False)
    assert r.status_code == 303
    assert "Reabrió el turno" in cliente.get(url).text and "Cerrar turno" in cliente.get(url).text


def test_supervisor_no_reabre_ni_corrige(cliente):
    with cliente.app.state.fabrica() as s:
        admin_id = s.scalar(select(Usuario.id))
        usuarios.crear(s, {"nombre": "Juan Supervisor", "usuario": "juan.sup", "rol": "supervisor",
                           "contrasena": "temporal-123"}, admin_id)
        turno_id = s.scalar(select(Turno.id).where(Turno.clave == "2"))
    url = cliente.post("/captura/abrir", data={"fecha": "2026-09-01", "turno_id": str(turno_id)},
                       follow_redirects=False).headers["location"]
    cliente.post(f"{url}/datos", data={"team_leader": "", "opero": "no"})
    _entrar(cliente, "juan.sup")
    assert cliente.post(f"{url}/cerrar", data={}, follow_redirects=False).status_code == 303   # el supervisor sí cierra
    texto = cliente.get(url).text
    assert "Cerrado por Juan Supervisor" in texto and "Reabrir turno" not in texto and "Corregir programados" not in texto
    assert cliente.post(f"{url}/reabrir", data={"motivo": "quiero editar"}).status_code == 403
    assert cliente.post(f"{url}/programados", data={"produccion_id": "1", "valor": "1", "motivo": "cambio"}).status_code == 403
