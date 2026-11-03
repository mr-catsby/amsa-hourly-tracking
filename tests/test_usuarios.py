"""Cuentas locales, contraseñas Argon2id, roles e inicio de sesión."""

from datetime import date

import pytest
from sqlalchemy import select

from amsa_ht.db.modelos import Bitacora, EventoParo, RegistroTurno, Turno, Usuario
from amsa_ht.servicios import usuarios
from amsa_ht.web import sesion as sw
from conftest import ADMIN

SUPER = {"nombre": "Juan Hernández", "usuario": "J.Hernandez", "rol": "supervisor", "contrasena": "temporal-123"}


def _admin(sesion):
    return usuarios.crear_primer_admin(sesion, ADMIN)


# ---------------------------------------------------------------- servicio


def test_primer_admin_y_hash_argon2(sesion):
    u = _admin(sesion)
    assert (u.rol, u.debe_cambiar_contrasena) == ("admin", False)
    assert u.hash_contrasena.startswith("$argon2id$") and "clave-segura-1" not in u.hash_contrasena
    with pytest.raises(usuarios.CuentaInvalida, match="Ya existe una cuenta de administrador"):
        usuarios.crear_primer_admin(sesion, {**ADMIN, "usuario": "otro"})


def test_alta_con_contrasena_temporal(sesion):
    admin = _admin(sesion)
    u = usuarios.crear(sesion, SUPER, admin.id)
    assert (u.usuario, u.rol, u.debe_cambiar_contrasena) == ("j.hernandez", "supervisor", True)
    with pytest.raises(usuarios.CuentaInvalida, match="Ya existe el usuario «j.hernandez»"):
        usuarios.crear(sesion, SUPER, admin.id)
    b = sesion.scalar(select(Bitacora).where(Bitacora.tabla == "usuario", Bitacora.registro_id == u.id))
    assert b.despues == {"usuario": "j.hernandez", "nombre": "Juan Hernández", "rol": "supervisor", "activo": True}
    assert b.usuario_id == admin.id
    assert not any("temporal-123" in str(x.despues) for x in sesion.scalars(select(Bitacora)))


@pytest.mark.parametrize("cambios, mensaje", [
    ({"usuario": "jh"}, "de 3 a 40 caracteres"),
    ({"usuario": "josé"}, "letras sin acento"),
    ({"nombre": "  "}, "Escribe el nombre"),
    ({"rol": "jefe"}, "Elige el rol"),
    ({"contrasena": "corta"}, "al menos 8 caracteres"),
    ({"contrasena": "J.HERNANDEZ"}, "igual al usuario"),
])
def test_validaciones_de_alta(sesion, cambios, mensaje):
    admin = _admin(sesion)
    with pytest.raises(usuarios.CuentaInvalida, match=mensaje):
        usuarios.crear(sesion, {**SUPER, **cambios}, admin.id)


def test_autenticar(sesion):
    admin = _admin(sesion)
    assert usuarios.autenticar(sesion, " ADMIN.prueba ", "clave-segura-1").id == admin.id
    assert admin.ultimo_acceso is not None
    assert usuarios.autenticar(sesion, "admin.prueba", "otra") is None
    assert usuarios.autenticar(sesion, "nadie", "clave-segura-1") is None
    u = usuarios.crear(sesion, SUPER, admin.id)
    usuarios.actualizar(sesion, u.id, {"nombre": u.nombre, "rol": "supervisor", "activo": ""}, admin.id)
    assert usuarios.autenticar(sesion, "j.hernandez", "temporal-123") is None   # desactivado


def test_cambiar_contrasena(sesion):
    admin = _admin(sesion)
    u = usuarios.crear(sesion, SUPER, admin.id)
    with pytest.raises(usuarios.CuentaInvalida, match="actual no es correcta"):
        usuarios.cambiar_contrasena(sesion, u.id, {"actual": "x", "nueva": "nueva-clave-9", "confirmar": "nueva-clave-9"})
    with pytest.raises(usuarios.CuentaInvalida, match="no coinciden"):
        usuarios.cambiar_contrasena(sesion, u.id, {"actual": "temporal-123", "nueva": "nueva-clave-9", "confirmar": "nueva-clave-8"})
    with pytest.raises(usuarios.CuentaInvalida, match="distinta de la actual"):
        usuarios.cambiar_contrasena(sesion, u.id, {"actual": "temporal-123", "nueva": "temporal-123", "confirmar": "temporal-123"})
    usuarios.cambiar_contrasena(sesion, u.id, {"actual": "temporal-123", "nueva": "nueva-clave-9", "confirmar": "nueva-clave-9"})
    assert not sesion.get(Usuario, u.id).debe_cambiar_contrasena
    assert usuarios.autenticar(sesion, "j.hernandez", "nueva-clave-9")


