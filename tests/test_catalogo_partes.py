"""Catálogo de números de parte y carga del reporte desde Configuración (crear o vincular encabezados nuevos)."""

import io

import openpyxl
import pytest
from sqlalchemy import select

from amsa_ht.db.modelos import Bitacora, CausaParo, EncabezadoExcel, NumeroParte, Usuario
from amsa_ht.servicios import captura as cap
from amsa_ht.servicios import carga_reporte as carga
from amsa_ht.servicios import catalogo_partes as cpar
from amsa_ht.servicios import catalogos as cat
from amsa_ht.servicios import usuarios
from test_catalogos import crear_reporte
from test_paros import _abrir

NUEVA = {"codigo": "2030111", "modelo": "Carrier 111", "impresiones": "4", "metal_molde_kg": "62.5",
         "peso_molde_kg": "150", "operadores": "1", "costo_unitario": "$1,250.50"}


@pytest.fixture
def reporte(tmp_path):
    return crear_reporte(tmp_path / "REPORTE.xlsx")


@pytest.fixture
def cargado(sesion, reporte):
    cat.cargar_desde_excel(sesion, reporte)
    return sesion


def _parte(sesion, codigo) -> NumeroParte:
    return sesion.scalar(select(NumeroParte).where(NumeroParte.codigo == codigo))


def _datos(p, **kw):
    d = {"modelo": p.modelo, "activo": "si" if p.activo else ""}
    d.update({c: "" if getattr(p, c) is None else str(getattr(p, c)) for c, *_ in cpar.CAMPOS})
    d.update(kw)
    return d


# ---------------------------------------------------------------- números de parte


def test_agregar_parte(cargado):
    p = cpar.agregar(cargado, NUEVA, None)
    assert (p.impresiones, p.metal_molde_kg, p.costo_unitario, p.metal_sistema_kg) == (4, 62.5, 1250.5, None)
    assert "2030111" in [x.codigo for x in cap.catalogo_partes(cargado)]
    b = cargado.scalar(select(Bitacora).where(Bitacora.tabla == "numero_parte", Bitacora.accion == "alta"))
    assert b.despues["modelo"] == "Carrier 111"


@pytest.mark.parametrize("cambio, mensaje", [
    ({"codigo": "20 30"}, "sin espacios"),
    ({"codigo": "2023388"}, "Ya existe el número de parte 2023388"),
    ({"modelo": " "}, "Escribe el modelo"),
    ({"impresiones": ""}, "Escribe «Impresiones»"),
    ({"impresiones": "0"}, "al menos 1"),
    ({"impresiones": "2.5"}, "número entero"),
    ({"peso_molde_kg": "-3"}, "no puede ser negativo"),
    ({"costo_unitario": "caro"}, "debe ser un número"),
])
def test_validaciones_de_parte(cargado, cambio, mensaje):
    with pytest.raises(cpar.ParteInvalida, match=mensaje):
        cpar.agregar(cargado, {**NUEVA, **cambio}, None)


def test_editar_y_desactivar(cargado):
    p = _parte(cargado, "27838R")
    cpar.actualizar(cargado, p.id, _datos(p, modelo="Carcaza 838 RH", peso_corazon_kg="12.4", activo=""), None)
    p = _parte(cargado, "27838R")
    assert (p.modelo, p.peso_corazon_kg, p.activo) == ("Carcaza 838 RH", 12.4, False)
    assert "27838R" not in [x.codigo for x in cap.catalogo_partes(cargado)]
    b = cargado.scalar(select(Bitacora).where(Bitacora.tabla == "numero_parte", Bitacora.registro_id == p.id))
    assert b.antes == {"modelo": "Carcaza 838", "peso_corazon_kg": None, "activo": True}
    cpar.actualizar(cargado, p.id, _datos(p), None)      # sin cambios: no deja otra entrada
    assert len(cargado.scalars(select(Bitacora).where(Bitacora.registro_id == p.id, Bitacora.tabla == "numero_parte")).all()) == 1


def test_impresiones_con_turnos_piden_motivo(cargado):
    r = _abrir(cargado)
    cap.agregar_parte(cargado, cap.obtener(cargado, r.id), {"codigo": "2023388", "moldes_programados": "145",
                                                            "moldes_vaciados": "94"})
    p = _parte(cargado, "2023388")
    with pytest.raises(cpar.ParteInvalida, match="tiene 1 turnos capturados: cambiar las impresiones de 3 a 4"):
        cpar.actualizar(cargado, p.id, _datos(p, impresiones="4"), None)
    cargado.rollback()
    cpar.actualizar(cargado, p.id, _datos(p, impresiones="4", motivo="El modelo nuevo trae 4 cavidades"), None)
    assert cap.resumen(cargado, cap.obtener(cargado, r.id)).piezas == 94 * 4


