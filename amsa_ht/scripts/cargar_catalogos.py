"""Carga áreas, causas de paro y números de parte desde el REPORTE-PRODUCCION (.xlsx).

Uso:
    python -m amsa_ht.scripts.cargar_catalogos "C:\\ruta\\REPORTE-PRODUCCION-DISA-FUSION-SEPTIEMBRE-2026.xlsx"
    python -m amsa_ht.scripts.cargar_catalogos REPORTE.xlsx --simular       # muestra qué haría, sin guardar
    python -m amsa_ht.scripts.cargar_catalogos REPORTE.xlsx --ver-nombres   # encabezado original → nombre visible

Se puede correr cada mes: solo agrega lo nuevo y registra en la bitácora los
cambios a números de parte que ya existían.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from amsa_ht.config import APP_NOMBRE, cargar
from amsa_ht.db.arranque import preparar_base
from amsa_ht.db.sesion import crear_fabrica
from amsa_ht.servicios.catalogos import ReporteInvalido, guardar, leer_reporte


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=f"{APP_NOMBRE}: carga de catálogos desde el REPORTE-PRODUCCION")
    p.add_argument("archivo", type=Path, help="ruta del .xlsx")
    p.add_argument("--hoja", help="hoja de día a leer (por defecto, la primera: 1)")
    p.add_argument("--simular", action="store_true", help="muestra el resultado sin guardar nada")
    p.add_argument("--ver-nombres", action="store_true", help="lista cada encabezado y su nombre visible")
    args = p.parse_args(argv)

    if not args.archivo.is_file():
        print(f"No encuentro el archivo: {args.archivo}", file=sys.stderr)
        return 2
    try:
        lectura = leer_reporte(args.archivo, args.hoja)
    except ReporteInvalido as e:
        print(f"El archivo no tiene el formato esperado: {e}", file=sys.stderr)
        return 2

    config = cargar()
    motor = preparar_base(config)
    with crear_fabrica(motor)() as sesion:
        res = guardar(sesion, lectura, confirmar=not args.simular)
        if args.simular:
            sesion.rollback()
    motor.dispose()

    titulo = "SIMULACIÓN (no se guardó nada)" if args.simular else f"Guardado en {config.ruta_db}"
    print(f"\n{titulo}\nHoja leída: {res.hoja}\n")
    print(f"  Áreas nuevas ............ {res.areas_nuevas}")
    print(f"  Subáreas nuevas ......... {res.subareas_nuevas}")
    print(f"  Causas nuevas ........... {res.causas_nuevas}   (ya existían: {res.causas_existentes})")
    if res.encabezados_vinculados:
        print(f"  Encabezados vinculados .. {res.encabezados_vinculados}   (a causas con el mismo nombre)")
    print(f"  Números de parte nuevos . {res.partes_nuevas}")
    print(f"  Números actualizados .... {res.partes_actualizadas}   (sin cambio: {res.partes_sin_cambio})")
    if res.omitidas:
        print("\n  Filas omitidas:")
        for fila, motivo in res.omitidas:
            print(f"    fila {fila}: {motivo}")
    if args.ver_nombres:
        print("\n  Encabezado del Excel → nombre en la app")
        for original, visible in res.nombres:
            marca = "  " if original.lower() == visible.lower() else "* "
            print(f"  {marca}{original:<50} → {visible}")
        print("\n  * = se corrigió ortografía o acentos")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
