"""Genera THIRD-PARTY-NOTICES.md: los componentes de terceros que viajan con la app y sus licencias.

Uso, con el entorno de la app instalado:
    python -m amsa_ht.scripts.generar_avisos             escribe THIRD-PARTY-NOTICES.md en la raíz del proyecto
    python -m amsa_ht.scripts.generar_avisos --revisar   solo revisa que todas las licencias sean permisivas

Las dependencias se resuelven como se instalan en Windows (la PC del supervisor).
Las de desarrollo (pytest, httpx…) no se distribuyen y se listan aparte.
Vuelve a generarlo cada vez que cambien las dependencias en pyproject.toml.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from datetime import date
from importlib.metadata import Distribution, distributions
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement

from amsa_ht.config import APP_NOMBRE, PAQUETE_DIR

RAIZ = "amsa-hourly-tracking"
ARCHIVO = PAQUETE_DIR.parent / "THIRD-PARTY-NOTICES.md"

# Licencias que permiten uso comercial y modificación sin obligar a publicar el código de AMSA.
PERMISIVAS = {"MIT", "MIT-0", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "PSF-2.0", "ISC", "0BSD", "Unlicense"}
_ARCHIVOS_LICENCIA = ("LICENSE", "LICENCE", "COPYING", "NOTICE", "AUTHORS")
_CLASIFICADORES = {
    "MIT License": "MIT", "BSD License": "BSD", "Apache Software License": "Apache-2.0",
    "Python Software Foundation License": "PSF-2.0", "ISC License (ISCL)": "ISC",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
}


def _norm(nombre: str) -> str:
    return re.sub(r"[-_.]+", "-", nombre).lower()


def entorno(plataforma: str) -> dict[str, str]:
    env = dict(default_environment())
    if plataforma == "windows":
        env.update(sys_platform="win32", platform_system="Windows", os_name="nt")
    return env


@dataclass
class Componente:
    nombre: str
    version: str
    licencia: str
    url: str
    textos: list[tuple[str, str]]  # (archivo, texto)
    autor: str = ""


def _indice(rutas_extra: list[str]) -> dict[str, Distribution]:
    indice: dict[str, Distribution] = {}
    for d in distributions(path=[*rutas_extra, *sys.path]):
        indice.setdefault(_norm(d.metadata["Name"]), d)
    return indice


def _resolver(indice: dict[str, Distribution], nombre: str, env: dict[str, str], extra: str = "",
              vistos: set[str] | None = None) -> set[str]:
    vistos = set() if vistos is None else vistos
    d = indice.get(_norm(nombre))
    if d is None:
        raise SystemExit(f"Falta instalar «{nombre}». Instala el entorno (pip install -e \".[dev]\") y repite.")
    for texto in d.requires or []:
        req = Requirement(texto)
        if req.marker is not None and not req.marker.evaluate({**env, "extra": extra}):
            continue
        if _norm(req.name) not in vistos:
            vistos.add(_norm(req.name))
            _resolver(indice, req.name, env, "", vistos)
    return vistos


def textos_licencia(d: Distribution) -> list[tuple[str, str]]:
    textos = []
    for f in d.files or []:
        if ".dist-info" in str(f.parent) and f.name.upper().startswith(_ARCHIVOS_LICENCIA):
            datos = Path(f.locate()).read_bytes()
            textos.append((f.name, datos.decode("utf-8", errors="replace").replace("\r\n", "\n").strip()))
    return sorted(textos)


def licencia(d: Distribution, textos: list[tuple[str, str]] | None = None) -> str:
    """Identificador SPDX: el que declara el paquete o, si no, el de sus clasificadores y su texto."""
    m = d.metadata
    if m.get("License-Expression"):
        return m["License-Expression"].strip()
    ids = [_CLASIFICADORES.get(c.split("::")[-1].strip(), c.split("::")[-1].strip())
           for c in m.get_all("Classifier") or [] if c.startswith("License ::")]
    texto = " ".join(t for _, t in (textos if textos is not None else textos_licencia(d)))
    if not ids or ids == ["BSD"]:
        if "Neither the name" in texto or "names of its contributors" in texto:
            return "BSD-3-Clause"
        if "Redistribution and use in source and binary forms" in texto:
            return "BSD-2-Clause"
        if "Permission is hereby granted, free of charge" in texto:
            return "MIT"
        if "Apache License" in texto and "Version 2.0" in texto:
            return "Apache-2.0"
    return " OR ".join(dict.fromkeys(ids)) or (m.get("License") or "desconocida").strip().splitlines()[0]


def es_permisiva(expresion: str) -> bool:
    partes = [p.strip("() ") for p in re.split(r"\s+(?:OR|AND)\s+", expresion)]
    revisar = any if " OR " in expresion else all
    return revisar(p in PERMISIVAS for p in partes)


_ETIQUETAS_URL = ("source", "sources", "source code", "repository", "github", "homepage", "home")


def _url(d: Distribution) -> str:
    """El repositorio o la página del proyecto (no las de donativos o soporte comercial)."""
    m = d.metadata
    urls = {}
    for u in m.get_all("Project-URL") or []:
        etiqueta, _, url = u.partition(",")
        urls.setdefault(etiqueta.strip().lower(), url.strip())
    for etiqueta in _ETIQUETAS_URL:
        if etiqueta in urls:
            return urls[etiqueta]
    return (m.get("Home-page") or "").strip()


def componentes(plataforma: str = "windows", rutas_extra: list[str] | None = None) -> tuple[list[Componente], list[Componente]]:
    """(los que se distribuyen con la app, los que solo se usan para desarrollar)."""
    indice = _indice(rutas_extra or [])
    env = entorno(plataforma)
    ejecucion = _resolver(indice, RAIZ, env)
    desarrollo = _resolver(indice, RAIZ, env, extra="dev") - ejecucion

    def armar(nombres: set[str]) -> list[Componente]:
        lista = []
        for n in nombres:
            d = indice[n]
            textos = textos_licencia(d)
            autor = (d.metadata.get("Author") or d.metadata.get("Author-email") or "").strip()
            lista.append(Componente(d.metadata["Name"], d.version, licencia(d, textos), _url(d), textos, autor))
        return sorted(lista, key=lambda c: c.nombre.lower())

    return armar(ejecucion), armar(desarrollo)


# ---------------------------------------------------------------- documento


_ENCABEZADO = """# Avisos de terceros · {app}

