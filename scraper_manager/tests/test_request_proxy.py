"""A proxy sent with 1 request: address forms, workers, clouds, cache, and call log."""

import json
import uuid

import pytest

from core.enums import Operation
from schemas import ScrapeRequest
from schemas.proxies import split_address
from services import response_cache
from tests.test_proxies import add
from tests.test_workers import (
    BODY,
    CLIENT_KEY,
    client,  # noqa: F401
    connect,
    crawl4ai_result,
    finish,
    hello,
    scrape_async,
)

C4 = {**BODY, "providers": "crawl4ai"}
SECRET = "p@ss/#1"


@pytest.mark.parametrize(
    ("address", "parts"),
    [
        ("user:pass@h.io:8000", ("http://h.io:8000", "user", "pass")),
        ("http://user:p%40ss@h.io:8000/", ("http://h.io:8000", "user", "p@ss")),
        ("user:p@ss/#1?x@h.io:8000", ("http://h.io:8000", "user", "p@ss/#1?x")),
        ("user:50%off@h.io:1", ("http://h.io:1", "user", "50%off")),
        ("user:pass@h.io", ("http://h.io:80", "user", "pass")),
        ("user@h.io:1", ("http://h.io:1", "user", "")),
        ("h.io:1", ("http://h.io:1", None, "")),
        ("u:p@[2606:4700::1]:1", ("http://[2606:4700::1]:1", "u", "p")),
    ],
)
def test_address_forms(address, parts):
    assert split_address(address) == parts


@pytest.mark.parametrize(
    "address",
    [
        "socks5://u:secret@h:1",
        "u:secret@",
        ":secret@h:1",
        "u:secret@h:x",
        "u:se'cret@h",
    ],
)
def test_bad_address_errors_leave_the_login_out(address):
    with pytest.raises(ValueError) as exc:
        split_address(address)
    assert "secret" not in str(exc.value) and "cret" not in str(exc.value)


def test_saved_proxy_takes_a_login_in_its_address(client):  # noqa: F811
    body = {"name": "eu", "server": f"cust:{SECRET}@gate.io:8000"}
    proxy = client.post("/admin/proxies", json=body).json()
    assert (proxy["server"], proxy["username"]) == ("http://gate.io:8000", "cust")
    assert proxy["has_password"] is True

    url = f"/admin/proxies/{proxy['id']}"
    # An address alone keeps the login; one with a login replaces it
    assert client.patch(url, json={"server": "b.io:1"}).json()["username"] == "cust"
    changed = client.patch(url, json={"server": "new@b.io:1"}).json()
    assert (changed["username"], changed["has_password"]) == ("new", False)


@pytest.mark.parametrize(
    "fields",
    [
        {"proxy": f"cust:{SECRET}@gate.io:8000"},
        {"proxy": {"url": "gate.io:8000", "username": "cust", "password": SECRET}},
        {"proxy": {"url": f"http://cust:{SECRET}@gate.io:8000"}},
    ],
)
def test_worker_gets_the_request_proxy_and_the_log_hides_it(client, fields):  # noqa: F811
    with connect(client) as ws:
        hello(ws, "c4", providers=("firecrawl", "crawl4ai"))
        # firecrawl is listed first and skipped
        call = scrape_async(client, {**C4, **fields, "providers": "firecrawl,crawl4ai"})
        job = ws.receive_json()
        assert job["provider"] == "crawl4ai"
        assert job["proxy"] == {
            "url": "http://cust:p%40ss%2F%231@gate.io:8000",
            "allow_private": False,
        }
        assert "proxy" not in job["options"]
        ws.send_json(crawl4ai_result(job))
        reply = finish(*call)
    assert reply["success"] is True
    detail = client.get(f"/admin/calls/{reply['call_id']}")
    assert SECRET not in detail.text and "p%40ss" not in detail.text
    assert '"username":"cust"' in detail.text.replace(" ", "")


def test_worker_gets_a_saved_proxy_by_id(client):  # noqa: F811
    proxy = add(client, server="10.0.0.9:3128")
    with connect(client) as ws:
        hello(ws, "c4", providers=("crawl4ai",))
        call = scrape_async(client, {**C4, "proxy_id": proxy["id"]})
        job = ws.receive_json()
        assert job["proxy"] == {
            "url": "http://cust%241:p%40ss%23word@10.0.0.9:3128",
            "allow_private": True,
        }
        ws.send_json(crawl4ai_result(job))
        assert finish(*call)["success"] is True

        # The next request without a proxy carries none
        call = scrape_async(client, C4)
        job = ws.receive_json()
        assert "proxy" not in job
        ws.send_json(crawl4ai_result(job))
        finish(*call)


def test_map_takes_a_proxy(client):  # noqa: F811
    with connect(client) as ws:
        hello(ws, "c4", providers=("crawl4ai",))
        body = {"url": "https://a.io", "providers": "crawl4ai", "proxy": "u:p@h.io:1"}
        call = scrape_async(client, body, "map")
        job = ws.receive_json()
        assert (job["type"], job["proxy"]["url"]) == ("map", "http://u:p@h.io:1")
        data = {"links": [{"url": "https://a.io/"}]}
        ws.send_json({**crawl4ai_result(job), "type": "map_result", "data": data})
        assert finish(*call)["success"] is True


def post(client, path, **fields):  # noqa: F811
    headers = {"Authorization": f"Bearer {CLIENT_KEY}"}
    return client.post(f"/{path}", json=fields, headers=headers)


def test_cloud_ignores_the_proxy(client, fake_firecrawl):  # noqa: F811
    page = {"markdown": "# Hi", "metadata": {}}
    fake_firecrawl.replies["fc-a"] = (200, {}, {"success": True, "data": page})
    # No worker runs, so the default list ends at firecrawl_cloud
    reply = post(client, "scrape", **BODY, proxy="u:hunter2@h.io:1").json()
    assert (reply["provider"], reply["served_by"]) == ("firecrawl_cloud", "cloud_api")
    assert fake_firecrawl.requests
    assert "h.io" not in json.dumps(fake_firecrawl.requests)


def test_requests_a_proxy_refuses(client):  # noqa: F811
    proxy = "u:p@h.io:1"
    alone = post(client, "scrape", **BODY, providers="firecrawl", proxy=proxy)
    assert alone.status_code == 400
    assert alone.json()["error"]["code"] == "provider_unsupported"
    assert "no proxy per request" in alone.json()["error"]["message"]

    unknown = post(client, "scrape", **BODY, proxy_id=str(uuid.uuid4()))
    assert unknown.status_code == 400
    assert unknown.json()["error"]["code"] == "proxy_not_found"

    both = {**BODY, "proxy": proxy, "proxy_id": str(uuid.uuid4())}
    assert post(client, "scrape", **both).status_code == 422
    # Workers run no search and no crawl
    assert post(client, "search", query="a", proxy=proxy).status_code == 422
    assert post(client, "crawl", url="https://a.io", proxy=proxy).status_code == 422


def test_cache_key_counts_the_proxy_not_its_password():
    def key(**proxy):
        fields = ScrapeRequest(url="https://a.io").model_dump(
            mode="json", exclude={"proxy", "proxy_id"}
        )
        if proxy:
            fields["proxy"] = {"server": "s", "username": "u", "password": "p", **proxy}
        return response_cache.cache_key(Operation.SCRAPE, fields)

    assert key(password="p") == key(password="q")
    assert len({key(), key(server="s"), key(server="t"), key(username="v")}) == 4
