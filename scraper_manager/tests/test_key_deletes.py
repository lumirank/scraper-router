"""Deleting access keys and provider keys."""

import pytest
from sqlalchemy import select
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

from db.models import ApiKey, Call, ProviderKey
from tests.test_workers import (
    client,  # noqa: F401
    connect,
    finish,
    hello,
    scrape_async,
    wait_for,
    workers,
)

PAGE = {"success": True, "data": {"markdown": "# Hi", "metadata": {}}}


def key_id(client, path, name):  # noqa: F811
    return next(k["id"] for k in client.get(path).json() if k["name"] == name)


def test_deleted_client_key_stops_and_calls_keep_its_name(
    client,  # noqa: F811
    db_session,
    fake_firecrawl,
):
    fake_firecrawl.replies["fc-a"] = (200, {}, PAGE)
    call_id = finish(*scrape_async(client))["call_id"]
    url = f"/admin/api-keys/{key_id(client, '/admin/api-keys', 'pda')}"

    assert client.delete(url).status_code == 204
    assert finish(*scrape_async(client))["error"]["code"] == "invalid_key"
    assert "pda" not in client.get("/admin/api-keys").text
    assert client.get(f"/admin/calls/{call_id}").json()["client"] == "pda"
    # A deleted key is gone for every route; nothing turns it on again
    assert client.delete(url).status_code == 404
    assert client.get(f"{url}/key").status_code == 404
    assert client.patch(url, json={"enabled": True}).status_code == 404
    row = db_session.scalar(select(ApiKey).where(ApiKey.name == "pda"))
    assert row.key is None and row.key_hash.startswith("deleted:")


def test_deleted_worker_key_disconnects_its_workers(client, fake_firecrawl):  # noqa: F811
    fake_firecrawl.replies["fc-a"] = (200, {}, PAGE)
    with connect(client) as ws:
        hello(ws, "home-pc")
        wait_for(lambda: "home-pc" in workers(client))
        call = scrape_async(client)
        ws.receive_json()
        url = f"/admin/api-keys/{key_id(client, '/admin/api-keys', 'home')}"
        assert client.delete(url).status_code == 204
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 1008
    # Its running job moved on, and the worker left the list
    assert finish(*call)["served_by"] == "cloud_api"
    assert workers(client) == {}
    with pytest.raises(WebSocketDenialResponse) as denied:
        with connect(client):
            pass
    assert denied.value.status_code == 401


def test_deleted_provider_key_leaves_the_pool_and_can_return(
    client,  # noqa: F811
    db_session,
    fake_firecrawl,
):
    fake_firecrawl.replies["fc-a"] = (200, {}, PAGE)
    call_id = finish(*scrape_async(client))["call_id"]
    path = "/admin/provider-keys"
    url = f"{path}/{key_id(client, path, 'a')}"

    assert client.delete(url).status_code == 204
    assert client.get(path).json() == []
    assert finish(*scrape_async(client))["error"]["code"] == "no_provider_available"
    assert client.get(f"/admin/calls/{call_id}").json()["provider_keys"] == [
        {"name": "a", "key_hint": "fc-a", "outcome": "replied"}
    ]
    assert client.delete(url).status_code == 404
    assert client.patch(url, json={"enabled": True}).status_code == 404
    row = db_session.scalar(select(ProviderKey))
    assert row.api_key.startswith("deleted:") and row.enabled is False

    body = {"provider": "firecrawl_cloud", "name": "again", "api_key": "fc-a"}
    assert client.post(path, json=body).status_code == 201


def test_call_running_on_a_deleted_key_still_ends(
    client,  # noqa: F811
    db_session,
    fake_firecrawl,
):
    path = "/admin/provider-keys"
    url = f"{path}/{key_id(client, path, 'a')}"

    def reply(method, request_path):
        assert client.delete(url).status_code == 204
        return 200, {}, PAGE

    fake_firecrawl.replies["fc-a"] = reply
    assert finish(*scrape_async(client))["success"] is True
    call = db_session.scalar(select(Call))
    assert call.status_code == 200 and call.finished_at is not None


def test_key_deletes_need_a_session(client):  # noqa: F811
    urls = [
        f"{path}/{client.get(path).json()[0]['id']}"
        for path in ("/admin/api-keys", "/admin/provider-keys")
    ]
    client.cookies.clear()
    for url in urls:
        assert client.delete(url).status_code == 401
