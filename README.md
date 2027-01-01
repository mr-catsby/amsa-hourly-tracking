# AMSA – Hourly Tracking

Captura y tableros de la línea de moldeo DISA de DANA Autometales. App de escritorio: corre en la PC del supervisor, guarda en una base SQLite local y no necesita internet. El fileserver solo recibe respaldos y exportaciones.

## Instalar en la PC de desarrollo (Windows, PowerShell)

Usa una carpeta local fuera de OneDrive, por ejemplo `C:\Users\<usuario>\dev\amsa-hourly-tracking`.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1          # si está bloqueado: Set-ExecutionPolicy -Scope Process Bypass
python -m pip install --upgrade pip
pip install -e ".[dev]"
python -m pytest                      # 268 pruebas
python -m amsa_ht.scripts.cargar_catalogos "C:\ruta\REPORTE-PRODUCCION-DISA-FUSION.xlsx"
python -m amsa_ht.escritorio          # abre la ventana
```

Al abrir, la app crea la base en `%LOCALAPPDATA%\AMSA-HT\amsa_ht.db`, la lleva a la última versión del esquema y carga turnos y parámetros iniciales. La primera vez pide crear la cuenta de administrador; después, cada persona entra con su usuario (Configuración → Usuarios). En la misma carpeta queda `sesion.key`, la llave que firma la sesión: no se copia a otras PC ni al fileserver. Antes de aplicar una actualización del esquema, la app copia la base a `respaldos\antes-de-<versión>-…db` en esa carpeta. Los catálogos (áreas, causas de paro y números de parte) salen del reporte mensual con `cargar_catalogos`.

## Comandos

| Comando | Qué hace |
| --- | --- |
| `python -m amsa_ht.escritorio` | Abre la app en su ventana de escritorio |
| `uvicorn amsa_ht.main:crear_app --factory --reload` | Modo desarrollo en el navegador, se recarga al guardar |
| `python -m pytest` | Corre las pruebas (cada prueba usa una base temporal) |
| `python -m amsa_ht.scripts.cargar_catalogos REPORTE.xlsx` | Carga áreas, causas y números de parte sin preguntar (en la app, mejor Configuración → Cargar reporte, que muestra qué cambia antes de guardar). `--simular` muestra el resultado sin guardar; `--ver-nombres` lista cada encabezado y su nombre corregido |
| `python -m amsa_ht.scripts.generar_tokens` | Regenera `static/css/tokens.css` después de reemplazar `amsa_ht/diseno/tokens.json` |
| `python -m amsa_ht.scripts.generar_avisos` | Regenera `THIRD-PARTY-NOTICES.md` (licencias de terceros) después de cambiar dependencias; `--revisar` solo verifica que todas sean permisivas |
| `alembic revision --autogenerate -m "..."` | Crea una migración después de cambiar `amsa_ht/db/modelos.py` |

## Variables de entorno opcionales

| Variable | Para qué |
| --- | --- |
| `AMSA_HT_DATOS` | Otra carpeta local para la base. No se acepta una unidad de red. |
| `AMSA_HT_RESPALDOS` | Carpeta del fileserver para respaldos, p. ej. `\\fileserver\Produccion\AMSA-HT` |

## Estructura

```text
amsa_ht/
├─ config.py          nombre visible (APP_*), rutas y protección contra base en red
├─ main.py            app web (FastAPI): rutas y plantillas
├─ escritorio.py      ventana de escritorio (pywebview) sobre 127.0.0.1
├─ db/
│  ├─ modelos.py      16 tablas (encabezado_excel: encabezados del reporte por causa; categoria_area: categoría con vigencia)
│  ├─ sesion.py       motor SQLite (llaves foráneas, WAL)
│  ├─ migrar.py       aplica migraciones al arrancar (respaldo previo en arranque.py)
│  ├─ semilla.py      turnos, línea y parámetros iniciales
│  └─ migraciones/    Alembic
├─ servicios/
│  ├─ parametros.py   parámetros con vigencia, validación y bitácora
│  ├─ catalogos.py    lectura del REPORTE-PRODUCCION y carga de catálogos
│  ├─ catalogo_paros.py  editor de causas: agregar, renombrar, mover, desactivar, fusionar
│  ├─ categorias.py   categoría de cada área con fecha de vigencia (la que cuenta en cada turno)
│  ├─ catalogo_partes.py números de parte: agregar, editar, desactivar
│  ├─ carga_reporte.py   subir el reporte, vista previa, crear o vincular encabezados nuevos
│  ├─ captura.py      abrir turno y producción por número de parte
│  ├─ paros.py        paros con hora y acumulados, ventana del turno, traslapes
│  ├─ usuarios.py     cuentas locales, contraseñas Argon2id, roles y permisos
│  ├─ cierre.py       cierre y reapertura del turno, corrección de programados, historial
│  ├─ egp.py          EGP del turno: D, R, C y semáforos contra los objetivos vigentes
│  ├─ tablero.py      EGP por día y por mes (suma de minutos de los turnos)
│  ├─ tiempo_muerto.py  Pareto del mes por área y por causa
│  └─ horas.py        hora × hora: moldes por hora, acumulados asignados, ritmo del turno
├─ dominio/           cálculos puros: producción, eficiencia, cumplimiento, semáforo, intervalos, T. muerto x op. y EGP.
├─ scripts/           cargar_catalogos, generar_tokens
├─ diseno/tokens.json copia del sistema de diseño (colores, tipografía, espaciado)
├─ web/
│  ├─ plantillas.py   motor de plantillas y filtros (miles, %, fechas)
│  ├─ sesion.py       inicio de sesión, cierre por inactividad y permisos por rol
│  ├─ rutas/          inicio, captura, horas, tiempo_muerto, cuentas, configuracion
│  └─ plantillas/     Jinja2 (_componentes.html: semáforo, aviso de error, selector de causa)
└─ static/            css (fuentes, tokens, app), fuentes woff2, imágenes
tests/                pytest
```

## Nombre de la app

El nombre visible está solo en `amsa_ht/config.py` (`APP_SIGLA`, `APP_DESCRIPTOR`). El nombre interno (`amsa_ht`, carpeta `AMSA-HT`, variables `AMSA_HT_*`) no se cambia una vez que haya datos en planta.

## Estado

- [x] Entrega 1a: esqueleto, ventana de escritorio, barra superior y protección contra base en red.
- [x] Entrega 1b: 14 tablas, migración inicial, base creada al arrancar, turnos y parámetros vigentes.
- [x] Entrega 1c: catálogos desde el Excel (9 áreas, 9 subáreas, 96 causas, 91 números de parte), migración 0002, tokens del sistema de diseño y fuentes empaquetadas.
- [x] Entrega 2a: pantalla Captura: abrir el turno (sin duplicar), moldes programados, vaciados y no vaciados por número de parte, totales y semáforo de cumplimiento.
- [x] Entrega 2b: paros del turno con hora (24 h, el 3° cruza la medianoche) o acumulados, causa del catálogo, validación de traslapes y de tiempo del turno, totales por categoría.
- [x] Entrega 2c: pantalla Hora × hora: moldes producidos por hora (contador de la DISA) contra la meta del ritmo, paros repartidos por hora, asignación de acumulados, T. muerto x operación y ritmo del turno (190–220, migración 0003). Los moldes no vaciados ya no son causa de paro: el paro por equipo se calcula (no vaciados × ciclo).
- [x] Entrega 2d-1: cuentas locales (supervisor, Calidad, administrador) con contraseña Argon2id, primer administrador, contraseña temporal, cierre de sesión por inactividad (2 h), Configuración → Usuarios y autoría en turnos, paros y ritmo (migración 0004).
- [x] Entrega 2d-2: cierre de turno con revisión previa (pendientes que impiden cerrar y avisos que se confirman), reapertura por Calidad o Admin con motivo, programados que el supervisor captura una vez y solo Calidad o Admin corrigen con motivo, historial del turno y fechas de la bitácora en hora de planta. `THIRD-PARTY-NOTICES.md` con las licencias de terceros.
- [x] Entrega 2e-1: Configuración → Causas de paro para Calidad y Admin: buscar, agregar causas y subáreas, renombrar, mover, desactivar y fusionar; varios encabezados de Excel por causa (migración 0005), motivo obligatorio cuando un cambio reclasifica paros ya capturados, respaldo automático de la base antes de cada migración.
- [x] Entrega 2e-2: Configuración → Números de parte (agregar, editar, desactivar; motivo si cambian las impresiones de una parte con turnos) y Configuración → Cargar reporte: vista previa sin guardar, crear o vincular cada encabezado de paro nuevo (sugiere la causa con el mismo nombre), decidir parte por parte si se aplican los cambios del Excel; el ruido de decimales del Excel ya no cuenta como cambio.
- [x] Entrega 2e-3: Configuración → Categorías: cambio de categoría de un área con fecha desde la que aplica (migración 0006); cada turno usa la categoría vigente en su fecha, así que los turnos anteriores no se reclasifican; un cambio retroactivo dice cuántos turnos toca y pide confirmarlo; los cambios programados se pueden quitar antes de que apliquen; todo con motivo y bitácora.
- [x] Entrega 3a: EGP del turno (D × R × C) en Captura, con semáforo contra el objetivo. Tiempo planeado = turno − paros planificados; D = (planeado − no planificados − paro por equipo) ÷ planeado; R = vaciados × ciclo ÷ tiempo operativo; C = 100 − desecho objetivo mientras no se capture el desecho real. Los minutos se guardan para sumar día y mes sin promediar porcentajes.
- [x] Entrega 3b: tablero del mes en Resumen: EGP, D, R y C del mes con semáforo, tabla por día con el EGP de cada turno (liga a su captura) y del día; día y mes suman minutos de sus turnos (no promedian porcentajes); C pondera el desecho vigente de cada día; cuenta turnos en borrador y cerrados, no los que no operaron.
- [x] Entrega 3c: pantalla Tiempo muerto: Pareto del mes por área y por causa (minutos, paros, %, % acumulado, barra y corte del 80 %), filtro por turno y por tipo de paro (los que restan disponibilidad, planificados o todos); el paro por equipo entra como «Moldes no vaciados»; cada paro usa la categoría vigente en su fecha.
- [ ] Fase 2: importación del histórico del reporte, exportación y respaldos.

## Licencias de terceros

`THIRD-PARTY-NOTICES.md` lista cada componente de terceros que viaja con la app, su licencia y el texto completo de cada una; acompaña cualquier copia que se distribuya. Todas son permisivas (MIT, BSD, Apache 2.0, PSF, OFL): permiten uso comercial y ninguna obliga a publicar el código. Una prueba avisa si una dependencia nueva no está en el archivo o no tiene licencia permisiva.

## Fuentes

Barlow Condensed e IBM Plex (Sans y Mono) van en `amsa_ht/static/fuentes/`, bajo la licencia SIL Open Font License 1.1 (archivos `OFL-*.txt`).
