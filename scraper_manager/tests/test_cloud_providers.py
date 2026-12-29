"""Tavily, Exa, and TinyFish: field mapping, spent keys, and credit limits."""

import time
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from app import app
from core.enums import Operation
from db import ProviderKey
from providers import unsupported_reason
from providers.tavily import fields as tavily_fields
from repos import create_api_key, create_provider_key, create_user, record_key_credits
from utils import hash_password, hash_token

URL = "https://example.com/a"
HEADERS = {"Authorization": "Bearer sc_test"}


@pytest.fixture
def client(db_session):
    create_api_key(db_session, "pda", "client", hash_token("sc_test"), "sc_test")
    with TestClient(app) as test_client:
        yield test_client


def post(client, path, provider, **fields):
    body = {"providers": provider, **fields}
    return client.post(path, json=body, headers=HEADERS)


def key_row(session, name) -> ProviderKey:
    session.expire_all()
    return session.query(ProviderKey).filter_by(name=name).one()


def test_tavily_scrape_map_and_search(client, db_session, fake_cloud):
    create_provider_key(db_session, "tavily_cloud", "t", "tvly-1")
    replies = {
        "/v2/extract": {
            "results": [{"url": URL, "raw_content": "# Hi"}],
            "failed_results": [],
            "usage": {"credits": 1},
        },
        "/v2/map": {
            "results": [f"{URL}?x=1", f"{URL}?x=2", "https://example.com/b"],
            "usage": {"credits": 1},
        },
        "/v2/search": {
            "results": [{"url": URL, "title": "T", "content": "S"}],
            "usage": {"credits": 1},
        },
    }
    fake_cloud.replies["tvly-1"] = lambda method, path: (200, {}, replies[path])

    page = post(client, "/scrape", "tavily_cloud", url=URL, timeout_ms=90_000).json()
    assert (page["provider"], page["served_by"]) == ("tavily_cloud", "cloud_api")
    assert page["data"]["markdown"] == "# Hi"
    body = fake_cloud.requests[0][2]
    assert (body["urls"], body["timeout"]) == ([URL], 60)
    assert "http_timeout" not in body

    found = post(client, "/map", "tavily_cloud", url=URL, include_subdomains=False)
    assert [link["url"] for link in found.json()["data"]["links"]] == [
        URL,
        "https://example.com/b",
    ]
    assert fake_cloud.requests[1][2]["select_domains"] == [r"^(www\.)?example\.com$"]

    data = post(client, "/search", "tavily_cloud", query="q").json()["data"]
    assert data["web"][0]["description"] == "S"
    assert (data["news"], data["images"]) == (None, None)
    assert key_row(db_session, "t").credits_used == 3


def test_exa_scrape_and_search_count_dollars(client, db_session, fake_cloud):
    create_provider_key(db_session, "exa_cloud", "e", "exa-1")
    item = {
        "url": URL,
        "title": "T",
        "text": "# Hi",
        "highlights": ["one", "two"],
        "extras": {"links": ["https://example.com/b"]},
        "publishedDate": "2026-12-01T00:00:00.000Z",
    }
    reply = {"results": [item], "costDollars": {"total": 0.007}}
    fake_cloud.replies["exa-1"] = (200, {}, reply)

    page = post(client, "/scrape", "exa_cloud", url=URL, formats=["markdown", "links"])
    assert page.json()["data"]["links"] == ["https://example.com/b"]
    path, _, body = fake_cloud.requests[0]
    assert (path, body["maxAgeHours"]) == ("/v2/contents", 0)

    found = post(
        client,
        "/search",
        "exa_cloud",
        query="q",
        sources=["news"],
        formats=["markdown"],
        time_range="day",
    )
    result = found.json()["data"]["news"][0]
    assert (result["snippet"], result["position"]) == ("one two", 1)
    assert result["page"]["markdown"] == "# Hi"
    assert fake_cloud.requests[1][2]["category"] == "news"
    assert key_row(db_session, "e").credits_used == pytest.approx(0.014)


