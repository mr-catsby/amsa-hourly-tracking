"""Modelo de datos (16 tablas).

El registro base es el turno capturado (fecha de producción + turno + línea).
Los indicadores (EGP, D, R, C, cumplimiento) se CALCULAN desde estos registros;
nunca se guardan a mano.

Fechas y horas: hora local de planta, sin zona (México no cambia de horario
desde 2022). El 3° turno pertenece a la fecha en que empieza.
"""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Time,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

CONVENCION_NOMBRES = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

CATEGORIAS_PARO = ("no_planificado", "por_equipo", "planificado")


def ahora_local() -> datetime:
    """Hora de planta. SQLite guarda CURRENT_TIMESTAMP en UTC; la app escribe la hora local."""
    return datetime.now().replace(microsecond=0)
ROLES = ("supervisor", "calidad", "admin")


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=CONVENCION_NOMBRES)


# ---------------------------------------------------------------- catálogos


class Turno(Base):
    __tablename__ = "turno"

    id: Mapped[int] = mapped_column(primary_key=True)
    clave: Mapped[str] = mapped_column(String(2), unique=True)  # "1", "2", "3"
    nombre: Mapped[str] = mapped_column(String(10))  # "1°"
    hora_inicio: Mapped[time] = mapped_column(Time)
    hora_fin: Mapped[time] = mapped_column(Time)  # si fin < inicio, termina al día siguiente
    horas_disponibles: Mapped[float] = mapped_column(Float)
    orden: Mapped[int] = mapped_column(Integer)
    activo: Mapped[bool] = mapped_column(default=True)


class Linea(Base):
    __tablename__ = "linea"

    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(40), unique=True)
    activa: Mapped[bool] = mapped_column(default=True)


class NumeroParte(Base):
    """Catálogo de partes; hoy vive en las columnas EA:EL de cada hoja del reporte."""

    __tablename__ = "numero_parte"

    id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str] = mapped_column(String(30), unique=True)
    modelo: Mapped[str] = mapped_column(String(80))
    impresiones: Mapped[int] = mapped_column(Integer)
    metal_impresion_kg: Mapped[float | None] = mapped_column(Float)
    metal_molde_kg: Mapped[float | None] = mapped_column(Float)
    metal_sistema_kg: Mapped[float | None] = mapped_column(Float)
    inoculante_molde_g: Mapped[float | None] = mapped_column(Float)
    peso_corazon_kg: Mapped[float | None] = mapped_column(Float)
    peso_molde_kg: Mapped[float | None] = mapped_column(Float)
    operadores: Mapped[int | None] = mapped_column(Integer)
    costo_unitario: Mapped[float | None] = mapped_column(Float)
    activo: Mapped[bool] = mapped_column(default=True)

    __table_args__ = (CheckConstraint("impresiones >= 0", name="impresiones_no_negativas"),)


class AreaParo(Base):
    """Las 9 áreas del reporte y cómo cuentan en el EGP."""

    __tablename__ = "area_paro"

    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(40), unique=True)
    categoria: Mapped[str] = mapped_column(String(20))
    orden: Mapped[int] = mapped_column(Integer, default=0)

    subareas: Mapped[list[SubareaParo]] = relationship(back_populates="area")
    causas: Mapped[list[CausaParo]] = relationship(back_populates="area")

    __table_args__ = (
        CheckConstraint(
            "categoria IN ('no_planificado', 'por_equipo', 'planificado')", name="categoria_valida"
        ),
    )


class CategoriaArea(Base):
    """Cambio de categoría de un área a partir de una fecha.

    AreaParo.categoria es la categoría de origen (hoja Glosario); cada fila de aquí la
    reemplaza desde su fecha. Un turno usa la categoría vigente en su fecha de
    producción, así que un cambio no reclasifica los turnos anteriores.
    """

    __tablename__ = "categoria_area"

    id: Mapped[int] = mapped_column(primary_key=True)
    area_id: Mapped[int] = mapped_column(ForeignKey("area_paro.id"))
    categoria: Mapped[str] = mapped_column(String(20))
    vigente_desde: Mapped[date] = mapped_column(Date)
    motivo: Mapped[str] = mapped_column(String(300))
    creado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"))
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_local, server_default=func.current_timestamp())

    area: Mapped[AreaParo] = relationship()
    creado_por: Mapped[Usuario | None] = relationship()

    __table_args__ = (
        UniqueConstraint("area_id", "vigente_desde"),
        CheckConstraint("categoria IN ('no_planificado', 'planificado')", name="categoria_valida"),
    )


