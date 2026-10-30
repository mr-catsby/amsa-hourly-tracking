import pytest
from fastapi.testclient import TestClient

from amsa_ht.config import Config
from amsa_ht.db.arranque import preparar_base
from amsa_ht.db.sesion import crear_fabrica
from amsa_ht.main import crear_app


@pytest.fixture
def config(tmp_path):
    """Cada prueba usa su propia carpeta temporal: nunca toca la base real."""
    return Config(dir_datos=tmp_path / "AMSA-HT")


@pytest.fixture
def motor(config):
    m = preparar_base(config)
    yield m
    m.dispose()


@pytest.fixture
def sesion(motor):
    with crear_fabrica(motor)() as s:
        yield s


ADMIN = {"nombre": "Admin de prueba", "usuario": "admin.prueba",
         "contrasena": "clave-segura-1", "confirmar": "clave-segura-1"}


@pytest.fixture
def cliente_sin_sesion(config):
    app = crear_app(config)
    with TestClient(app) as c:
        yield c
    app.state.motor.dispose()


@pytest.fixture
def cliente(cliente_sin_sesion):
    """Cliente ya dentro de la app como administrador (las pantallas piden entrar)."""
    r = cliente_sin_sesion.post("/primer-usuario", data=ADMIN, follow_redirects=False)
    assert r.status_code == 303
    return cliente_sin_sesion
