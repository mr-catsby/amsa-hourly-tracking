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


@pytest.fixture
def cliente(config):
    app = crear_app(config)
    with TestClient(app) as c:
        yield c
    app.state.motor.dispose()
