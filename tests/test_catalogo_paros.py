"""Editor de causas de paro: agregar, renombrar, mover, desactivar y fusionar, sin perder la liga con el Excel."""

import pytest
from sqlalchemy import select

from amsa_ht.db.modelos import Bitacora, CausaParo, EncabezadoExcel, EventoParo, SubareaParo, Usuario
from amsa_ht.servicios import catalogo_paros as cp
from amsa_ht.servicios import catalogos as cat
from amsa_ht.servicios import paros, usuarios
from test_catalogos import crear_reporte
from test_paros import _abrir


@pytest.fixture
def reporte(tmp_path):
    return crear_reporte(tmp_path / "REPORTE.xlsx")


@pytest.fixture
def cargado(sesion, reporte):
    cat.cargar_desde_excel(sesion, reporte)
    return sesion


def _c(sesion, nombre) -> CausaParo:
    return sesion.scalar(select(CausaParo).where(CausaParo.nombre == nombre))


def _u(sesion, etiqueta) -> str:
    return next(u.valor for u in cp.ubicaciones(sesion) if u.etiqueta == etiqueta)


def _paro(sesion, causa, minutos="10"):
    r = _abrir(sesion)
    return paros.agregar(sesion, paros.cargar(sesion, r.id), {"modo": "acumulado", "minutos": minutos,
                                                             "causa_id": str(causa.id), "observaciones": ""})


def _cambio(c, **kw):
    datos = {"nombre": c.nombre, "ubicacion": cp._valor(c.area_id, c.subarea_id), "activa": "si" if c.activa else ""}
    datos.update(kw)
    return datos


# ---------------------------------------------------------------- consulta


def test_catalogo_por_area_y_busqueda(cargado):
    grupos = cp.catalogo(cargado)
    assert len(grupos) == 9 and sum(len(g.causas) for g in grupos) == 11
    mtto = grupos[0]
    assert (mtto.nombre, mtto.categoria, mtto.subareas) == ("Mantenimiento", "no_planificado", ["Mtto-DISA", "Mtto-Molino"])
    assert [c.nombre for g in cp.catalogo(cargado, "disa") for c in g.causas] == ["Máquina DISA", "No bota placas SP/PP"]
    assert [c.nombre for g in cp.catalogo(cargado, "elvador") for c in g.causas] == ["Elevador de aditivos"]  # por el encabezado original
    assert [u.etiqueta for u in cp.ubicaciones(cargado)][:3] == ["Mantenimiento", "Mantenimiento · Mtto-DISA", "Mantenimiento · Mtto-Molino"]


# ---------------------------------------------------------------- altas


def test_agregar_causa(cargado):
    c = cp.agregar_causa(cargado, {"nombre": "  Banda   de retorno ", "ubicacion": _u(cargado, "Mantenimiento · Mtto-DISA")}, None)
    assert (c.nombre, c.area.nombre, c.subarea.nombre, c.encabezados) == ("Banda de retorno", "Mantenimiento", "Mtto-DISA", [])
    assert any(n == "Banda de retorno" for g in paros.opciones_causas(cargado) for _, n in g.causas)
    with pytest.raises(cp.CatalogoInvalido, match="Ya existe «Banda de retorno» en Mantenimiento · Mtto-DISA"):
        cp.agregar_causa(cargado, {"nombre": "BANDA DE RETORNO", "ubicacion": _u(cargado, "Mantenimiento · Mtto-DISA")}, None)
    otra_area = _u(cargado, "Calidad").split(":")[0]
    subarea_mtto = _u(cargado, "Mantenimiento · Mtto-DISA").split(":")[1]
    for ubicacion in ("abc", f"{otra_area}:{subarea_mtto}"):
        with pytest.raises(cp.CatalogoInvalido, match="Elige el área y la subárea"):
            cp.agregar_causa(cargado, {"nombre": "X", "ubicacion": ubicacion}, None)
    with pytest.raises(cp.CatalogoInvalido, match="Escribe el nombre"):
        cp.agregar_causa(cargado, {"nombre": " ", "ubicacion": _u(cargado, "Calidad")}, None)


