"""Categoría del área con fecha de vigencia: un cambio no reclasifica los turnos anteriores a su fecha."""

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from amsa_ht.db.modelos import AreaParo, Bitacora, CategoriaArea, Usuario
from amsa_ht.servicios import catalogo_paros as cp
from amsa_ht.servicios import categorias as catg
from amsa_ht.servicios import horas, paros, usuarios
from test_paros import _abrir, _datos, causas  # noqa: F401  (causas es fixture)

HOY = date(2026, 11, 5)


def _area(sesion, nombre) -> AreaParo:
    return sesion.scalar(select(AreaParo).where(AreaParo.nombre == nombre))


def _cambio(sesion, area, categoria, desde, motivo="Acuerdo de la revisión mensual de EGP", **kw):
    datos = {"area_id": str(_area(sesion, area).id), "categoria": categoria, "vigente_desde": desde.isoformat(),
             "motivo": motivo, **kw}
    return catg.programar(sesion, datos, None, hoy=HOY)


def _turno_con_paro(sesion, causas, fecha, causa="Inspección de molde", minutos="23", clave="1"):
    r = _abrir(sesion, clave=clave, fecha=fecha.isoformat())
    paros.agregar(sesion, paros.cargar(sesion, r.id), _datos(causas, "acumulado", "", "", minutos, causa))
    return r.id


# ---------------------------------------------------------------- vigencia


def test_un_cambio_aplica_desde_su_fecha(sesion, causas):
    calidad = _area(sesion, "Calidad").id
    _cambio(sesion, "Calidad", "planificado", date(2026, 12, 1))
    assert catg.categorias_vigentes(sesion, date(2026, 11, 30))[calidad] == "no_planificado"
    assert catg.categorias_vigentes(sesion, date(2026, 12, 1))[calidad] == "planificado"
    e = next(x for x in catg.estado(sesion, HOY) if x.nombre == "Calidad")
    assert (e.origen, e.hoy, e.proximo.vigente_desde, e.proximo.categoria) == (
        "no_planificado", "no_planificado", date(2026, 12, 1), "planificado")
    _cambio(sesion, "Calidad", "no_planificado", date(2027, 1, 1), motivo="Se regresa como estaba")
    assert catg.categorias_vigentes(sesion, date(2027, 1, 15))[calidad] == "no_planificado"


@pytest.mark.parametrize("area, categoria, desde, motivo, mensaje", [
    ("Moldes no vaciados", "planificado", "2026-12-01", "motivo largo", "no cambia de categoría"),
    ("Calidad", "por_equipo", "2026-12-01", "motivo largo", "Elige la categoría"),
    ("Programado", "planificado", "2026-12-01", "motivo largo", "ya cuenta como Planificado"),
    ("Calidad", "planificado", "", "motivo largo", "Escribe la fecha"),
    ("Calidad", "planificado", "2026-12-01", "ok", "Escribe el motivo"),
])
def test_validaciones(sesion, causas, area, categoria, desde, motivo, mensaje):
    datos = {"area_id": str(_area(sesion, area).id), "categoria": categoria, "vigente_desde": desde, "motivo": motivo}
    with pytest.raises(catg.CategoriaInvalida, match=mensaje):
        catg.programar(sesion, datos, None, hoy=HOY)


def test_no_repite_fecha_ni_acepta_area_inexistente(sesion, causas):
    _cambio(sesion, "Calidad", "planificado", date(2026, 12, 1))
    with pytest.raises(catg.CategoriaInvalida, match="ya tiene un cambio desde el 01/12/2026"):
        _cambio(sesion, "Calidad", "no_planificado", date(2026, 12, 1))
    with pytest.raises(catg.CategoriaInvalida, match="Elige el área"):
        catg.programar(sesion, {"area_id": "999", "categoria": "planificado", "vigente_desde": "2026-12-01",
                                "motivo": "motivo largo"}, None, hoy=HOY)


# ---------------------------------------------------------------- turnos ya capturados


def test_retroactivo_pide_confirmar_y_solo_reclasifica_desde_la_fecha(sesion, causas):
    sep1 = _turno_con_paro(sesion, causas, date(2026, 9, 1))
    ago31 = _turno_con_paro(sesion, causas, date(2026, 8, 31), minutos="10")
    with pytest.raises(catg.CambioPorConfirmar,
                       match=r"reclasifica 1 turno ya capturado \(0 cerrados\) de No planificado a Planificado"):
        _cambio(sesion, "Calidad", "planificado", date(2026, 9, 1))
    _cambio(sesion, "Calidad", "planificado", date(2026, 9, 1), confirmar="si")

    r = paros.resumen(paros.cargar(sesion, sep1))
    assert (r.por_categoria["no_planificado"], r.por_categoria["planificado"]) == (0, 23)
    assert r.filas[0].categoria == "planificado"
    t = horas.tablero(sesion, horas.cargar(sesion, sep1))
    assert (t.no_planificado, t.planificado, t.por_asignar_p) == (0, 23, 23)
    anterior = paros.resumen(paros.cargar(sesion, ago31))           # antes de la fecha: sin cambio
    assert anterior.por_categoria["no_planificado"] == 10
    b = sesion.scalar(select(Bitacora).where(Bitacora.tabla == "categoria_area"))
    assert (b.antes["categoria"], b.despues["categoria"], b.despues["vigente_desde"]) == (
        "no_planificado", "planificado", "2026-09-01")


