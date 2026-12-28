from fastapi.testclient import TestClient

from app import app
from providers.firecrawl import client as firecrawl_client
from repos import create_user
from utils import hash_password


def test_provider_support_follows_the_routing_checks(db_session, monkeypatch):
    create_user(db_session, "admin", hash_password("admin-pass"))

    def support():
        return {r["provider"]: r for r in client.get("/admin/providers").json()}

    with TestClient(app) as client:
        assert client.get("/admin/providers").status_code == 401
        client.post("/auth/login", json={"username": "admin", "password": "admin-pass"})
        monkeypatch.setattr(
            firecrawl_client,
            "SELF_HOSTED_UNSUPPORTED",
            {"json", "screenshot", "search"},
        )
        default = support()
        monkeypatch.setattr(firecrawl_client, "SELF_HOSTED_UNSUPPORTED", set())
        opened = support()

    basic = ["markdown", "html", "raw_html", "links"]
    every = ["scrape", "search", "map", "crawl"]
    assert default["firecrawl"] == {
        "provider": "firecrawl",
        "operations": ["scrape", "map", "crawl"],
        "formats": basic,
        "map_ports": True,
    }
    assert default["crawl4ai"] == {
        "provider": "crawl4ai",
        "operations": ["scrape", "map"],
        "formats": [*basic, "screenshot"],
        "map_ports": False,
    }
    assert default["firecrawl_cloud"]["operations"] == every
    assert default["firecrawl_cloud"]["formats"] == [*basic, "screenshot", "json"]
    assert opened["firecrawl"]["operations"] == every
    assert "json" in opened["firecrawl"]["formats"]
