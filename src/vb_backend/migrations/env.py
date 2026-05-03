"""
Alembic environment script.

DB URL is read from `Settings` so it follows the .env file (no hardcoded
connection strings). SQLite gets `render_as_batch=True` to make ALTER TABLE
operations work via copy-and-swap.
"""
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

# Make `src.vb_backend.*` importable when alembic is invoked from the project root.
import os
import sys

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.vb_backend.core.config import settings  # noqa: E402
from src.vb_backend.db.engine import Base  # noqa: E402
import src.vb_backend.models.models  # noqa: F401, E402  — register models with Base


# Alembic Config object — reads alembic.ini.
config = context.config

# Programmatically inject the DB URL so we never hardcode it in alembic.ini.
config.set_main_option("sqlalchemy.url", settings.get_db_uri())

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _is_sqlite(url: str) -> bool:
    return url.startswith("sqlite")


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=_is_sqlite(url or ""),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=_is_sqlite(connection.engine.url.render_as_string(hide_password=False)),
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