{app} usa los componentes de terceros que se listan abajo. Cada uno conserva su
licencia y sus avisos de copyright. Todas son licencias permisivas: permiten el uso
comercial y la modificación, y ninguna obliga a publicar el código de {app}.

Este archivo acompaña cualquier copia que se distribuya de la app (la carpeta del
programa o el ejecutable). Se genera con `python -m amsa_ht.scripts.generar_avisos`
a partir de las dependencias instaladas, resueltas como se instalan en Windows.

Revisado el {fecha}. La columna «Versión» es la que se revisó; pip puede instalar una
versión más nueva con la misma licencia.

## Componentes que se distribuyen con la app

| Componente | Versión | Licencia | Proyecto |
| --- | --- | --- | --- |
"""

_OTROS = """
## Otros componentes

| Componente | Licencia | Nota |
| --- | --- | --- |
| Barlow Condensed (fuente) | SIL Open Font License 1.1 | Copyright 2017 The Barlow Project Authors. Texto completo en `amsa_ht/static/fuentes/OFL-barlow-condensed.txt`. |
| IBM Plex Sans e IBM Plex Mono (fuentes) | SIL Open Font License 1.1 | Copyright 2019 IBM Corp. Texto completo en `amsa_ht/static/fuentes/OFL-ibm-plex.txt`. |
| Python 3.12 | PSF License 2.0 | Hoy se instala por separado. Si la app se empaqueta como ejecutable, el intérprete va dentro y su licencia se agrega a este archivo. |
| SQLite | Dominio público | Viene dentro de Python (módulo `sqlite3`). |
| Microsoft Edge WebView2 Runtime | Términos de Microsoft | Lo usa pywebview para dibujar la ventana en Windows. Viene con Windows 10 y 11; la app no lo redistribuye. |

El logotipo de DANA es una marca de su titular. Se incluye solo para el uso interno
de la app en DANA y no forma parte de ninguna licencia de este software.

## Solo para desarrollo (no se distribuyen)

Se instalan con `pip install -e ".[dev]"` para correr las pruebas; no viajan con la app.

| Componente | Versión | Licencia |
| --- | --- | --- |
"""


def documento(ejecucion: list[Componente], desarrollo: list[Componente], fecha: date | None = None) -> str:
    partes = [_ENCABEZADO.format(app=APP_NOMBRE, fecha=(fecha or date.today()).isoformat())]
    partes += [f"| {c.nombre} | {c.version} | {c.licencia} | {c.url} |\n" for c in ejecucion]
    partes.append(_OTROS)
    partes += [f"| {c.nombre} | {c.version} | {c.licencia} |\n" for c in desarrollo]
    partes.append("\n## Textos de las licencias\n\nCopia fiel de los archivos de licencia que publica cada componente.\n")
    vistos: dict[str, str] = {}
    for c in ejecucion:
        partes.append(f"\n### {c.nombre} {c.version} · {c.licencia}\n\n")
        if not c.textos:
            autor = f" (autor: {c.autor})" if c.autor else ""
            partes.append(f"Declara la licencia {c.licencia} en sus metadatos{autor}, pero el paquete no incluye "
                          f"archivo de licencia. Proyecto: {c.url}\n")
        for archivo, texto in c.textos:
            if texto in vistos:
                partes.append(f"`{archivo}`: mismo texto que {vistos[texto]}.\n")
                continue
            vistos[texto] = c.nombre
            partes.append(f"`{archivo}`\n\n```text\n{texto}\n```\n")
    return "".join(partes)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--revisar", action="store_true", help="solo revisa las licencias, sin escribir el archivo")
    p.add_argument("--plataforma", choices=("windows", "actual"), default="windows")
    p.add_argument("--buscar-en", action="append", default=[], metavar="CARPETA",
                   help="carpeta extra con .dist-info (p. ej. de wheels de Windows extraídos)")
    p.add_argument("--salida", type=Path, default=ARCHIVO)
    args = p.parse_args(argv)

    ejecucion, desarrollo = componentes(args.plataforma, args.buscar_en)
    no_permisivas = [c for c in ejecucion if not es_permisiva(c.licencia)]
    for c in ejecucion:
        print(f"  {'ok ' if es_permisiva(c.licencia) else '!! '} {c.nombre} {c.version}: {c.licencia}")
    if no_permisivas:
        print("\nRevisa estas licencias antes de distribuir:", ", ".join(c.nombre for c in no_permisivas))
        return 1
    if not args.revisar:
        args.salida.write_text(documento(ejecucion, desarrollo), encoding="utf-8")
        print(f"\nEscrito {args.salida} ({len(ejecucion)} componentes, {len(desarrollo)} de desarrollo).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
