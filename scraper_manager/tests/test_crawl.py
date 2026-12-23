import pytest
from fastapi.testclient import TestClient

from app import app
from repos import create_api_key, create_provider_key, create_user
from tests.fake_firecrawl import page_reply
from utils import hash_password, hash_token

CLIENT_KEY = "sc_client_test_key"
HEADERS = {"Authorization": f"Bearer {CLIENT_KEY}"}
OTHER_CLIENT_KEY = "sc_other_client_key"


def crawl_backend(method, path):
    """A Firecrawl that starts crawl fc-job-1 and reports 1 page of 2 parts."""
    if method == "POST":
        return (200, {}, {"success": True, "id": "fc-job-1", "url": "https://x"})
    if method == "DELETE":
        return (200, {}, {"status": "cancelled"})
    page = page_reply("# Page 1")[2]["data"]
    status = {
        "status": "scraping",
        "total": 3,
        "completed": 1,
        "creditsUsed": 1,
        "next": "https://api.firecrawl.dev/v2/crawl/fc-job-1?skip=1",
        "data": [page],
    }
    return (200, {}, status)


@pytest.fixture
def client(db_session):
    create_api_key(db_session, "pda", "client", hash_token(CLIENT_KEY), "sc_client")
    create_api_key(
        db_session, "other", "client", hash_token(OTHER_CLIENT_KEY), "sc_other"
    )
    with TestClient(app) as test_client:
        yield test_client


def test_crawl_polls_with_the_pool_key_that_started_it(
    client, db_session, fake_firecrawl
):
    create_provider_key(db_session, "firecrawl_cloud", "a", "fc-a")
    create_provider_key(db_session, "firecrawl_cloud", "b", "fc-b")
    fake_firecrawl.replies["fc-a"] = crawl_backend
    fake_firecrawl.replies["fc-b"] = crawl_backend

    started = client.post(
        "/crawl", json={"url": "https://example.com"}, headers=HEADERS
    ).json()
    job_id = started["data"]["job_id"]
    start_key = fake_firecrawl.requests[0][1]
    assert fake_firecrawl.requests[0][2]["limit"] == 100

    status = client.get(f"/crawl/{job_id}?skip=1", headers=HEADERS)

    assert fake_firecrawl.requests[1][:2] == ("/v2/crawl/fc-job-1?skip=1", start_key)
    data = status.json()["data"]
    assert (data["status"], data["completed"], data["next_skip"]) == ("scraping", 1, 1)
    assert data["pages"][0]["markdown"] == "# Page 1"

    other = client.get(f"/crawl/{job_id}", headers={"X-API-Key": OTHER_CLIENT_KEY})
    assert other.status_code == 404
    assert other.json()["error"]["code"] == "job_not_found"

    cancelled = client.delete(f"/crawl/{job_id}", headers=HEADERS)
    assert cancelled.json()["data"]["status"] == "cancelled"
    assert fake_firecrawl.requests[-1][:2] == ("/v2/crawl/fc-job-1", start_key)


def test_crawl_started_on_self_hosted_is_polled_there(
    client, db_session, fake_self_hosted, fake_firecrawl
):
    create_provider_key(db_session, "firecrawl_cloud", "a", "fc-a")
    fake_self_hosted.replies[""] = crawl_backend

    started = client.post(
        "/crawl", json={"url": "https://example.com"}, headers=HEADERS
    ).json()
    assert started["served_by"] == "self_hosted"

    status = client.get(f"/crawl/{started['data']['job_id']}", headers=HEADERS)

    assert status.json()["served_by"] == "self_hosted"
    assert [p for p, _, _ in fake_self_hosted.requests] == [
        "/v2/crawl",
        "/v2/crawl/fc-job-1",
    ]
    assert fake_firecrawl.requests == []


def test_dashboard_session_starts_polls_and_cancels_a_crawl(
    client, db_session, fake_firecrawl
):
    # The New request page sends no key; the admin's own client key runs it
    create_provider_key(db_session, "firecrawl_cloud", "a", "fc-a")
    fake_firecrawl.replies["fc-a"] = crawl_backend
    create_user(db_session, "admin", hash_password("admin-pass"))
    client.post("/auth/login", json={"username": "admin", "password": "admin-pass"})

    started = client.post("/crawl", json={"url": "https://example.com"}).json()
    job_id = started["data"]["job_id"]
    status = client.get(f"/crawl/{job_id}").json()
    cancelled = client.delete(f"/crawl/{job_id}").json()
    # Another client key cannot reach the admin's crawl
    other = client.get(
        f"/crawl/{job_id}", headers={"Authorization": f"Bearer {OTHER_CLIENT_KEY}"}
    )

    assert (started["success"], started["provider"]) == (True, "firecrawl_cloud")
    # The pool key id names the instance, on the start and on every poll
    assert started["served_by_instance_id"] == status["served_by_instance_id"]
    assert (status["data"]["completed"], status["data"]["next_skip"]) == (1, 1)
    assert cancelled["data"]["status"] == "cancelled"
    assert other.json()["error"]["code"] == "job_not_found"
