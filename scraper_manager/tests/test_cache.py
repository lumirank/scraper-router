from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app import app
from db import CachedResponse
from repos import create_api_key, create_provider_key, create_user
from services import response_cache
from tests.fake_firecrawl import page_reply
from utils import hash_password, hash_token

CLIENT_KEY = "sc_client_test_key"
HEADERS = {"Authorization": f"Bearer {CLIENT_KEY}"}
URL = "https://example.com"


@pytest.fixture
def client(db_session, fake_firecrawl, monkeypatch):
    """A signed in browser that also holds a client key; the cache is on."""
    monkeypatch.setattr(response_cache, "CACHE_TTL_SECONDS", 600)
    create_api_key(db_session, "pda", "client", hash_token(CLIENT_KEY), "sc_client")
    create_provider_key(db_session, "firecrawl_cloud", "a", "fc-a")
    create_user(db_session, "admin", hash_password("admin-pass"))
    fake_firecrawl.replies["fc-a"] = page_reply("# One")
    with TestClient(app) as test_client:
        test_client.post(
            "/auth/login", json={"username": "admin", "password": "admin-pass"}
        )
        yield test_client


def scrape(client, **fields):
    return client.post("/scrape", json={"url": URL, **fields}, headers=HEADERS).json()


def age_entries(db_session, seconds):
    created_at = datetime.now(UTC) - timedelta(seconds=seconds)
    db_session.execute(update(CachedResponse).values(created_at=created_at))
    db_session.commit()


def test_repeat_request_served_from_cache(client, fake_firecrawl):
    first = scrape(client, formats=["markdown", "links"])
    # Format order, provider list, and timeout do not change the result
    second = scrape(
        client,
        formats=["links", "markdown"],
        providers="crawl4ai,firecrawl_cloud",
        timeout_ms=5000,
    )

    assert len(fake_firecrawl.requests) == 1
    assert (first["served_by"], first["cached_at"]) == ("cloud_api", None)
    assert (second["served_by"], second["provider"]) == ("cache", "firecrawl_cloud")
    assert second["cached_at"] is not None
    assert second["data"] == first["data"]
    assert second["call_id"] != first["call_id"]

    hit, miss = client.get("/admin/calls").json()["calls"]
    assert (hit["cache_status"], miss["cache_status"]) == ("hit", "miss")
    assert (hit["status"], hit["served_by"], hit["provider"]) == (
        "completed",
        "cache",
        "firecrawl_cloud",
    )
    assert client.get("/admin/calls?served_by=cache").json()["total"] == 1
    stats = client.get("/admin/stats").json()
    assert stats["served_by"]["cache"] == {"passed": 1, "failed": 0}
    assert "cache" in [row["kind"] for row in stats["counts"]["servers"]]


def test_other_fields_or_provider_miss_the_cache(
    client, fake_firecrawl, fake_self_hosted
):
    fake_self_hosted.replies[""] = page_reply("# Self-hosted")
    scrape(client, providers="firecrawl_cloud")

    other_fields = scrape(client, providers="firecrawl_cloud", only_main_content=False)
    other_provider = scrape(client, providers="firecrawl")

    assert other_fields["served_by"] == "cloud_api"
    assert other_provider["served_by"] == "self_hosted"


def test_ignore_cache_runs_and_replaces_the_entry(client, fake_firecrawl):
    scrape(client)
    fake_firecrawl.replies["fc-a"] = page_reply("# Two")

    ignored = scrape(client, ignore_cache=True)
    after = scrape(client)

    assert (ignored["served_by"], ignored["data"]["markdown"]) == (
        "cloud_api",
        "# Two",
    )
    assert (after["served_by"], after["data"]["markdown"]) == ("cache", "# Two")
    assert client.get("/admin/cache").json()["entries"] == 1


def test_failures_error_pages_and_crawls_stay_out(client, fake_firecrawl):
    fake_firecrawl.replies["fc-a"] = (500, {}, {"error": "down"})
    assert scrape(client)["success"] is False
    fake_firecrawl.replies["fc-a"] = page_reply(status_code=503)
    assert scrape(client)["success"] is True
    fake_firecrawl.replies["fc-a"] = (200, {}, {"success": True, "id": "job-1"})
    crawl = client.post("/crawl", json={"url": URL}, headers=HEADERS)

    assert crawl.status_code == 200 and "cached_at" not in crawl.json()
    assert client.get("/admin/cache").json()["entries"] == 0


def test_map_and_search_are_cached(client, fake_firecrawl):
    replies = {
        "/v2/map": (200, {}, {"success": True, "links": [URL]}),
        "/v2/search": (200, {}, {"success": True, "data": {"web": []}}),
    }
    fake_firecrawl.replies["fc-a"] = lambda method, path: replies[path]
    for path, body in (("/map", {"url": URL}), ("/search", {"query": "example"})):
        first = client.post(path, json=body, headers=HEADERS).json()
        second = client.post(path, json=body, headers=HEADERS).json()
        assert (first["served_by"], second["served_by"]) == ("cloud_api", "cache")
        assert second["data"] == first["data"]


