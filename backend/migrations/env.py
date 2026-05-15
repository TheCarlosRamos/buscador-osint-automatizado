import os
from logging.config import fileConfig

import sqlalchemy as sa
from alembic import context
from dotenv import load_dotenv
from sqlalchemy import engine_from_config, pool

# Importar os Models do backend e definir os Metadados
from database.connection import Base

caminho_env = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.env"))
load_dotenv(caminho_env)

# Configuração base do Alembic
config = context.config

# Configuração de Log
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Montar a URL dinamicamente e injetar no Alembic
user = os.getenv("POSTGRES_USER", "osint")
password = os.getenv("POSTGRES_PASSWORD", "osint_dev")
db = os.getenv("POSTGRES_DB", "osint_dev")
host = os.getenv("POSTGRES_HOST", "localhost")
port = os.getenv("POSTGRES_PORT", "5432")

DATABASE_URL = f"postgresql+psycopg://{user}:{password}@{host}:{port}/{db}"
config.set_main_option("sqlalchemy.url", DATABASE_URL)

target_metadata = Base.metadata


# Alembic's default ``alembic_version.version_num`` is VARCHAR(32), which
# crashes on revision ids longer than 32 chars (e.g.
# ``0014_search_creator_inquiry_agent`` is 33). Alembic 1.18 doesn't expose a
# kwarg for this width, so we pre-create / widen the table ourselves before
# alembic touches it. See issue #259.
def _ensure_version_table_width(connection: sa.engine.Connection) -> None:
    """Make sure alembic_version.version_num is at least VARCHAR(64).

    - Fresh DB: CREATE TABLE IF NOT EXISTS with the wide column. Alembic
      finds it on first ``run_migrations`` and uses it.
    - Legacy DB (column was VARCHAR(32) from a prior alembic-default
      install): ALTER TABLE widens in place.
    Both branches are idempotent, so re-running is safe.
    """
    connection.execute(
        sa.text(
            """
            CREATE TABLE IF NOT EXISTS alembic_version (
                version_num VARCHAR(64) NOT NULL,
                CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
            )
            """
        )
    )
    connection.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name = 'alembic_version'
                      AND column_name = 'version_num'
                      AND character_maximum_length < 64
                ) THEN
                    ALTER TABLE alembic_version
                        ALTER COLUMN version_num TYPE VARCHAR(64);
                END IF;
            END
            $$
            """
        )
    )
    connection.commit()


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        _ensure_version_table_width(connection)
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