def test_siempre_queda_un_admin(sesion):
    admin = _admin(sesion)
    for cambio in ({"rol": "calidad", "activo": "si"}, {"rol": "admin", "activo": ""}):
        with pytest.raises(usuarios.CuentaInvalida, match="al menos un administrador activo"):
            usuarios.actualizar(sesion, admin.id, {"nombre": admin.nombre, **cambio}, admin.id)
    otro = usuarios.crear(sesion, {**SUPER, "rol": "admin"}, admin.id)
    usuarios.actualizar(sesion, admin.id, {"nombre": admin.nombre, "rol": "calidad", "activo": "si"}, otro.id)
    assert sesion.get(Usuario, admin.id).rol == "calidad"


def test_restablecer(sesion):
    admin = _admin(sesion)
    u = usuarios.crear(sesion, SUPER, admin.id)
    usuarios.cambiar_contrasena(sesion, u.id, {"actual": "temporal-123", "nueva": "nueva-clave-9", "confirmar": "nueva-clave-9"})
    usuarios.restablecer(sesion, u.id, "otra-temporal", admin.id)
    u = sesion.get(Usuario, u.id)
    assert u.debe_cambiar_contrasena and usuarios.autenticar(sesion, "j.hernandez", "otra-temporal")


def test_permisos_por_rol():
    caso = lambda rol: usuarios.UsuarioActual(1, "x", "X", rol, False)  # noqa: E731
    assert caso("supervisor").puede("capturar") and not caso("supervisor").puede("corregir_programados")
    assert caso("calidad").puede("corregir_programados") and not caso("calidad").puede("administrar_usuarios")
    assert all(caso("admin").puede(p) for p in usuarios.PERMISOS)


@pytest.mark.parametrize("texto, destino", [
    ("/captura/3", "/captura/3"), ("//otro.sitio", "/"), ("https://otro.sitio", "/"), ("/\\otro", "/"), ("", "/"),
])
def test_destino_seguro(texto, destino):
    assert sw.destino_seguro(texto) == destino


# ---------------------------------------------------------------- pantalla