def test_lista_busca_por_codigo_o_modelo(cargado):
    assert [f.parte.codigo for f in cpar.lista(cargado, "carr")] == ["10147209"]
    assert [f.parte.codigo for f in cpar.lista(cargado, "388")] == ["2023388"]


# ---------------------------------------------------------------- carga del reporte


def _reporte_con_cambios(tmp_path):
    """El mismo reporte con dos columnas reescritas y una parte con otras impresiones."""
    ruta = crear_reporte(tmp_path / "REPORTE-OCT.xlsx")
    libro = openpyxl.load_workbook(ruta)
    hoja = libro["1"]
    hoja["H53"] = "SISTEMA DE BANDAS"        # antes SISTEMA DEBANDAS: mismo nombre visible → sugiere vincular
    hoja["J53"] = "BANDA DE RETORNO"         # causa realmente nueva
    hoja.cell(row=13, column=29, value=3)    # 27838R: impresiones 2 → 3
    libro.save(ruta)
    return ruta


def test_vista_previa_no_escribe(cargado, tmp_path):
    lectura = cat.leer_reporte(_reporte_con_cambios(tmp_path))
    vista = carga.previsualizar(cargado, lectura)
    assert [(e.original, e.nombre) for e in vista.encabezados_nuevos] == [
        ("SISTEMA DE BANDAS", "Sistema de bandas"), ("BANDA DE RETORNO", "Banda de retorno")]
    bandas = cargado.scalar(select(CausaParo).where(CausaParo.nombre == "Sistema de bandas"))
    assert [e.sugerida_id for e in vista.encabezados_nuevos] == [bandas.id, None]
    assert vista.encabezados_conocidos == 9
    assert [(c.codigo, c.cambios) for c in vista.partes_cambiadas] == [("27838R", [("impresiones", 2, 3)])]
    assert cargado.scalar(select(CausaParo).where(CausaParo.nombre == "Banda de retorno")) is None


def test_aplicar_crea_y_vincula(cargado, tmp_path):
    lectura = cat.leer_reporte(_reporte_con_cambios(tmp_path))
    maquina = cargado.scalar(select(CausaParo).where(CausaParo.nombre == "Máquina DISA"))
    res = carga.aplicar(cargado, lectura, {"d0": "crear", "d1": str(maquina.id), "p_27838R": "si"}, None)
    # d0 pidió crear, pero ya hay «Sistema de bandas» en esa misma área y subárea: se vincula a ella.
    assert (res.causas_nuevas, res.encabezados_vinculados, res.partes_actualizadas) == (0, 2, 1)
    assert sorted(e.clave for e in maquina.encabezados) == ["MANTENIMIENTO|MTTO- DISA|BANDA DE RETORNO",
                                                            "MANTENIMIENTO|MTTO- DISA|MAQUINA DISA"]
    otra = cat.leer_reporte(_reporte_con_cambios(tmp_path))
    assert carga.previsualizar(cargado, otra).sin_cambios


def test_aplicar_crea_causa_nueva(cargado, tmp_path):
    res = carga.aplicar(cargado, cat.leer_reporte(_reporte_con_cambios(tmp_path)), {"d1": "crear"}, None)
    assert res.causas_nuevas == 1
    nueva = cargado.scalar(select(CausaParo).where(CausaParo.nombre == "Banda de retorno"))
    assert (nueva.area.nombre, nueva.subarea.nombre) == ("Mantenimiento", "Mtto-DISA")


def test_archivos_de_carga(config, tmp_path):
    config.dir_datos.mkdir(parents=True)
    with pytest.raises(carga.CargaInvalida, match="en Excel"):
        carga.guardar_archivo(config.dir_datos, "reporte.csv", b"x")
    token = carga.guardar_archivo(config.dir_datos, "REPORTE.xlsx", b"no es excel")
    with pytest.raises(carga.CargaInvalida, match="No pude abrir el archivo"):
        carga.leer(config.dir_datos, token)
    with pytest.raises(carga.CargaInvalida, match="ya no está disponible"):
        carga.leer(config.dir_datos, "../../etc/passwd")
    carga.descartar(config.dir_datos, token)
    assert not list((config.dir_datos / "cargas").iterdir())


# ---------------------------------------------------------------- pantalla


