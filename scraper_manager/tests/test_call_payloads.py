from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import app
from repos import (
    create_api_key,
    create_provider_key,
    create_user,
    delete_old_call_payloads,
    start_call,
)
from services.background import CALL_LOST_ERROR
from tests.fake_firecrawl import page_reply
from utils import hash_password, hash_token

CLIENT_KEY = "sc_client_test_key"
BODY = {"url": "https://example.com", "formats": ["markdown"]}


@pytest.fixture
def client_key(db_session):
    return create_api_key(
        db_session, "pda", "client", hash_token(CLIENT_KEY), "sc_client"
    )


@pytest.fixture
def client(db_session, fake_firecrawl, client_key):
    create_provider_key(db_session, "firecrawl_cloud", "a", "fc-a")
    create_user(db_session, "admin", hash_password("admin-pass"))
    with TestClient(app) as test_client:
        test_client.post(
            "/auth/login", json={"username": "admin", "password": "admin-pass"}
        )
        yield test_client


def scrape(client):
    return client.post(
        "/scrape",
        json=BODY,
        headers={"Authorization": f"Bearer {CLIENT_KEY}"},
    )


def detail(client) -> dict:
    call_id = client.get("/admin/calls").json()["calls"][0]["id"]
    return client.get(f"/admin/calls/{call_id}").json()


def test_request_and_full_response_stored(client, fake_firecrawl):
    fake_firecrawl.replies["fc-a"] = page_reply("# Full page")
    response = scrape(client)
    call = detail(client)
    assert call["request"] == BODY
    reply = response.json()
    assert call["response"] == {k: v for k, v in reply.items() if k != "call_id"}
    assert reply["call_id"] == call["id"]


def test_nul_in_reply_still_stored(client, fake_firecrawl):
    fake_firecrawl.replies["fc-a"] = page_reply("bad\x00byte")
    assert scrape(client).status_code == 200
    assert detail(client)["response"]["data"]["markdown"] == "badbyte"


def test_old_payloads_deleted_call_stays(client, db_session, fake_firecrawl):
    fake_firecrawl.replies["fc-a"] = page_reply()
    scrape(client)

    now = datetime.now(UTC)
    assert delete_old_call_payloads(db_session, now - timedelta(days=7)) == 0
    assert delete_old_call_payloads(db_session, now + timedelta(seconds=1)) == 1
    call = detail(client)
    assert (call["status_code"], call["response"]) == (200, None)


def test_server_start_fails_calls_a_stop_left_running(client, db_session, client_key):
    call_id = start_call(
        db_session,
        client_key.id,
        "scrape",
        "firecrawl",
        BODY["url"],
        "running",
        "worker",
        BODY,
    )
    assert client.get(f"/admin/calls/{call_id}").json()["status"] == "running"

    with TestClient(app):
        pass
    call = client.get(f"/admin/calls/{call_id}").json()
    assert (call["status"], call["error"]) == ("failed", CALL_LOST_ERROR)
    assert call["finished_at"] is not None and call["response"] is None