def test_sin_usuarios_pide_el_primer_admin(cliente_sin_sesion):
    c = cliente_sin_sesion
    for ruta in ("/", "/captura", "/entrar"):
        r = c.get(ruta, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/primer-usuario"
    assert c.get("/salud").status_code == 200
    r = c.post("/primer-usuario", data={**ADMIN, "confirmar": "otra-cosa"})
    assert r.status_code == 400 and "no coinciden" in r.text and 'value="admin.prueba"' in r.text
    r = c.post("/primer-usuario", data=ADMIN, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    texto = c.get("/").text
    assert "Admin de prueba" in texto and "Administrador" in texto and "Salir" in texto
    assert c.get("/primer-usuario", follow_redirects=False).headers["location"] == "/entrar"


def test_entrar_y_salir(cliente):
    cliente.post("/salir")
    r = cliente.get("/captura/7", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/entrar?siguiente=/captura/7"
    r = cliente.post("/entrar", data={"usuario": "admin.prueba", "contrasena": "mal", "siguiente": "/captura"})
    assert r.status_code == 400 and "Usuario o contraseña incorrectos" in r.text and 'value="admin.prueba"' in r.text
    r = cliente.post("/entrar", data={"usuario": "admin.prueba", "contrasena": "clave-segura-1", "siguiente": "//malo"},
                     follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert cliente.get("/captura").status_code == 200


def test_sesion_se_cierra_por_inactividad(cliente, monkeypatch):
    assert cliente.get("/captura").status_code == 200
    real = sw.ahora()
    monkeypatch.setattr(sw, "ahora", lambda: real + sw.INACTIVIDAD_S + 60)
    r = cliente.get("/captura", follow_redirects=False)
    assert r.headers["location"] == "/entrar?siguiente=/captura&aviso=inactividad"
    assert "por inactividad" in cliente.get(r.headers["location"]).text


def test_contrasena_temporal_obliga_a_cambiarla(cliente):
    r = cliente.post("/configuracion/usuarios", data=SUPER, follow_redirects=False)
    assert r.status_code == 303
    assert "Usuario creado" in cliente.get(r.headers["location"]).text
    cliente.post("/salir")
    r = cliente.post("/entrar", data={"usuario": "j.hernandez", "contrasena": "temporal-123", "siguiente": "/captura"},
                     follow_redirects=False)
    assert r.headers["location"] == "/cuenta/contrasena"
    assert cliente.get("/captura", follow_redirects=False).headers["location"] == "/cuenta/contrasena"
    r = cliente.post("/cuenta/contrasena", data={"actual": "temporal-123", "nueva": "mi-clave-propia",
                                                 "confirmar": "mi-clave-propia"}, follow_redirects=False)
    assert r.status_code == 303
    assert cliente.get("/captura").status_code == 200


def test_supervisor_no_entra_a_usuarios(cliente):
    cliente.post("/configuracion/usuarios", data=SUPER)
    cliente.post("/salir")
    cliente.post("/entrar", data={"usuario": "j.hernandez", "contrasena": "temporal-123"})
    cliente.post("/cuenta/contrasena", data={"actual": "temporal-123", "nueva": "mi-clave-propia", "confirmar": "mi-clave-propia"})
    r = cliente.get("/configuracion/usuarios", headers={"accept": "text/html"})
    assert r.status_code == 403 and "Sin permiso" in r.text
    assert cliente.post("/configuracion/usuarios", data={**SUPER, "usuario": "colado"}).status_code == 403
    assert 'title="Solo Calidad y administradores">Configuración' in cliente.get("/captura").text


def test_usuario_desactivado_sale_de_la_app(cliente):
    with cliente.app.state.fabrica() as s:
        admin_id = s.scalar(select(Usuario.id))
        otro = usuarios.crear(s, {**SUPER, "rol": "admin"}, admin_id)
        usuarios.actualizar(s, admin_id, {"nombre": "Admin de prueba", "rol": "admin", "activo": ""}, otro.id)
    r = cliente.get("/captura", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/entrar")


def test_editar_y_restablecer_en_pantalla(cliente):
    cliente.post("/configuracion/usuarios", data=SUPER)
    with cliente.app.state.fabrica() as s:
        uid = s.scalar(select(Usuario.id).where(Usuario.usuario == "j.hernandez"))
        admin_id = s.scalar(select(Usuario.id).where(Usuario.usuario == "admin.prueba"))
    r = cliente.post(f"/configuracion/usuarios/{uid}", data={"nombre": "Juan Hernández R.", "rol": "calidad", "activo": "si"},
                     follow_redirects=False)
    assert r.status_code == 303
    r = cliente.post(f"/configuracion/usuarios/{admin_id}", data={"nombre": "Admin", "rol": "supervisor", "activo": "si"})
    assert r.status_code == 400 and "al menos un administrador activo" in r.text
    r = cliente.post(f"/configuracion/usuarios/{uid}/restablecer", data={"temporal": "corta"})
    assert r.status_code == 400 and "al menos 8 caracteres" in r.text
    texto = cliente.get("/configuracion/usuarios").text
    assert "Juan Hernández R." in texto and "contraseña temporal" in texto


def test_lo_capturado_queda_a_nombre_de_quien_entro(cliente):
    with cliente.app.state.fabrica() as s:
        admin_id = s.scalar(select(Usuario.id))
        turno_id = s.scalar(select(Turno.id).where(Turno.clave == "1"))
        from amsa_ht.db.modelos import AreaParo, CausaParo
        a = AreaParo(nombre="Mantenimiento", categoria="no_planificado", orden=1)
        s.add(a)
        s.flush()
        s.add(CausaParo(area_id=a.id, nombre="Hornos"))
        s.commit()
        causa_id = s.scalar(select(CausaParo.id))
    url = cliente.post("/captura/abrir", data={"fecha": date(2026, 9, 1).isoformat(), "turno_id": str(turno_id)},
                       follow_redirects=False).headers["location"]
    cliente.post(f"{url}/paros", data={"modo": "acumulado", "minutos": "10", "causa_id": str(causa_id)})
    with cliente.app.state.fabrica() as s:
        assert s.scalar(select(RegistroTurno.creado_por_id)) == admin_id
        assert s.scalar(select(EventoParo.capturado_por_id)) == admin_id