def test_tinyfish_scrape_and_search(client, db_session, fake_cloud):
    create_provider_key(db_session, "tinyfish_cloud", "f", "tf-1")
    replies = {
        "/v2/fetch": {
            "results": [{"url": URL, "final_url": URL, "title": "T", "text": "<p>"}],
            "errors": [],
        },
        "/v2/search": {"results": [{"url": URL, "title": "T", "snippet": "S"}]},
    }
    fake_cloud.replies["tf-1"] = lambda method, path: (
        200,
        {},
        replies[urlsplit(path).path],
    )

    page = post(client, "/scrape", "tinyfish_cloud", url=URL, formats=["html"]).json()
    assert (page["data"]["html"], page["data"]["markdown"]) == ("<p>", None)
    assert fake_cloud.requests[0][2]["format"] == "html"

    found = post(
        client,
        "/search",
        "tinyfish_cloud",
        query="q",
        include_domains=["a.com", "b.com"],
    )
    assert found.json()["data"]["web"][0]["description"] == "S"
    sent = parse_qs(urlsplit(fake_cloud.requests[1][0]).query)
    assert (sent["query"], sent["include_domains"]) == (["q"], ["a.com,b.com"])
    assert "http_timeout" not in sent


def test_a_page_the_provider_could_not_read_moves_on(client, db_session, fake_cloud):
    create_provider_key(db_session, "tinyfish_cloud", "f", "tf-1")
    create_provider_key(db_session, "exa_cloud", "e", "exa-1")
    failed = {"results": [], "errors": [{"url": URL, "error": "bot_blocked"}]}
    fake_cloud.replies["tf-1"] = (200, {}, failed)
    fake_cloud.replies["exa-1"] = (200, {}, {"results": [{"url": URL, "text": "x"}]})
    reply = post(client, "/scrape", "tinyfish_cloud,exa_cloud", url=URL).json()
    assert reply["provider"] == "exa_cloud"


def test_a_slow_provider_gets_504(client, db_session, fake_cloud, monkeypatch):
    create_provider_key(db_session, "tinyfish_cloud", "f", "tf-1")
    create_provider_key(db_session, "exa_cloud", "e", "exa-1")
    create_provider_key(db_session, "tavily_cloud", "t", "tvly-1")
    page = {"results": [], "errors": [{"url": URL, "error": "timeout"}]}
    fake_cloud.replies["tf-1"] = (200, {}, page)
    status = {"id": URL, "status": "error", "error": {"tag": "CRAWL_TIMEOUT"}}
    fake_cloud.replies["exa-1"] = (200, {}, {"results": [], "statuses": [status]})

    def slow(method, path):
        time.sleep(1.5)
        return 200, {}, {"results": []}

    fake_cloud.replies["tvly-1"] = slow
    monkeypatch.setattr(tavily_fields, "CLOUD_TIMEOUT_MARGIN_SECONDS", 0)
    for provider in ("tinyfish_cloud", "exa_cloud", "tavily_cloud"):
        reply = post(client, "/scrape", provider, url=URL, timeout_ms=1000)
        code = reply.json()["error"]["code"]
        assert (reply.status_code, code) == (504, "provider_timeout"), provider


def test_402_needs_every_listed_provider_out_of_credits(client, db_session, fake_cloud):
    create_provider_key(db_session, "exa_cloud", "e", "exa-1")
    fake_cloud.replies["exa-1"] = (402, {}, {"error": "no credits"})
    # The key runs out on the 1st request; the 2nd finds it spent
    for _ in "12":
        assert post(client, "/scrape", "exa_cloud", url=URL).status_code == 402
    mixed = post(client, "/scrape", "exa_cloud,crawl4ai", url=URL)
    assert mixed.json()["error"]["code"] == "no_provider_available"