def test_pantallas_de_partes_y_carga(cliente, reporte, tmp_path):
    c = cliente
    with c.app.state.fabrica() as s:
        cat.cargar_desde_excel(s, reporte)
        pid = _parte(s, "2023388").id
    texto = c.get("/configuracion/partes").text
    assert "3 números de parte" in texto and "C/B 388" in texto and ">Cargar reporte</a>" in texto
    r = c.post("/configuracion/partes", data={**NUEVA, "codigo": "2023388"})
    assert r.status_code == 400 and "Ya existe el número de parte 2023388" in r.text and 'value="Carrier 111"' in r.text
    assert c.post("/configuracion/partes", data=NUEVA, follow_redirects=False).status_code == 303
    r = c.post(f"/configuracion/partes/{pid}", data={"modelo": "C/B 388 nuevo", "impresiones": "3", "activo": "si", "_q": "388"},
               follow_redirects=False)
    assert r.headers["location"] == f"/configuracion/partes?aviso=cambio&q=388#p{pid}"
    assert "C/B 388 nuevo" in c.get(r.headers["location"]).text

    archivo = _reporte_con_cambios(tmp_path).read_bytes()
    r = c.post("/configuracion/carga", files={"archivo": ("REPORTE-OCT.xlsx", io.BytesIO(archivo))}, data={"hoja": ""})
    assert r.status_code == 200
    assert "Encabezados de paro nuevos (2)" in r.text and "BANDA DE RETORNO" in r.text and "(mismo nombre)" in r.text
    token = r.text.split('action="/configuracion/carga/')[1].split('"')[0]
    assert 'name="p_27838R" value="si" checked' in r.text and 'name="p_2023388" value="si" checked' in r.text
    r = c.post(f"/configuracion/carga/{token}", data={"hoja": "1", "d0": "crear", "d1": "crear", "p_27838R": "si"},
               follow_redirects=False)
    assert r.status_code == 303
    assert ("Reporte cargado (hoja 1): 1 causas nuevas, 1 encabezados vinculados, 0 números de parte nuevos, "
            "1 actualizados, 1 se conservaron como estaban en la app.") in c.get(r.headers["location"]).text
    with c.app.state.fabrica() as s:
        assert (_parte(s, "2023388").modelo, _parte(s, "27838R").impresiones) == ("C/B 388 nuevo", 3)
    assert c.post(f"/configuracion/carga/{token}", data={"hoja": "1"}).status_code == 400   # ya se aplicó y se borró

    r = c.post("/configuracion/carga", files={"archivo": ("notas.txt", io.BytesIO(b"hola"))}, data={"hoja": ""})
    assert r.status_code == 400 and "Sube el reporte en Excel" in r.text


def test_supervisor_no_carga_ni_edita_partes(cliente):
    with cliente.app.state.fabrica() as s:
        admin_id = s.scalar(select(Usuario.id))
        usuarios.crear(s, {"nombre": "Juan Supervisor", "usuario": "juan.sup", "rol": "supervisor",
                           "contrasena": "temporal-123"}, admin_id)
    cliente.post("/salir")
    cliente.post("/entrar", data={"usuario": "juan.sup", "contrasena": "temporal-123"})
    cliente.post("/cuenta/contrasena", data={"actual": "temporal-123", "nueva": "clave-propia-1", "confirmar": "clave-propia-1"})
    assert cliente.get("/configuracion/partes").status_code == 403
    assert cliente.get("/configuracion/carga").status_code == 403
    assert cliente.post("/configuracion/partes", data=NUEVA).status_code == 403


def test_ruido_de_decimales_no_es_cambio(cargado, tmp_path):
    p = _parte(cargado, "2023388")
    p.inoculante_molde_g = 189.95999999999998          # como lo deja el Excel al calcular
    cargado.commit()
    vista = carga.previsualizar(cargado, cat.leer_reporte(crear_reporte(tmp_path / "R.xlsx")))
    assert vista.partes_cambiadas == [] and cat.igual(0.1 + 0.2, 0.3) and not cat.igual(3, 4)


def test_sugerencias_de_vinculo(cargado):
    from amsa_ht.servicios import catalogo_paros as cp
    mtto_disa = next(u.valor for u in cp.ubicaciones(cargado) if u.etiqueta == "Mantenimiento · Mtto-DISA")
    cargador = cp.agregar_causa(cargado, {"nombre": "Cargador hornos", "ubicacion": mtto_disa}, None)
    maquina = cargado.scalar(select(CausaParo).where(CausaParo.nombre == "Máquina DISA"))
    assert carga.sugerencia(cargado, "Mantenimiento", "Cargador de hornos") == (cargador.id, "mismo nombre")
    assert carga.sugerencia(cargado, "Mantenimiento", "Maquina disa") == (maquina.id, "mismo nombre")   # sin acento
    assert carga.sugerencia(cargado, "Mantenimiento", "Máquina DISA 2") == (maquina.id, "parecido")
    assert carga.sugerencia(cargado, "Mantenimiento", "Grúa puente hornos") == (None, "")
