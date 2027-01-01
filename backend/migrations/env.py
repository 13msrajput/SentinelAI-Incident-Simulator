from alembic import context

from app.config import Settings
from app.db import create_db

if context.is_offline_mode():
    dialect = context.get_x_argument(as_dictionary=True).get("dialect", "sqlite")
    if dialect not in {"sqlite", "postgresql"}:
        raise ValueError("Unsupported migration dialect.")
    context.configure(dialect_name=dialect, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_db(Settings.load().database, migrate=True)
    try:
        with engine.connect() as connection:
            if connection.dialect.name == "postgresql":
                if (
                    connection.exec_driver_sql(
                        "SELECT current_schema()='sentinel' AND current_user='sentinel_migrate'"
                    ).scalar()
                    is not True
                ):
                    raise RuntimeError("Incorrect migration schema or role.")
                connection.commit()
            context.configure(connection=connection)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
