"""Entorno de Alembic. La app lo corre al arrancar (amsa_ht.db.migrar) y también
se puede usar a mano en desarrollo:  alembic revision --autogenerate -m "..."
"""

from alembic import context

from amsa_ht.db.modelos import Base

config = context.config
target_metadata = Base.metadata


def _url() -> str:
    url = config.get_main_option("sqlalchemy.url")
    if url:
        return url
    from amsa_ht.config import asegurar_dir_local, cargar

    cfg = cargar()
    asegurar_dir_local(cfg)
    return cfg.url_db


def _configurar(**kwargs) -> None:
    context.configure(
        target_metadata=target_metadata,
        render_as_batch=True,  # SQLite no soporta ALTER completo: Alembic recrea la tabla
        compare_type=True,
        **kwargs,
    )


def correr_offline() -> None:
    _configurar(url=_url(), literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def correr_online() -> None:
    conexion = config.attributes.get("connection")
    if conexion is not None:
        _configurar(connection=conexion)
        with context.begin_transaction():
            context.run_migrations()
        return

    from amsa_ht.db.sesion import crear_motor

    motor = crear_motor(_url())
    with motor.connect() as conexion:
        conexion.exec_driver_sql("PRAGMA foreign_keys=OFF")  # ver amsa_ht.db.migrar.actualizar_esquema
        conexion.commit()
        _configurar(connection=conexion)
        with context.begin_transaction():
            context.run_migrations()
    motor.dispose()


if context.is_offline_mode():
    correr_offline()
else:
    correr_online()
