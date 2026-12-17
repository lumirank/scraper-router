import os
from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from utils.logger import get_logger

logger = get_logger(__name__)

# Used when DB_URL is unset or blank; matches the docker-compose.yml container
DB_DEFAULT_URL = "postgresql+psycopg://scraper_manager:scraper_manager@localhost:5436/scraper_manager"
DB_URL = os.getenv("DB_URL", "").strip() or DB_DEFAULT_URL
# Seconds a new connection waits for Postgres before failing
DB_CONNECT_TIMEOUT_SECONDS = 5

engine = create_engine(
    DB_URL,
    pool_pre_ping=True,
    connect_args={"connect_timeout": DB_CONNECT_TIMEOUT_SECONDS},
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """One session per request, closed after the response."""
    with SessionLocal() as session:
        yield session


def database_ready() -> bool:
    """True when Postgres answers SELECT 1."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError as e:
        logger.error(f"Postgres unreachable: {e}")
        return False
