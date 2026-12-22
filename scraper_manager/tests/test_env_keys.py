from db import FirecrawlKey
from providers.firecrawl import key_pool
from providers.firecrawl.key_pool import (
    load_env_firecrawl_keys,
    sync_firecrawl_keys_from_env,
)
from repos import create_firecrawl_key


def rows(db_session) -> dict[str, FirecrawlKey]:
    db_session.expire_all()
    return {row.api_key: row for row in db_session.query(FirecrawlKey)}


def test_load_skips_blanks_and_repeats(monkeypatch):
    monkeypatch.setattr(key_pool, "FIRECRAWL_API_KEYS", " fc-a , ,fc-b,fc-a")
    assert load_env_firecrawl_keys() == ["fc-a", "fc-b"]


def test_sync_adds_env_keys_and_leaves_admin_keys(db_session, monkeypatch):
    create_firecrawl_key(db_session, "manual", "fc-manual")
    monkeypatch.setattr(key_pool, "FIRECRAWL_API_KEYS", "fc-aaaa1111,fc-bbbb2222")
    sync_firecrawl_keys_from_env()

    keys = rows(db_session)
    assert keys["fc-aaaa1111"].name == "env ...1111"
    assert keys["fc-aaaa1111"].from_env and keys["fc-bbbb2222"].enabled
    assert (keys["fc-manual"].enabled, keys["fc-manual"].from_env) == (True, False)


def test_removed_env_key_is_disabled_and_comes_back(db_session, monkeypatch):
    monkeypatch.setattr(key_pool, "FIRECRAWL_API_KEYS", "fc-a,fc-b")
    sync_firecrawl_keys_from_env()

    monkeypatch.setattr(key_pool, "FIRECRAWL_API_KEYS", "fc-a")
    sync_firecrawl_keys_from_env()
    assert rows(db_session)["fc-b"].enabled is False

    monkeypatch.setattr(key_pool, "FIRECRAWL_API_KEYS", "fc-a,fc-b")
    sync_firecrawl_keys_from_env()
    assert rows(db_session)["fc-b"].enabled is True
