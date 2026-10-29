import json
import re

from amsa_ht.config import PAQUETE_DIR
from amsa_ht.scripts.generar_tokens import RUTA_CSS, RUTA_TOKENS, generar_css


def test_tokens_css_esta_al_dia():
    """Si cambias diseno/tokens.json, corre  python -m amsa_ht.scripts.generar_tokens"""
    tokens = json.loads(RUTA_TOKENS.read_text(encoding="utf-8"))
    assert RUTA_CSS.read_text(encoding="utf-8") == generar_css(tokens)


def test_tokens_css_trae_colores_temas_y_textos():
    css = RUTA_CSS.read_text(encoding="utf-8")
    assert "--cian: #006b80;" in css
    assert "--dana-cian: #00dbf0;" in css
    assert ':root[data-tema="dark"]' in css
    assert ".t-kpi {" in css
    assert "--space-4: 16px;" in css


def test_las_fuentes_existen(cliente):
    css = (PAQUETE_DIR / "static" / "css" / "fuentes.css").read_text(encoding="utf-8")
    archivos = re.findall(r'url\("\.\./fuentes/([^"]+)"\)', css)
    assert len(archivos) == 5
    for nombre in archivos:
        r = cliente.get(f"/static/fuentes/{nombre}")
        assert r.status_code == 200 and len(r.content) > 10_000


def test_la_pagina_carga_los_estilos(cliente):
    texto = cliente.get("/").text
    for hoja in ("fuentes.css", "tokens.css", "app.css"):
        assert hoja in texto