class SubareaParo(Base):
    __tablename__ = "subarea_paro"

    id: Mapped[int] = mapped_column(primary_key=True)
    area_id: Mapped[int] = mapped_column(ForeignKey("area_paro.id"))
    nombre: Mapped[str] = mapped_column(String(60))

    area: Mapped[AreaParo] = relationship(back_populates="subareas")

    __table_args__ = (UniqueConstraint("area_id", "nombre"),)


class CausaParo(Base):
    """Causa concreta. Algunas áreas (Calidad, Capacidad…) no tienen subárea."""

    __tablename__ = "causa_paro"

    id: Mapped[int] = mapped_column(primary_key=True)
    area_id: Mapped[int] = mapped_column(ForeignKey("area_paro.id"))
    subarea_id: Mapped[int | None] = mapped_column(ForeignKey("subarea_paro.id"))
    nombre: Mapped[str] = mapped_column(String(80))
    activa: Mapped[bool] = mapped_column(default=True)

    area: Mapped[AreaParo] = relationship(back_populates="causas")
    subarea: Mapped[SubareaParo | None] = relationship()
    encabezados: Mapped[list[EncabezadoExcel]] = relationship(back_populates="causa", order_by="EncabezadoExcel.id")

    __table_args__ = (UniqueConstraint("area_id", "subarea_id", "nombre"),)


class EncabezadoExcel(Base):
    """Encabezado de columna del REPORTE-PRODUCCION ("ÁREA|SUBÁREA|CAUSA") que corresponde a una causa.

    Una causa puede tener varios: el original, los de causas que se le fusionaron y los
    que se vinculen al cargar reportes nuevos. Así el importador la encuentra aunque el
    nombre visible, el área o la subárea se hayan cambiado en la app.
    """

    __tablename__ = "encabezado_excel"

    id: Mapped[int] = mapped_column(primary_key=True)
    clave: Mapped[str] = mapped_column(String(200), unique=True)
    causa_id: Mapped[int] = mapped_column(ForeignKey("causa_paro.id"))

    causa: Mapped[CausaParo] = relationship(back_populates="encabezados")


# ---------------------------------------------------------------- captura


class RegistroTurno(Base):
    __tablename__ = "registro_turno"

    id: Mapped[int] = mapped_column(primary_key=True)
    fecha_produccion: Mapped[date] = mapped_column(Date, index=True)
    turno_id: Mapped[int] = mapped_column(ForeignKey("turno.id"))
    linea_id: Mapped[int] = mapped_column(ForeignKey("linea.id"))
    team_leader: Mapped[str | None] = mapped_column(String(80))
    horas_disponibles: Mapped[float] = mapped_column(Float)  # copia del turno al capturar
    horas_extra: Mapped[float | None] = mapped_column(Float)  # en blanco por ahora
    # Ritmo al que corrió la DISA en este turno (moldes/h). Vacío = el de Configuración.
    # Mueve la meta por hora, el tiempo de ciclo y el T. muerto x operación.
    ritmo_moldes_h: Mapped[int | None] = mapped_column(Integer)
    #cómo se capturan los moldes por hora, contador (lectura de la DISA al cierre de cada hora
    #los moldes salen por diferencia) o moldes (captura manual). Los turnos que abre la app empiezan con el contador
    # Los moldes que ya existían antes de versión 2f-1 se quedan en moldes (server_default).
    modo_moldes: Mapped[str] = mapped_column(String(10), default="contador", server_default="moldes")
    contador_inicial: Mapped[int | None]= mapped_column(Integer) #Lectura inicial al iniciar el turno
    opero: Mapped[bool] = mapped_column(default=True)
    estado: Mapped[str] = mapped_column(String(10), default="borrador")
    creado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"))
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_local, server_default=func.current_timestamp())
    cerrado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"))
    cerrado_en: Mapped[datetime | None] = mapped_column(DateTime)

    turno: Mapped[Turno] = relationship()
    linea: Mapped[Linea] = relationship()
    creado_por: Mapped[Usuario | None] = relationship(foreign_keys=[creado_por_id])
    cerrado_por: Mapped[Usuario | None] = relationship(foreign_keys=[cerrado_por_id])
    produccion: Mapped[list[ProduccionParte]] = relationship(
        back_populates="registro", cascade="all, delete-orphan"
    )
    horas: Mapped[list[ProduccionHora]] = relationship(
        back_populates="registro", cascade="all, delete-orphan"
    )
    paros: Mapped[list[EventoParo]] = relationship(
        back_populates="registro", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("fecha_produccion", "turno_id", "linea_id"),
        CheckConstraint("estado IN ('borrador', 'cerrado')", name="estado_valido"),
        CheckConstraint("modo_moldes IN ('contador', 'moldes')", name="modo_moldes_valido"),
    )


