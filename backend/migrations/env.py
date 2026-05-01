import os
from logging.config import fileConfig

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
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
