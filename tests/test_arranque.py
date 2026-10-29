from pathlib import Path

import pytest

from amsa_ht.config import APP_NOMBRE, Config, asegurar_dir_local, es_ruta_de_red


def test_inicio_muestra_el_nombre_y_la_barra(cliente):
    r = cliente.get("/")
    assert r.status_code == 200
    assert APP_NOMBRE in r.text
    assert 'aria-current="page"' in r.text
    assert "dana-logo.png" in r.text


def test_inicio_muestra_la_base_y_los_parametros(cliente):
    texto = cliente.get("/").text
    assert "esquema 0002" in texto
    assert "14 tablas" in texto
    assert "195" in texto        # ritmo
    assert "18.46" in texto      # ciclo = 3600 / 195
    assert "1,560" in texto      # meta 1° = 195 × 8
    assert "74.97" in texto      # EGP = 85 × 90 × 98


def test_salud(cliente):
    datos = cliente.get("/salud").json()
    assert datos == {"estado": "ok", "version": datos["version"], "esquema": "0002", "turnos": 3}


def test_estaticos_se_sirven(cliente):
    assert cliente.get("/static/css/app.css").status_code == 200
    assert cliente.get("/static/img/dana-logo.png").status_code == 200


def test_ruta_unc_es_de_red():
    assert es_ruta_de_red(Path("\\\\fileserver\\Produccion\\AMSA-HT"))


def test_se_niega_a_poner_la_base_en_red():
    with pytest.raises(RuntimeError):
        asegurar_dir_local(Config(dir_datos=Path("\\\\fileserver\\AMSA-HT")))


def test_crea_la_carpeta_local(tmp_path):
    destino = tmp_path / "AMSA-HT"
    asegurar_dir_local(Config(dir_datos=destino))
    assert destino.is_dir()