def test_retroactivo_sin_turnos_no_pide_confirmar(sesion, causas):
    _turno_con_paro(sesion, causas, date(2026, 9, 1))
    _cambio(sesion, "Calidad", "planificado", date(2026, 10, 1))     # no hay turnos desde el 1 oct
    assert sesion.scalar(select(CategoriaArea.categoria)) == "planificado"


def test_el_siguiente_cambio_limita_los_turnos_afectados(sesion, causas):
    _turno_con_paro(sesion, causas, date(2026, 9, 20))
    _cambio(sesion, "Calidad", "planificado", date(2026, 9, 10), confirmar="si")
    # Del 1 al 9 sep no hay turnos: el del 20 sep ya lo decide el cambio del 10 sep, así que no pide confirmar.
    _cambio(sesion, "Calidad", "planificado", date(2026, 9, 1), motivo="El acuerdo aplica desde el 1 sep")
    assert catg.turnos_afectados(sesion, _area(sesion, "Calidad").id, date(2026, 9, 1), date(2026, 9, 10)) == (0, 0)


def test_quitar_solo_lo_que_no_ha_entrado_en_vigor(sesion, causas):
    futuro = _cambio(sesion, "Calidad", "planificado", date(2026, 12, 1))
    vigente = _cambio(sesion, "Programado", "no_planificado", date(2026, 10, 1))
    with pytest.raises(catg.CategoriaInvalida, match="ya entró en vigor"):
        catg.quitar(sesion, vigente.id, None, hoy=HOY)
    catg.quitar(sesion, futuro.id, None, hoy=HOY)
    assert sesion.get(CategoriaArea, futuro.id) is None
    assert sesion.scalar(select(Bitacora).where(Bitacora.tabla == "categoria_area", Bitacora.accion == "baja"))
    with pytest.raises(LookupError):
        catg.quitar(sesion, futuro.id, None, hoy=HOY)


def test_catalogo_y_mover_causas_usan_la_categoria_de_hoy(sesion, causas):
    ayer = date.today() - timedelta(days=1)
    datos = {"area_id": str(_area(sesion, "Calidad").id), "categoria": "planificado",
             "vigente_desde": ayer.isoformat(), "motivo": "Calidad pasa a planificado"}
    catg.programar(sesion, datos, None)
    assert next(g for g in cp.catalogo(sesion) if g.nombre == "Calidad").categoria == "planificado"
    # Calidad (hoy planificado) → Programado (planificado): misma categoría, no pide motivo aunque tenga paros.
    insp = next(c for g in cp.catalogo(sesion) if g.nombre == "Calidad" for c in g.causas)
    _turno_con_paro(sesion, causas, date(2026, 9, 1), causa="Pruebas ingeniería")
    destino = next(u.valor for u in cp.ubicaciones(sesion) if u.etiqueta == "Programado")
    cp.actualizar_causa(sesion, insp.id, {"nombre": insp.nombre, "ubicacion": destino, "activa": "si"}, None)


# ---------------------------------------------------------------- pantalla


def test_pantalla_de_categorias(cliente):
    with cliente.app.state.fabrica() as s:
        for orden, (nombre, categoria) in enumerate((("Calidad", "no_planificado"), ("Moldes no vaciados", "por_equipo"),
                                                     ("Programado", "planificado")), start=1):
            s.add(AreaParo(nombre=nombre, categoria=categoria, orden=orden))
        s.commit()
        calidad = _area(s, "Calidad").id
    texto = cliente.get("/configuracion/categorias").text
    assert "Programar cambio" in texto and "se calcula, no cambia" in texto
    assert 'class="subnav-item activa" aria-current="page">Categorías' in texto
    assert ">Moldes no vaciados · hoy" not in texto                 # no se ofrece para programar

    futuro = (date.today() + timedelta(days=30)).isoformat()
    r = cliente.post("/configuracion/categorias", data={"area_id": str(calidad), "categoria": "planificado",
                                                        "vigente_desde": futuro, "motivo": "ok"})
    assert r.status_code == 400 and "Escribe el motivo" in r.text and f'value="{futuro}"' in r.text
    r = cliente.post("/configuracion/categorias", data={"area_id": str(calidad), "categoria": "planificado",
                                                        "vigente_desde": futuro, "motivo": "Revisión mensual"},
                     follow_redirects=False)
    assert r.status_code == 303
    texto = cliente.get(r.headers["location"]).text
    assert "Cambio de categoría guardado" in texto and "programado</span>" in texto and "Revisión mensual" in texto
    with cliente.app.state.fabrica() as s:
        cid = s.scalar(select(CategoriaArea.id))
    assert cliente.post(f"/configuracion/categorias/{cid}/quitar", follow_redirects=False).status_code == 303
    assert "Sin cambios" in cliente.get("/configuracion/categorias").text


def test_supervisor_no_cambia_categorias(cliente):
    with cliente.app.state.fabrica() as s:
        admin_id = s.scalar(select(Usuario.id))
        usuarios.crear(s, {"nombre": "Juan Supervisor", "usuario": "juan.sup", "rol": "supervisor",
                           "contrasena": "temporal-123"}, admin_id)
    cliente.post("/salir")
    cliente.post("/entrar", data={"usuario": "juan.sup", "contrasena": "temporal-123"})
    cliente.post("/cuenta/contrasena", data={"actual": "temporal-123", "nueva": "clave-propia-1", "confirmar": "clave-propia-1"})
    assert cliente.get("/configuracion/categorias").status_code == 403
    assert cliente.post("/configuracion/categorias", data={}).status_code == 403
