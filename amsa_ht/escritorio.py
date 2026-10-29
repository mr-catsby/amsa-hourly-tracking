"""Abre la app como programa de escritorio: servidor local en 127.0.0.1 + ventana pywebview.

Uso:  python -m amsa_ht.escritorio
Sin pywebview instalado, abre el navegador predeterminado en la misma dirección.
"""

from __future__ import annotations

import socket
import threading
import time
import webbrowser

import uvicorn

from amsa_ht.config import APP_NOMBRE, cargar
from amsa_ht.main import crear_app


def _puerto_libre(host: str) -> int:
    with socket.socket() as s:
        s.bind((host, 0))
        return s.getsockname()[1]


def _esperar_servidor(host: str, puerto: int, limite_s: float = 15.0) -> bool:
    fin = time.monotonic() + limite_s
    while time.monotonic() < fin:
        try:
            with socket.create_connection((host, puerto), timeout=0.3):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def main() -> None:
    config = cargar()
    app = crear_app(config)  # crea la carpeta local, migra la base y siembra datos iniciales
    puerto = config.puerto or _puerto_libre(config.host)

    servidor = uvicorn.Server(uvicorn.Config(app, host=config.host, port=puerto, log_level="warning"))
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    if not _esperar_servidor(config.host, puerto):
        raise SystemExit(f"{APP_NOMBRE} no pudo arrancar su servidor local.")

    url = f"http://{config.host}:{puerto}/"
    try:
        import webview
    except ImportError:
        webbrowser.open(url)
        print(f"{APP_NOMBRE} abierta en {url} (Ctrl+C para salir)")
        try:
            hilo.join()
        except KeyboardInterrupt:
            pass
    else:
        webview.create_window(APP_NOMBRE, url, width=1440, height=900, min_size=(1024, 700))
        webview.start()
    servidor.should_exit = True
    app.state.motor.dispose()


if __name__ == "__main__":
    main()
