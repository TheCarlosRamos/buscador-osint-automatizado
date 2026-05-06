import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

caminho_env = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.env"))
load_dotenv(caminho_env)

# At runtime the FastAPI app connects as the least-privilege api_worker role
# (issue #78). When APP_DB_USER is unset (e.g. during Alembic migrations or
# in environments where init_roles.sh hasn't run yet) we fall back to the
# superuser credentials so the existing dev workflow keeps working.
user = os.getenv("APP_DB_USER") or os.getenv("POSTGRES_USER", "osint")
password = os.getenv("APP_DB_PASSWORD") or os.getenv("POSTGRES_PASSWORD", "osint_dev")
db = os.getenv("POSTGRES_DB", "osint_dev")
host = os.getenv("POSTGRES_HOST", "localhost")
port = os.getenv("POSTGRES_PORT", "5432")

DATABASE_URL = f"postgresql+psycopg://{user}:{password}@{host}:{port}/{db}"

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()
