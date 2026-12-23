import pytest
from fastapi.testclient import TestClient

from app import app
from providers.firecrawl import client as firecrawl_client
from repos import create_api_key, create_provider_key, create_user
from tests.fake_firecrawl import page_reply
from utils import hash_password, hash_token

CLIENT_KEY = "sc_client_test_key"
BODY = {"url": "https://example.com", "formats": ["markdown"]}


@pytest.fixture
def client(db_session):
    create_api_key(db_session, "pda", "client", hash_token(CLIENT_KEY), "sc_client")
    create_provider_key(db_session, "firecrawl_cloud", "a", "fc-a")
    with TestClient(app) as test_client:
        yield test_client


def post(client, body=BODY):
    return client.post(
        "/scrape",
        json=body,
        headers={"Authorization": f"Bearer {CLIENT_KEY}"},
    )


def last_call(client, db_session) -> dict:
    create_user(db_session, "admin", hash_password("admin-pass"))
    client.post("/auth/login", json={"username": "admin", "password": "admin-pass"})
    return client.get("/admin/calls").json()["calls"][0]


def test_self_hosted_serves_and_pool_is_unused(
    client, db_session, fake_self_hosted, fake_firecrawl
):
    fake_self_hosted.replies[""] = page_reply("# From self-hosted")

    reply = post(client).json()
    assert (reply["served_by"], reply["data"]["markdown"]) == (
        "self_hosted",
        "# From self-hosted",
    )
    assert fake_firecrawl.requests == []
    call = last_call(client, db_session)
    assert (call["served_by"], call["provider_keys"]) == ("self_hosted", [])


@pytest.mark.parametrize(
    ("self_hosted_reply", "logged"),
    [
        ((500, {}, {"success": False, "error": "Crashed"}), "500: Crashed"),
        (page_reply(), "misses html"),
    ],
)
def test_self_hosted_error_falls_back_to_pool(
    client, db_session, fake_self_hosted, fake_firecrawl, self_hosted_reply, logged
):
    fake_self_hosted.replies[""] = self_hosted_reply
    fake_firecrawl.replies["fc-a"] = page_reply("# From the API")

    body = {"url": "https://example.com", "formats": ["markdown", "html"]}
    reply = post(client, body).json()
    assert (reply["served_by"], reply["data"]["markdown"]) == (
        "firecrawl_api",
        "# From the API",
    )
    assert logged in last_call(client, db_session)["self_hosted_error"]


def test_unsupported_format_skips_self_hosted(
    client, db_session, fake_self_hosted, fake_firecrawl
):
    fake_firecrawl.replies["fc-a"] = page_reply()
    body = {"url": "https://example.com", "formats": ["json"], "json_prompt": "price"}

    reply = post(client, body).json()
    # SELF_HOSTED_UNSUPPORTED lists json: routing skips firecrawl for firecrawl_cloud
    assert (reply["provider"], reply["served_by"]) == (
        "firecrawl_cloud",
        "firecrawl_api",
    )
    assert fake_self_hosted.requests == []
    assert last_call(client, db_session)["self_hosted_error"] is None


def test_self_hosted_unreachable_falls_back(
    client, db_session, fake_firecrawl, monkeypatch
):
    monkeypatch.setattr(
        firecrawl_client, "SELF_HOSTED_FIRECRAWL_URL", "http://127.0.0.1:9/v2"
    )
    fake_firecrawl.replies["fc-a"] = page_reply()
    assert post(client).status_code == 200
    assert last_call(client, db_session)["served_by"] == "firecrawl_api"
