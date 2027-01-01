import pytest
from fastapi.testclient import TestClient

from app import app
from repos import create_api_key, create_provider_key
from utils import hash_token

CLIENT_KEY = "sc_client_test_key"
HEADERS = {"Authorization": f"Bearer {CLIENT_KEY}"}


@pytest.fixture
def client(db_session):
    create_api_key(db_session, "pda", "client", hash_token(CLIENT_KEY), "sc_client")
    create_provider_key(db_session, "firecrawl_cloud", "a", "fc-a")
    with TestClient(app) as test_client:
        yield test_client


def test_map_runs_on_self_hosted_with_mapped_fields(
    client, fake_self_hosted, fake_firecrawl
):
    links = [{"url": "https://example.com/a", "title": "A"}, "https://example.com/b"]
    fake_self_hosted.replies[""] = (200, {}, {"success": True, "links": links})

    response = client.post(
        "/map",
        json={"url": "https://example.com", "include_subdomains": False, "limit": 50},
        headers=HEADERS,
    )

    assert fake_self_hosted.requests[0] == (
        "/v2/map",
        "",
        {
            "url": "https://example.com",
            "limit": 50,
            "includeSubdomains": False,
            "ignoreQueryParameters": True,
            "sitemap": "include",
        },
    )
    assert fake_firecrawl.requests == []
    reply = response.json()
    assert reply["served_by"] == "self_hosted"
    assert reply["data"]["links"] == [
        {"url": "https://example.com/a", "title": "A", "description": None},
        {"url": "https://example.com/b", "title": None, "description": None},
    ]


def test_map_on_the_firecrawl_api_turns_its_cache_off(client, fake_firecrawl):
    fake_firecrawl.replies["fc-a"] = (200, {}, {"success": True, "links": []})

    client.post(
        "/map",
        json={"url": "https://example.com", "providers": "firecrawl_cloud"},
        headers=HEADERS,
    )

    path, _, body = fake_firecrawl.requests[0]
    assert (path, body["ignoreCache"]) == ("/v2/map", True)


def test_search_skips_self_hosted_and_maps_results(
    client, fake_self_hosted, fake_firecrawl
):
    web = [
        {
            "url": "https://example.com",
            "title": "Example",
            "description": "A page",
            "markdown": "# Example",
            "metadata": {"statusCode": 200},
        }
    ]
    fake_firecrawl.replies["fc-a"] = (200, {}, {"success": True, "data": {"web": web}})

    response = client.post(
        "/search",
        json={"query": "example", "time_range": "week", "formats": ["markdown"]},
        headers=HEADERS,
    )

    assert fake_self_hosted.requests == []
    path, key, body = fake_firecrawl.requests[0]
    assert (path, key) == ("/v2/search", "fc-a")
    assert body == {
        "query": "example",
        "sources": [{"type": "web"}],
        "limit": 10,
        "tbs": "qdr:w",
        "scrapeOptions": {
            "formats": ["markdown"],
            "onlyMainContent": True,
            "maxAge": 0,
        },
    }
    data = response.json()["data"]
    assert (data["news"], data["images"]) == (None, None)
    result = data["web"][0]
    assert (result["title"], result["page"]["markdown"]) == ("Example", "# Example")


def test_search_screenshot_options(client, fake_firecrawl):
    fake_firecrawl.replies["fc-a"] = (200, {}, {"success": True, "data": {"web": []}})
    body = {"query": "example", "screenshot_options": {"full_page": True}}

    refused = client.post("/search", json=body, headers=HEADERS)
    client.post("/search", json={**body, "formats": ["screenshot"]}, headers=HEADERS)

    assert refused.status_code == 422
    assert fake_firecrawl.requests[0][2]["scrapeOptions"]["formats"] == [
        {"type": "screenshot", "fullPage": True}
    ]
