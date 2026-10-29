"""Genera static/css/tokens.css desde diseno/tokens.json (copia del sistema de diseño).

Uso:  python -m amsa_ht.scripts.generar_tokens

Cuando cambie el sistema de diseño, reemplaza amsa_ht/diseno/tokens.json por la
versión nueva y corre este script. Una prueba avisa si tokens.css quedó viejo.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from amsa_ht.config import APP_NOMBRE, PAQUETE_DIR

RUTA_TOKENS = PAQUETE_DIR / "diseno" / "tokens.json"
RUTA_CSS = PAQUETE_DIR / "static" / "css" / "tokens.css"


def _valor(v: Any, tema: str, primero: str) -> str:
    if isinstance(v, dict):
        return str(v.get(tema, v.get(primero)))
    return str(v)


def generar_css(tokens: dict[str, Any]) -> str:
    temas = [t["id"] for t in tokens["color"]["themes"]]
    primero = temas[0]
    lineas = [
        f"/* {APP_NOMBRE} · generado desde diseno/tokens.json (versión {tokens.get('version', '?')}). "
        "No editar a mano: corre  python -m amsa_ht.scripts.generar_tokens */",
        "",
        ":root {",
    ]
    for t in tokens["color"]["tokens"]:
        lineas.append(f"  --{t['name']}: {_valor(t['value'], primero, primero)};")
    for nombre, pila in tokens["type"]["families"].items():
        lineas.append(f"  --font-{nombre}: {pila};")
    for familia in ("spacing", "radius"):
        for t in tokens.get(familia, {}).get("tokens", []):
            lineas.append(f"  --{t['name']}: {t['value']};")
    lineas.append("}")

    for tema in temas[1:]:
        lineas += ["", f':root[data-tema="{tema}"] {{']
        for t in tokens["color"]["tokens"]:
            if isinstance(t["value"], dict) and tema in t["value"]:
                lineas.append(f"  --{t['name']}: {t['value'][tema]};")
        lineas.append("}")

    lineas += ["", "/* Estilos de texto */"]
    for grupo in tokens["type"]["groups"]:
        for e in grupo["styles"]:
            reglas = [
                f"font-family: var(--font-{grupo['family']})",
                f"font-size: {e['fontSize']}",
                f"line-height: {e['lineHeight']}",
                f"font-weight: {e['fontWeight']}",
            ]
            if e.get("letterSpacing"):
                reglas.append(f"letter-spacing: {e['letterSpacing']}")
            lineas.append(f".t-{e['name']} {{ {'; '.join(reglas)}; }}")
    return "\n".join(lineas) + "\n"


def main() -> int:
    tokens = json.loads(RUTA_TOKENS.read_text(encoding="utf-8"))
    RUTA_CSS.write_text(generar_css(tokens), encoding="utf-8")
    print(f"Escrito {RUTA_CSS} ({len(tokens['color']['tokens'])} colores)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
