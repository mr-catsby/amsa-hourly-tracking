"""THIRD-PARTY-NOTICES.md: licencias permisivas y archivo al día con las dependencias."""

from datetime import date

import pytest

from amsa_ht.scripts import generar_avisos as ga


@pytest.fixture(scope="module")
def instalados():
    return ga.componentes(plataforma="actual")


def test_licencias_de_ejecucion_son_permisivas(instalados):
    ejecucion, _ = instalados
    assert ejecucion
    assert [(c.nombre, c.licencia) for c in ejecucion if not ga.es_permisiva(c.licencia)] == []


def test_avisos_al_dia(instalados):
    """Si falla, cambió una dependencia: corre  python -m amsa_ht.scripts.generar_avisos"""
    texto = ga.ARCHIVO.read_text(encoding="utf-8")
    ejecucion, desarrollo = instalados
    faltan = [c.nombre for c in ejecucion + desarrollo if f"| {c.nombre} |" not in texto]
    assert faltan == []
    for fuente in ("Barlow Condensed", "IBM Plex", "SIL Open Font License 1.1"):
        assert fuente in texto


@pytest.mark.parametrize("expresion, ok", [
    ("MIT", True), ("BSD-3-Clause", True), ("Apache-2.0 OR BSD-2-Clause", True), ("LGPL-2.1 OR MIT", True),
    ("GPL-3.0-only", False), ("MPL-2.0", False), ("MIT AND GPL-2.0", False),
])
def test_es_permisiva(expresion, ok):
    assert ga.es_permisiva(expresion) is ok


def test_documento():
    mit = "MIT License\n\nCopyright (c) 2020 Alguien"
    comps = [ga.Componente("alfa", "1.0", "MIT", "https://a", [("LICENSE", mit)]),
             ga.Componente("beta", "2.0", "MIT", "https://b", [("LICENSE", mit)]),
             ga.Componente("gama", "0.1", "MIT", "https://g", [], autor="Fulano")]
    texto = ga.documento(comps, [ga.Componente("pytest", "9", "MIT", "", [])], fecha=date(2026, 10, 29))
    assert "| alfa | 1.0 | MIT | https://a |" in texto and "| pytest | 9 | MIT |" in texto
    assert texto.count("Copyright (c) 2020 Alguien") == 1 and "mismo texto que alfa" in texto
    assert "(autor: Fulano), pero el paquete no incluye archivo de licencia" in texto
    assert "Revisado el 2026-10-29" in texto