def test_agregar_subarea(cargado):
    area_id = _u(cargado, "Producción").split(":")[0]
    s = cp.agregar_subarea(cargado, {"area_id": area_id, "nombre": "Producción-DISA"}, None)
    assert "Producción · Producción-DISA" in [u.etiqueta for u in cp.ubicaciones(cargado)]
    with pytest.raises(cp.CatalogoInvalido, match="Ya existe la subárea"):
        cp.agregar_subarea(cargado, {"area_id": area_id, "nombre": "producción-disa"}, None)
    assert cargado.get(SubareaParo, s.id).area.nombre == "Producción"


# ---------------------------------------------------------------- cambios


def test_renombrar_y_recargar_el_excel_no_la_duplica(cargado, reporte):
    c = _c(cargado, "Elevador de aditivos")
    cp.actualizar_causa(cargado, c.id, _cambio(c, nombre="Elevador de aditivos del molino"), None)
    res = cat.cargar_desde_excel(cargado, reporte)
    assert (res.causas_nuevas, res.causas_existentes) == (0, 11)
    assert _c(cargado, "Elevador de aditivos") is None and _c(cargado, "Elevador de aditivos del molino")
    b = cargado.scalar(select(Bitacora).where(Bitacora.tabla == "causa_paro"))
    assert (b.antes["nombre"], b.despues["nombre"]) == ("Elevador de aditivos", "Elevador de aditivos del molino")


def test_desactivar_la_quita_de_la_captura_pero_no_de_los_paros(cargado):
    c = _c(cargado, "Máquina DISA")
    e = _paro(cargado, c)
    cp.actualizar_causa(cargado, c.id, _cambio(c, activa=""), None)
    assert all(n != "Máquina DISA" for g in paros.opciones_causas(cargado) for _, n in g.causas)
    assert cargado.get(EventoParo, e.id).causa.nombre == "Máquina DISA"
    cp.actualizar_causa(cargado, c.id, _cambio(c, activa="si"), None)
    assert any(n == "Máquina DISA" for g in paros.opciones_causas(cargado) for _, n in g.causas)


def test_mover_de_categoria_con_paros_pide_motivo(cargado):
    c = _c(cargado, "Inspección de molde")
    e = _paro(cargado, c, "23")
    destino = _u(cargado, "Programado")
    with pytest.raises(cp.CatalogoInvalido, match="tiene 1 paros capturados y pasaría de No planificado a Planificado"):
        cp.actualizar_causa(cargado, c.id, _cambio(c, ubicacion=destino), None)
    cargado.rollback()
    cp.actualizar_causa(cargado, c.id, _cambio(c, ubicacion=destino, motivo="La inspección es parte del arranque programado"), None)
    resumen = paros.resumen(paros.cargar(cargado, e.registro_turno_id))
    assert (resumen.por_categoria["no_planificado"], resumen.por_categoria["planificado"]) == (0, 23)
    b = cargado.scalar(select(Bitacora).where(Bitacora.tabla == "causa_paro"))
    assert b.motivo == "La inspección es parte del arranque programado" and b.despues["categoria"] == "planificado"


def test_mover_dentro_de_la_misma_categoria_no_pide_motivo(cargado):
    c = _c(cargado, "Elevador de aditivos")
    _paro(cargado, c)
    cp.actualizar_causa(cargado, c.id, _cambio(c, ubicacion=_u(cargado, "Mantenimiento · Mtto-DISA")), None)
    assert _c(cargado, "Elevador de aditivos").subarea.nombre == "Mtto-DISA"


# ---------------------------------------------------------------- fusionar


def test_fusionar(cargado, reporte):
    origen, destino = _c(cargado, "Falta aleaciones"), _c(cargado, "Falta de paca")
    e = _paro(cargado, origen)
    claves_origen = [x.clave for x in origen.encabezados]
    cp.fusionar(cargado, origen.id, destino.id, "Es la misma falta de materia prima", None)
    assert _c(cargado, "Falta aleaciones") is None
    assert cargado.get(EventoParo, e.id).causa_id == destino.id
    assert sorted(x.clave for x in cargado.scalars(select(EncabezadoExcel).where(EncabezadoExcel.causa_id == destino.id))) == \
        sorted([*claves_origen, "FALTA MAT. PRIMA||FALTA DE PACA"])
    b = cargado.scalar(select(Bitacora).where(Bitacora.tabla == "causa_paro", Bitacora.accion == "baja"))
    assert (b.antes["paros"], b.antes["encabezados_excel"], b.despues["nombre"]) == (1, claves_origen, "Falta de paca")
    res = cat.cargar_desde_excel(cargado, reporte)       # el encabezado viejo ya apunta a la causa que quedó
    assert res.causas_nuevas == 0 and _c(cargado, "Falta aleaciones") is None


