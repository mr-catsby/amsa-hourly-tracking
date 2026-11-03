# Avisos de terceros · AMSA – Hourly Tracking

AMSA – Hourly Tracking usa los componentes de terceros que se listan abajo. Cada uno conserva su
licencia y sus avisos de copyright. Todas son licencias permisivas: permiten el uso
comercial y la modificación, y ninguna obliga a publicar el código de AMSA – Hourly Tracking.

Este archivo acompaña cualquier copia que se distribuya de la app (la carpeta del
programa o el ejecutable). Se genera con `python -m amsa_ht.scripts.generar_avisos`
a partir de las dependencias instaladas, resueltas como se instalan en Windows.

Revisado el 2026-10-29. La columna «Versión» es la que se revisó; pip puede instalar una
versión más nueva con la misma licencia.

## Componentes que se distribuyen con la app

| Componente | Versión | Licencia | Proyecto |
| --- | --- | --- | --- |
| alembic | 1.20.1 | MIT | https://github.com/sqlalchemy/alembic/ |
| annotated-doc | 0.0.5 | MIT | https://github.com/fastapi/annotated-doc |
| annotated-types | 0.8.0 | MIT | https://github.com/annotated-types/annotated-types |
| anyio | 4.15.1 | MIT | https://github.com/agronholm/anyio |
| argon2-cffi | 25.1.0 | MIT | https://github.com/hynek/argon2-cffi |
| argon2-cffi-bindings | 26.1.0 | MIT | https://github.com/hynek/argon2-cffi-bindings |
| bottle | 0.13.4 | MIT | https://github.com/bottlepy/bottle |
| cffi | 2.1.1 | MIT-0 | https://github.com/python-cffi/cffi |
| click | 8.5.0 | BSD-3-Clause | https://github.com/pallets/click/ |
| clr_loader | 0.3.1 | MIT | https://github.com/pythonnet/clr-loader |
| et_xmlfile | 2.0.0 | MIT | https://foss.heptapod.net/openpyxl/et_xmlfile |
| fastapi | 0.162.0 | MIT | https://github.com/fastapi/fastapi |
| h11 | 0.16.0 | MIT | https://github.com/python-hyper/h11 |
| idna | 3.20 | BSD-3-Clause | https://github.com/kjd/idna |
| itsdangerous | 2.2.0 | BSD-3-Clause | https://github.com/pallets/itsdangerous/ |
| Jinja2 | 3.1.6 | BSD-3-Clause | https://github.com/pallets/jinja/ |
| Mako | 1.4.3 | MIT | https://www.makotemplates.org/ |
| MarkupSafe | 3.0.4 | BSD-3-Clause | https://github.com/pallets/markupsafe/ |
| openpyxl | 3.1.5 | MIT | https://foss.heptapod.net/openpyxl/openpyxl |
| opentelemetry-api | 1.45.1 | Apache-2.0 | https://github.com/open-telemetry/opentelemetry-python |
| proxy_tools | 0.1.0 | MIT | http://github.com/jtushman/proxy_tools |
| pycparser | 3.12 | BSD-3-Clause | https://github.com/eliben/pycparser |
| pydantic | 2.14.1 | MIT | https://github.com/pydantic/pydantic |
| pydantic_core | 2.50.1 | MIT | https://github.com/pydantic/pydantic/tree/main/pydantic-core |
| python-multipart | 0.0.32 | Apache-2.0 | https://github.com/Kludex/python-multipart |
| pythonnet | 3.2.1 | MIT | https://github.com/pythonnet/pythonnet |
| pywebview | 6.2.1 | BSD-3-Clause | https://github.com/r0x0r/pywebview |
| SQLAlchemy | 2.1.6 | MIT | https://github.com/sqlalchemy/sqlalchemy |
| starlette | 1.10.0 | BSD-3-Clause | https://github.com/Kludex/starlette |
| typing-inspection | 0.4.4 | MIT | https://github.com/pydantic/typing-inspection |
| typing_extensions | 4.16.0 | PSF-2.0 | https://github.com/python/typing_extensions |
| uvicorn | 0.54.0 | BSD-3-Clause | https://github.com/Kludex/uvicorn |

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
| certifi | 2026.10.23 | MPL-2.0 |
| colorama | 0.4.6 | BSD-3-Clause |
| httpcore | 1.0.9 | BSD-3-Clause |
| httpx | 0.28.1 | BSD-3-Clause |
| iniconfig | 2.3.1 | MIT |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause |
| pluggy | 1.7.0 | MIT |
| Pygments | 2.21.0 | BSD-2-Clause |
| pytest | 9.1.1 | MIT |
