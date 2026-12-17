import pytest
from fastapi.testclient import TestClient

from db import create_api_key, create_firecrawl_key, create_user
from server import app
from tests.fake_firecrawl import page_reply
from utils import firecrawl_client, hash_password, hash_token

CLIENT_KEY = "sc_client_test_key"
BODY = {
    "url": "https://example.com",
    "formats": ["markdown", "raw_html", "json"],
    "json_schema": {"type": "object"},
    "only_main_content": False,
    "wait_for_ms": 500,
}


@pytest.fixture
def client(db_session):
    create_api_key(db_session, "pda", "client", hash_token(CLIENT_KEY), "sc_client")
    with TestClient(app) as test_client:
        yield test_client


def post(client, headers=None, body=BODY):
    if headers is None:
        headers = {"Authorization": f"Bearer {CLIENT_KEY}"}
    return client.post("/firecrawl/scrape", json=body, headers=headers)


def last_call(client, db_session) -> dict:
    create_user(db_session, "admin", hash_password("admin-pass"))
    client.post("/auth/login", json={"username": "admin", "password": "admin-pass"})
    return client.get("/admin/firecrawl-calls").json()["calls"][0]


def test_fields_mapped_to_firecrawl_and_reply_in_our_shape(
    client, db_session, fake_firecrawl
):
    create_firecrawl_key(db_session, "a", "fc-a")
    fake_firecrawl.replies["fc-a"] = page_reply(status_code=404)

    response = post(client)

    assert fake_firecrawl.requests[0] == (
        "/v2/scrape",
        "fc-a",
        {
            "url": "https://example.com",
            "formats": [
                "markdown",
                "rawHtml",
                {"type": "json", "schema": {"type": "object"}},
            ],
            "onlyMainContent": False,
            "waitFor": 500,
        },
    )
    reply = response.json()
    assert response.status_code == 200
    assert (reply["success"], reply["served_by"]) == (True, "firecrawl_api")
    assert isinstance(reply["call_id"], int)
    assert reply["data"]["markdown"] == "# Hello"
    assert reply["data"]["raw_html"] is None
    assert reply["data"]["metadata"]["title"] == "Example"
    assert reply["data"]["metadata"]["status_code"] == 404


@pytest.mark.parametrize(
    "body",
    [
        {"url": "https://example.com", "formats": ["json"]},
        {"url": "https://example.com", "json_prompt": "price"},
        {"url": "https://example.com", "onlyMainContent": True},
        {"url": "ftp://example.com"},
    ],
)
def test_invalid_body_gets_422_without_a_scrape(client, fake_firecrawl, body):
    assert post(client, body=body).status_code == 422
    assert fake_firecrawl.requests == []


@pytest.mark.parametrize(
    "headers",
    [{"Authorization": f"Bearer {CLIENT_KEY}"}, {"X-API-Key": CLIENT_KEY}],
)
def test_client_key_in_either_header(client, db_session, fake_firecrawl, headers):
    create_firecrawl_key(db_session, "a", "fc-a")
    fake_firecrawl.replies["fc-a"] = page_reply()
    assert post(client, headers).status_code == 200


def test_bad_client_key_gets_401(client, fake_firecrawl):
    response = post(client, {"Authorization": "Bearer sc_wrong"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_key"
    assert fake_firecrawl.requests == []


def test_admin_session_calls_under_its_own_client_key(
    client, db_session, fake_firecrawl
):
    create_firecrawl_key(db_session, "a", "fc-a")
    fake_firecrawl.replies["fc-a"] = page_reply()
    create_user(db_session, "admin", hash_password("admin-pass"))
    client.post("/auth/login", json={"username": "admin", "password": "admin-pass"})

    assert post(client, {}).status_code == 200
    assert post(client, {}).status_code == 200
    keys = [
        k for k in client.get("/admin/api-keys").json() if k["name"] == "admin admin"
    ]
    assert len(keys) == 1
    assert (
        client.get("/admin/firecrawl-calls").json()["calls"][0]["client"]
        == "admin admin"
    )

    # A sent key wins over the session
    assert post(client, {"Authorization": "Bearer sc_wrong"}).status_code == 401
    client.patch(f"/admin/api-keys/{keys[0]['id']}", json={"enabled": False})
    assert post(client, {}).status_code == 401
    client.post("/auth/logout")
    assert post(client, {}).status_code == 401


def test_402_and_429_move_to_next_key_and_are_logged(
    client, db_session, fake_firecrawl
):
    for name in "abc":
        create_firecrawl_key(db_session, name, f"fc-{name}")
    fake_firecrawl.replies["fc-a"] = (402, {}, {"success": False})
    fake_firecrawl.replies["fc-b"] = (429, {"Retry-After": "20"}, {"success": False})
    fake_firecrawl.replies["fc-c"] = page_reply()

    assert post(client).status_code == 200

    call = last_call(client, db_session)
    assert (call["client"], call["served_by"]) == ("pda", "firecrawl_api")
    assert [(k["name"], k["outcome"]) for k in call["firecrawl_keys"]] == [
        ("a", "out_of_credits"),
        ("b", "rate_limited"),
        ("c", "replied"),
    ]


@pytest.mark.parametrize(
    ("firecrawl_status", "status", "code"),
    [
        (400, 400, "firecrawl_rejected"),
        (408, 504, "firecrawl_timeout"),
        (500, 502, "firecrawl_failed"),
    ],
)
def test_firecrawl_error_mapped_to_our_code(
    client, db_session, fake_firecrawl, firecrawl_status, status, code
):
    create_firecrawl_key(db_session, "a", "fc-a")
    reply = {"success": False, "error": "Bad Request: invalid url"}
    fake_firecrawl.replies["fc-a"] = (firecrawl_status, {}, reply)
    response = post(client)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert "invalid url" in response.json()["error"]["message"]


def test_all_keys_spent_gets_402(client, db_session, fake_firecrawl):
    create_firecrawl_key(db_session, "a", "fc-a")
    fake_firecrawl.replies["fc-a"] = (402, {}, {"success": False})
    response = post(client)
    assert response.status_code == 402
    assert response.json()["error"]["code"] == "pool_out_of_credits"


def test_all_keys_rate_limited_gets_429(
    client, db_session, fake_firecrawl, monkeypatch
):
    monkeypatch.setattr(firecrawl_client, "PROXY_KEY_WAIT_SECONDS", 0.5)
    create_firecrawl_key(db_session, "a", "fc-a")
    fake_firecrawl.replies["fc-a"] = (429, {"Retry-After": "40"}, {"success": False})
    response = post(client)
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "pool_rate_limited"
    assert 35 <= int(response.headers["Retry-After"]) <= 40