class ProduccionParte(Base):
    """Moldes por número de parte. Producidos = vaciados + no vaciados."""

    __tablename__ = "produccion_parte"

    id: Mapped[int] = mapped_column(primary_key=True)
    registro_turno_id: Mapped[int] = mapped_column(
        ForeignKey("registro_turno.id", ondelete="CASCADE")
    )
    numero_parte_id: Mapped[int] = mapped_column(ForeignKey("numero_parte.id"))
    moldes_programados: Mapped[int | None] = mapped_column(Integer)
    moldes_vaciados: Mapped[int] = mapped_column(Integer, default=0)
    moldes_no_vaciados: Mapped[int] = mapped_column(Integer, default=0)
    desecho_corazon: Mapped[int] = mapped_column(Integer, default=0)

    registro: Mapped[RegistroTurno] = relationship(back_populates="produccion")
    numero_parte: Mapped[NumeroParte] = relationship()

    __table_args__ = (
        UniqueConstraint("registro_turno_id", "numero_parte_id"),
        CheckConstraint(
            "moldes_vaciados >= 0 AND moldes_no_vaciados >= 0 AND desecho_corazon >= 0",
            name="cantidades_no_negativas",
        ),
    )


class ProduccionHora(Base):
    """Moldes reales por intervalo (hora × hora). La meta se calcula con el ritmo vigente.
    
    En modo contador, 'lectura' es el contador de la DISA al cierre del intervalo y
    'moldes' se calcula al guardar (lectura - lectura anterior), para que todo lo demás
    siga leyendo 'moldes igual que antes.
    """

    __tablename__ = "produccion_hora"

    id: Mapped[int] = mapped_column(primary_key=True)
    registro_turno_id: Mapped[int] = mapped_column(
        ForeignKey("registro_turno.id", ondelete="CASCADE")
    )
    inicio: Mapped[datetime] = mapped_column(DateTime)
    fin: Mapped[datetime] = mapped_column(DateTime)
    moldes: Mapped[int] = mapped_column(Integer)

    registro: Mapped[RegistroTurno] = relationship(back_populates="horas")

    __table_args__ = (
        UniqueConstraint("registro_turno_id", "inicio"),
        CheckConstraint("fin > inicio", name="fin_despues_de_inicio"),
        CheckConstraint("moldes >= 0", name="moldes_no_negativos"),
        CheckConstraint("lectura IS NULL OR lectura >=0", name="lectura_no_negativa"),
    )