def test_ttl_expires_entries_and_the_admin_value_wins(
    client, db_session, fake_firecrawl
):
    scrape(client)
    age_entries(db_session, 700)
    assert client.get("/admin/cache").json()["expired"] == 1
    assert scrape(client)["served_by"] == "cloud_api"

    age_entries(db_session, 700)
    longer = client.patch("/admin/cache", json={"ttl_seconds": 3600}).json()
    assert (longer["ttl_seconds"], longer["default_ttl_seconds"]) == (3600, 600)
    assert scrape(client)["served_by"] == "cache"

    # 0 turns the cache off; ignore_cache stays a valid field
    client.patch("/admin/cache", json={"ttl_seconds": 0})
    assert scrape(client)["served_by"] == "cloud_api"
    assert scrape(client, ignore_cache=True)["served_by"] == "cloud_api"
    call = client.get("/admin/calls").json()["calls"][0]
    assert call["cache_status"] is None

    reset = client.patch("/admin/cache", json={"ttl_seconds": None}).json()
    assert reset["ttl_seconds"] == 600
    for bad in ({}, {"ttl_seconds": -1}, {"ttl_seconds": 99_999_999}):
        assert client.patch("/admin/cache", json=bad).status_code == 422


def test_cache_hit_needs_no_available_provider(client, db_session, fake_firecrawl):
    scrape(client)
    key_id = client.get("/admin/provider-keys").json()[0]["id"]
    client.patch(f"/admin/provider-keys/{key_id}", json={"enabled": False})

    assert scrape(client)["served_by"] == "cache"
    fresh = scrape(client, ignore_cache=True)
    assert fresh["error"]["code"] == "no_provider_available"


def test_stats_and_invalidation(client, db_session, fake_firecrawl):
    scrape(client)
    scrape(client)
    scrape(client, ignore_cache=True)
    scrape(client, url="https://other.example.org/a_b")

    stats = client.get("/admin/cache").json()
    assert (stats["entries"], stats["hits"], stats["misses"], stats["ignored"]) == (
        2,
        1,
        2,
        1,
    )
    assert stats["size_bytes"] > 0
    assert [row["operation"] for row in stats["operations"]] == [
        "scrape",
        "map",
        "search",
    ]

    def deleted(query):
        return client.delete(f"/admin/cache{query}").json()["deleted"]

    assert client.delete("/admin/cache?q=").status_code == 422
    assert deleted("?operation=map") == 0
    assert deleted("?expired=true") == 0
    assert deleted("?provider=crawl4ai") == 0
    # The filters of the entry list, combined
    assert deleted("?provider=firecrawl_cloud&expired=false&q=nothing") == 0
    # _ matches itself, not any character
    assert deleted("?q=axb") == 0
    assert deleted("?q=A_B") == 1
    assert deleted("") == 1
    assert scrape(client)["served_by"] == "cloud_api"


def test_cache_routes_need_a_login(client):
    client.post("/auth/logout")
    assert client.get("/admin/cache").status_code == 401
    assert client.patch("/admin/cache", json={"ttl_seconds": 1}).status_code == 401
    assert client.delete("/admin/cache", headers=HEADERS).status_code == 401


@pytest.mark.parametrize(
    "raw, ttl",
    [(None, 86400), ("", 86400), ("0", 0), ("60", 60), ("-5", 86400), ("1h", 86400)],
)
def test_default_ttl_from_env(raw, ttl):
    assert response_cache._default_ttl(raw) == ttl


def test_entries_list_pages_filters_and_single_invalidation(
    client, db_session, fake_firecrawl
):
    scrape(client, url="https://a.example.com")
    age_entries(db_session, 700)
    scrape(client, url="https://b.example.com")
    scrape(client, url="https://c.example.com")

    def listed(query=""):
        page = client.get(f"/admin/cache/entries{query}").json()
        return page["total"], [entry["url"][8] for entry in page["entries"]]

    assert listed() == (3, ["c", "b", "a"])
    assert listed("?limit=1&offset=1") == (3, ["b"])
    assert listed("?expired=true") == (1, ["a"])
    assert listed("?expired=false&q=B.EXAMPLE") == (1, ["b"])
    assert listed("?operation=map") == (0, [])
    assert listed("?provider=crawl4ai") == (0, [])
    assert listed("?provider=firecrawl_cloud&operation=scrape")[0] == 3

    entry = client.get("/admin/cache/entries?limit=1").json()["entries"][0]
    assert "data" not in entry and entry["size_bytes"] > 0
    assert entry["expired"] is False
    path = f"/admin/cache/entries/{entry['id']}"
    assert client.get(path).json()["data"]["markdown"] == "# One"
    assert client.delete(path).json() == {"deleted": 1}
    assert (client.get(path).status_code, client.delete(path).status_code) == (404, 404)
    assert listed() == (2, ["b", "a"])

    client.post("/auth/logout")
    assert client.get("/admin/cache/entries").status_code == 401
    assert client.get(path).status_code == 401
    assert client.delete(path).status_code == 401
