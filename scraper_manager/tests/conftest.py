import os

from dotenv import load_dotenv

load_dotenv()

# Tests run against their own database next to the app database;
# TEST_DB_NAME gives each of several pytest runs at once its own
TEST_DB_NAME = os.getenv("TEST_DB_NAME", "").strip() or "scraper_manager_test"
APP_DB_URL = os.getenv("DB_URL", "").strip() or (
    "postgresql+psycopg://scraper_manager:scraper_manager@localhost:5436/scraper_manager"
)
TEST_DB_URL = APP_DB_URL.rsplit("/", 1)[0] + "/" + TEST_DB_NAME
os.environ["DB_URL"] = TEST_DB_URL
# No self-hosted Firecrawl from .env; tests use fakes
os.environ["SELF_HOSTED_FIRECRAWL_URL"] = ""
os.environ["SELF_HOSTED_FIRECRAWL_API_KEY"] = ""
# Tests that answer as a worker turn heartbeats on themselves
os.environ["WORKER_HEARTBEAT_SECONDS"] = "0"
# The timeout defaults to the interval; 0 fails every heartbeat
os.environ["WORKER_HEARTBEAT_TIMEOUT_SECONDS"] = "15"

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from db import SessionLocal, engine


def _create_test_database():
    admin = create_engine(APP_DB_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        exists = connection.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"),
            {"name": TEST_DB_NAME},
        )
        if not exists:
            connection.execute(text(f'CREATE DATABASE "{TEST_DB_NAME}"'))
    admin.dispose()


@pytest.fixture(scope="session", autouse=True)
def test_database():
    """Create the test database once and migrate it to head."""
    _create_test_database()
    command.upgrade(Config("alembic.ini"), "head")
    yield
    engine.dispose()


@pytest.fixture(autouse=True)
def clean_tables():
    """Empty every table before each test."""
    with engine.begin() as connection:
        tables = connection.scalars(
            text(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                "AND tablename <> 'alembic_version'"
            )
        ).all()
        if tables:
            connection.execute(text(f"TRUNCATE {', '.join(tables)} CASCADE"))


@pytest.fixture
def db_session():
    with SessionLocal() as session:
        yield session


@pytest.fixture(autouse=True)
def no_real_cloud_api(monkeypatch):
    """A closed local port as every cloud API, unless a test uses a fake."""
    from providers.exa import client as exa_client
    from providers.firecrawl import client as firecrawl_client
    from providers.tavily import client as tavily_client
    from providers.tinyfish import client as tinyfish_client
    from services import credits

    closed = "http://127.0.0.1:9"
    monkeypatch.setattr(tavily_client, "TAVILY_BASE_URL", closed)
    monkeypatch.setattr(exa_client, "EXA_BASE_URL", closed)
    for name in ("FETCH", "SEARCH", "WALLET"):
        monkeypatch.setattr(tinyfish_client, f"TINYFISH_{name}_URL", closed)
    monkeypatch.setattr(firecrawl_client, "FIRECRAWL_BASE_URL", "http://127.0.0.1:9/v2")
    monkeypatch.setattr(credits, "FIRECRAWL_CREDITS_CHECK_SECONDS", 0)


@pytest.fixture(autouse=True)
def cache_off(monkeypatch):
    """No response cache, so repeat requests reach a provider; test_cache.py sets a TTL."""
    from services import response_cache

    monkeypatch.setattr(response_cache, "CACHE_TTL_SECONDS", 0)


@pytest.fixture(autouse=True)
def self_hosted_unsupported(monkeypatch):
    """The default SELF_HOSTED_UNSUPPORTED, whatever the local .env says."""
    from providers.firecrawl import client as firecrawl_client

    default = {"json", "screenshot", "search"}
    monkeypatch.setattr(firecrawl_client, "SELF_HOSTED_UNSUPPORTED", default)


@pytest.fixture
def fake_firecrawl(monkeypatch):
    """A fake Firecrawl the pool's requests go to."""
    from providers.firecrawl import client as firecrawl_client
    from tests.fake_firecrawl import FakeFirecrawl

    fake = FakeFirecrawl()
    monkeypatch.setattr(firecrawl_client, "FIRECRAWL_BASE_URL", fake.base_url)
    yield fake
    fake.close()


@pytest.fixture
def fake_cloud(monkeypatch):
    """1 fake server behind the Tavily, Exa, and TinyFish APIs."""
    from providers.exa import client as exa_client
    from providers.tavily import client as tavily_client
    from providers.tinyfish import client as tinyfish_client
    from tests.fake_firecrawl import FakeFirecrawl

    fake = FakeFirecrawl()
    monkeypatch.setattr(tavily_client, "TAVILY_BASE_URL", fake.base_url)
    monkeypatch.setattr(exa_client, "EXA_BASE_URL", fake.base_url)
    for name in ("FETCH", "SEARCH", "WALLET"):
        url = f"{fake.base_url}/{name.lower()}"
        monkeypatch.setattr(tinyfish_client, f"TINYFISH_{name}_URL", url)
    yield fake
    fake.close()


@pytest.fixture
def fake_self_hosted(monkeypatch):
    """A fake self-hosted Firecrawl the proxy tries first."""
    from providers.firecrawl import client as firecrawl_client
    from tests.fake_firecrawl import FakeFirecrawl

    fake = FakeFirecrawl()
    monkeypatch.setattr(firecrawl_client, "SELF_HOSTED_FIRECRAWL_URL", fake.base_url)
    yield fake
    fake.close()