class EventoParo(Base):
    """Un paro. 'con_hora' lleva inicio y fin; 'acumulado' solo minutos y espera asignación."""

    __tablename__ = "evento_paro"

    id: Mapped[int] = mapped_column(primary_key=True)
    registro_turno_id: Mapped[int] = mapped_column(
        ForeignKey("registro_turno.id", ondelete="CASCADE")
    )
    causa_id: Mapped[int] = mapped_column(ForeignKey("causa_paro.id"))
    modo: Mapped[str] = mapped_column(String(10))
    inicio: Mapped[datetime | None] = mapped_column(DateTime)
    fin: Mapped[datetime | None] = mapped_column(DateTime)
    minutos: Mapped[int] = mapped_column(Integer)
    observaciones: Mapped[str | None] = mapped_column(String(300))
    capturado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"))
    capturado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_local, server_default=func.current_timestamp())

    registro: Mapped[RegistroTurno] = relationship(back_populates="paros")
    causa: Mapped[CausaParo] = relationship()
    asignaciones: Mapped[list[AsignacionAcumulado]] = relationship(
        back_populates="evento", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("minutos > 0", name="minutos_positivos"),
        CheckConstraint(
            "(modo = 'con_hora' AND inicio IS NOT NULL AND fin IS NOT NULL AND fin > inicio)"
            " OR (modo = 'acumulado' AND inicio IS NULL AND fin IS NULL)",
            name="modo_consistente",
        ),
    )


class AsignacionAcumulado(Base):
    """Minutos de un paro acumulado que el supervisor asigna a una hora del turno."""

    __tablename__ = "asignacion_acumulado"

    id: Mapped[int] = mapped_column(primary_key=True)
    evento_paro_id: Mapped[int] = mapped_column(ForeignKey("evento_paro.id", ondelete="CASCADE"))
    intervalo_inicio: Mapped[datetime] = mapped_column(DateTime)
    minutos: Mapped[int] = mapped_column(Integer)

    evento: Mapped[EventoParo] = relationship(back_populates="asignaciones")

    __table_args__ = (
        UniqueConstraint("evento_paro_id", "intervalo_inicio"),
        CheckConstraint("minutos > 0", name="minutos_positivos"),
    )


# ---------------------------------------------------------------- configuración y control


class Parametro(Base):
    """Valor configurable con fecha de vigencia. Un turno usa el valor vigente en su fecha."""

    __tablename__ = "parametro"

    id: Mapped[int] = mapped_column(primary_key=True)
    clave: Mapped[str] = mapped_column(String(40))
    valor: Mapped[float] = mapped_column(Float)
    vigente_desde: Mapped[date] = mapped_column(Date)
    motivo: Mapped[str | None] = mapped_column(String(200))
    creado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"))
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_local, server_default=func.current_timestamp())

    __table_args__ = (UniqueConstraint("clave", "vigente_desde"),)


class Usuario(Base):
    __tablename__ = "usuario"

    id: Mapped[int] = mapped_column(primary_key=True)
    usuario: Mapped[str] = mapped_column(String(40), unique=True)
    nombre: Mapped[str] = mapped_column(String(80))
    rol: Mapped[str] = mapped_column(String(12))
    hash_contrasena: Mapped[str | None] = mapped_column(String(255))  # Argon2id; nunca la contraseña
    # La contraseña que pone el administrador es temporal: se cambia al entrar.
    debe_cambiar_contrasena: Mapped[bool] = mapped_column(default=False, server_default="0")
    ultimo_acceso: Mapped[datetime | None] = mapped_column(DateTime)
    activo: Mapped[bool] = mapped_column(default=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_local, server_default=func.current_timestamp())

    __table_args__ = (CheckConstraint("rol IN ('supervisor', 'calidad', 'admin')", name="rol_valido"),)


class Bitacora(Base):
    """Toda alta, cambio o baja, con valor anterior y nuevo (control de registros IATF 16949)."""

    __tablename__ = "bitacora"

    id: Mapped[int] = mapped_column(primary_key=True)
    tabla: Mapped[str] = mapped_column(String(40))
    registro_id: Mapped[int] = mapped_column(Integer)
    accion: Mapped[str] = mapped_column(String(10))
    antes: Mapped[Any | None] = mapped_column(JSON)
    despues: Mapped[Any | None] = mapped_column(JSON)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"))
    fecha: Mapped[datetime] = mapped_column(DateTime, default=ahora_local, server_default=func.current_timestamp())
    motivo: Mapped[str | None] = mapped_column(String(300))

    __table_args__ = (CheckConstraint("accion IN ('alta', 'cambio', 'baja')", name="accion_valida"),)
