import sqlite3
from pathlib import Path

from sqlalchemy import URL, Engine, create_engine, event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import ConnectionPoolEntry

SCHEMA_REVISION = "0009_remediation"


def create_db(path: Path | URL, *, migrate: bool = False) -> Engine:
    if isinstance(path, URL):
        role = "sentinel_migrate" if migrate else "sentinel_api"
        if (path.username or "").split(".")[0] != role:
            raise ValueError("Incorrect database role for operation.")
        return create_engine(
            path,
            connect_args={"connect_timeout": 4, "prepare_threshold": None},
            pool_size=1 if migrate else 2,
            max_overflow=0,
            pool_timeout=1,
            pool_pre_ping=True,
            hide_parameters=True,
        )
    # Only Alembic may create the file. The serving process writes scoped domain rows.
    if migrate:
        path.parent.mkdir(parents=True, exist_ok=True)

    def connect() -> sqlite3.Connection:
        mode = "rwc" if migrate else "rw"
        return sqlite3.connect(
            f"{path.as_uri()}?mode={mode}", uri=True, timeout=1, check_same_thread=False
        )

    engine = create_engine(
        URL.create("sqlite", database=str(path)),
        creator=connect,
        pool_size=2,
        max_overflow=0,
        pool_timeout=1,
    )

    @event.listens_for(engine, "connect")
    def configure(connection: sqlite3.Connection, _: ConnectionPoolEntry) -> None:
        connection.execute("PRAGMA foreign_keys=ON")
        if migrate:
            connection.execute("PRAGMA journal_mode=WAL").fetchone()

    return engine


def schema_ready(engine: Engine) -> bool:
    try:
        with engine.connect() as connection:
            if engine.dialect.name == "postgresql" and not connection.scalar(
                text(
                    "SELECT current_user='sentinel_api' AND current_schema()='sentinel' "
                    "AND NOT rolsuper AND NOT rolbypassrls AND NOT rolcreaterole "
                    "AND NOT has_schema_privilege('sentinel','CREATE') "
                    "AND (SELECT count(*) FROM pg_class "
                    "WHERE relnamespace='sentinel'::regnamespace "
                    "AND relkind='r' AND relrowsecurity AND row_security_active(oid))=20 "
                    "AND has_function_privilege('sentinel.event_count()', 'EXECUTE') "
                    "FROM pg_roles WHERE rolname=current_user"
                )
            ):
                return False
            return connection.execute(
                text("SELECT version_num FROM alembic_version LIMIT 2")
            ).scalars().all() == [SCHEMA_REVISION]
    except SQLAlchemyError:
        return False