def test_each_provider_reports_a_spent_key(client, db_session, fake_cloud):
    daily = {"error": {"details": {"reason": "free_allowance_exhausted"}}}
    cases = [
        ("tavily_cloud", 432, {"detail": {"error": "plan limit"}}),
        ("tavily_cloud", 433, {"detail": {"error": "paygo limit"}}),
        ("exa_cloud", 402, {"error": "no credits", "tag": "NO_MORE_CREDITS"}),
        ("tinyfish_cloud", 402, {"error": {"code": "INSUFFICIENT_CREDITS"}}),
        ("tinyfish_cloud", 429, daily),
    ]
    for number, (provider, status, body) in enumerate(cases):
        name = f"key-{number}"
        create_provider_key(db_session, provider, name, name)
        fake_cloud.replies[name] = (status, {}, body)
        reply = post(client, "/scrape", provider, url=URL)
        assert reply.json()["error"]["code"] == "pool_out_of_credits", (
            provider,
            status,
        )
        assert key_row(db_session, name).spent_until is not None
    now = datetime.now(UTC)
    midnight = (now + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    # The daily allowance rests the key until 00:00 UTC
    rest = key_row(db_session, "key-4").spent_until - midnight
    assert abs(rest.total_seconds()) < 5


@pytest.mark.parametrize(
    "provider, operation, fields",
    [
        ("tavily_cloud", "scrape", {"formats": ["html"]}),
        (
            "tavily_cloud",
            "scrape",
            {"only_main_content": False, "formats": ["markdown"]},
        ),
        ("tavily_cloud", "map", {"search": "x"}),
        ("tavily_cloud", "crawl", {}),
        ("tavily_cloud", "search", {"limit": 21}),
        ("exa_cloud", "map", {}),
        ("exa_cloud", "scrape", {"headers": {"A": "b"}}),
        ("exa_cloud", "search", {"sources": ["web", "news"]}),
        ("tinyfish_cloud", "scrape", {"formats": ["markdown", "html"]}),
        ("tinyfish_cloud", "search", {"formats": ["markdown"]}),
    ],
)
def test_unsupported_requests_are_skipped(provider, operation, fields):
    assert unsupported_reason(provider, Operation(operation), {"url": URL, **fields})


def test_a_key_at_its_limit_leaves_the_pool(client, db_session, fake_cloud):
    capped = create_provider_key(db_session, "exa_cloud", "e", "exa-1", 0.01)
    reply = {"results": [{"url": URL, "text": "x"}], "costDollars": {"total": 0.006}}
    fake_cloud.replies["exa-1"] = (200, {}, reply)
    statuses = [
        post(client, "/scrape", "exa_cloud", url=URL).status_code for _ in "123"
    ]
    assert statuses == [200, 200, 402]

    # A monthly limit starts again next month; a total limit does not
    row = key_row(db_session, "e")
    row.credits_used_since = datetime.now(UTC) - timedelta(days=32)
    row.limit_period = "total"
    db_session.commit()
    assert post(client, "/scrape", "exa_cloud", url=URL).status_code == 402
    capped.limit_period = "monthly"
    db_session.commit()
    assert post(client, "/scrape", "exa_cloud", url=URL).status_code == 200
    assert key_row(db_session, "e").credits_used == pytest.approx(0.006)


def test_balance_drop_counts_as_spending(db_session):
    key = create_provider_key(db_session, "tinyfish_cloud", "f", "tf-1")
    now = datetime.now(UTC)
    for balance in (10.0, 9.25, 20.0, 19.5):
        record_key_credits(db_session, key.id, balance, None, None, now, True)
    # A top up is not spending
    assert key_row(db_session, "f").credits_used == pytest.approx(1.25)


def test_admin_sets_a_limit_and_sees_the_unit(client, db_session, fake_cloud):
    create_user(db_session, "admin", hash_password("admin-pass"))
    client.post("/auth/login", json={"username": "admin", "password": "admin-pass"})
    usage = {
        "key": {"usage": 150, "limit": 1000},
        "account": {"plan_usage": 500, "plan_limit": 15000},
    }
    fake_cloud.replies["tvly-1"] = (200, {}, usage)
    fake_cloud.replies["tf-1"] = (200, {}, {"available_balance": "12.40"})
    body = {"provider": "tavily_cloud", "name": "t", "api_key": "tvly-1"}
    tavily = client.post(
        "/admin/provider-keys", json={**body, "credit_limit": 500}
    ).json()
    assert (tavily["credit_unit"], tavily["credits_remaining"]) == ("credits", 850)
    assert (tavily["credit_limit"], tavily["limit_period"]) == (500, "monthly")
    body = {"provider": "tinyfish_cloud", "name": "f", "api_key": "tf-1"}
    fish = client.post("/admin/provider-keys", json=body).json()
    assert (fish["credit_unit"], fish["credits_remaining"]) == ("usd", 12.4)

    path = f"/admin/provider-keys/{tavily['id']}"
    changed = client.patch(path, json={"credit_limit": None}).json()
    assert (changed["credit_limit"], changed["enabled"]) == (None, True)
    assert client.patch(path, json={"credit_limit": -1}).status_code == 422