def test_validaciones_de_fusion(cargado):
    a, b = _c(cargado, "Falta aleaciones"), _c(cargado, "Falta de paca")
    with pytest.raises(cp.CatalogoInvalido, match="dos causas distintas"):
        cp.fusionar(cargado, a.id, a.id, "motivo largo", None)
    with pytest.raises(cp.CatalogoInvalido, match="no se puede deshacer"):
        cp.fusionar(cargado, a.id, b.id, "", None)
    with pytest.raises(cp.CatalogoInvalido, match="Elige la causa"):
        cp.fusionar(cargado, "", b.id, "motivo largo", None)
    cp.actualizar_causa(cargado, b.id, _cambio(b, activa=""), None)
    with pytest.raises(cp.CatalogoInvalido, match="está desactivada"):
        cp.fusionar(cargado, a.id, b.id, "motivo largo", None)


# ---------------------------------------------------------------- pantalla


@pytest.fixture
def cliente_catalogo(cliente, reporte):
    with cliente.app.state.fabrica() as s:
        cat.cargar_desde_excel(s, reporte)
    return cliente


def test_pantalla_de_causas(cliente_catalogo):
    c = cliente_catalogo
    assert c.get("/configuracion", follow_redirects=False).headers["location"] == "/configuracion/causas"
    texto = c.get("/configuracion/causas").text
    assert "11 causas · 11 activas" in texto and "Elevador de aditivos" in texto
    assert 'class="subnav-item activa" aria-current="page">Causas de paro' in texto and ">Usuarios</a>" in texto
    texto = c.get("/configuracion/causas?q=disa").text
    assert "Máquina DISA" in texto and "Elevador de aditivos</option>" in texto and 'value="Elevador de aditivos"' not in texto

    with c.app.state.fabrica() as s:
        maquina = _c(s, "Máquina DISA")
        datos = {**_cambio(maquina, nombre="Máquina DISA (moldeo)"), "_q": "disa", "_area": ""}
    r = c.post(f"/configuracion/causas/{maquina.id}", data=datos, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/configuracion/causas?aviso=cambio&q=disa#c{maquina.id}"
    assert "Máquina DISA (moldeo)" in c.get(r.headers["location"]).text

    r = c.post("/configuracion/causas", data={"nombre": "Máquina DISA (moldeo)", "ubicacion": datos["ubicacion"]})
    assert r.status_code == 400 and "Ya existe «Máquina DISA (moldeo)»" in r.text
    with c.app.state.fabrica() as s:
        a, b = _c(s, "Falta aleaciones"), _c(s, "Falta de paca")
    r = c.post("/configuracion/causas/fusionar", data={"origen_id": str(a.id), "destino_id": str(b.id), "motivo": "duplicada"},
               follow_redirects=False)
    assert r.status_code == 303 and "Causas fusionadas" in c.get(r.headers["location"]).text


def test_calidad_edita_catalogo_y_supervisor_no(cliente_catalogo):
    c = cliente_catalogo
    with c.app.state.fabrica() as s:
        admin_id = s.scalar(select(Usuario.id))
        for nombre, usuario, rol in (("Ana Calidad", "ana.calidad", "calidad"), ("Juan Supervisor", "juan.sup", "supervisor")):
            usuarios.crear(s, {"nombre": nombre, "usuario": usuario, "rol": rol, "contrasena": "temporal-123"}, admin_id)

    def entrar(usuario):
        c.post("/salir")
        c.post("/entrar", data={"usuario": usuario, "contrasena": "temporal-123"})
        c.post("/cuenta/contrasena", data={"actual": "temporal-123", "nueva": "clave-propia-1", "confirmar": "clave-propia-1"})

    entrar("ana.calidad")
    texto = c.get("/configuracion/causas").text
    assert "Elevador de aditivos" in texto and ">Usuarios</a>" not in texto
    assert c.get("/configuracion/usuarios").status_code == 403
    entrar("juan.sup")
    assert c.get("/configuracion/causas").status_code == 403
    assert c.post("/configuracion/causas", data={"nombre": "X", "ubicacion": "1:0"}).status_code == 403
    assert c.get("/configuracion").status_code == 403
