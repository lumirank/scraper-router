import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import app
from repos import (
    create_auth_session,
    create_provider_key,
    create_user,
    delete_expired_auth_sessions,
    get_auth_session_user,
)
from utils import hash_password

# Provider of the keys these tests add
CLOUD = {"provider": "firecrawl_cloud"}


@pytest.fixture
def admin(db_session):
    create_user(db_session, "admin", hash_password("admin-pass"))
    with TestClient(app) as client:
        client.post("/auth/login", json={"username": "admin", "password": "admin-pass"})
        yield client


def test_generated_key_shows_in_full_and_works(admin):
    created = admin.post(
        "/admin/api-keys", json={"name": "scraping worker access key", "kind": "client"}
    ).json()
    assert created["key"].startswith("sc_")
    worker = admin.post("/admin/api-keys", json={"name": "w", "kind": "worker"}).json()
    assert worker["key"].startswith("sf_")
    shown = admin.get(f"/admin/api-keys/{created['id']}/key")
    assert shown.json() == {"key": created["key"]}
    assert shown.headers["cache-control"] == "no-store"
    assert admin.get("/admin/api-keys").json()[0]["has_key"] is True
    found = admin.get("/admin/api-keys", params={"q": created["key"][10:20]}).json()
    assert [k["id"] for k in found] == [created["id"]]
    me = admin.get("/client/me", headers={"X-API-Key": created["key"]})
    assert me.json()["name"] == "scraping worker access key"

    admin.post("/auth/logout")
    assert admin.get(f"/admin/api-keys/{created['id']}/key").status_code == 401


def test_provider_key_shows_in_full_stays_unique_and_searches(admin):
    created = admin.post(
        "/admin/provider-keys",
        json={**CLOUD, "name": "main", "api_key": "fc-full-key-1234"},
    ).json()
    assert created["key_hint"] == "1234"
    shown = admin.get(f"/admin/provider-keys/{created['id']}/key")
    assert shown.json() == {"key": "fc-full-key-1234"}

    again = admin.post(
        "/admin/provider-keys",
        json={**CLOUD, "name": "copy", "api_key": " fc-full-key-1234 "},
    )
    assert again.status_code == 409
    assert again.json()["detail"] == "Key already added as main"

    admin.post(
        "/admin/provider-keys", json={**CLOUD, "name": "Backup", "api_key": "fc-other"}
    )

    def found(q):
        keys = admin.get("/admin/provider-keys", params={"q": q}).json()
        return [k["name"] for k in keys]

    assert found("FULL-key") == ["main"]
    assert found("backup") == ["Backup"]
    assert found("fc-") == ["main", "Backup"]
    assert found("%") == []


def test_cleanup_deletes_only_expired_sessions(db_session):
    user = create_user(db_session, "admin", hash_password("admin-pass"))
    now = datetime.now(UTC)
    create_auth_session(db_session, user.id, "expired", now - timedelta(seconds=1))
    create_auth_session(db_session, user.id, "live", now + timedelta(hours=1))

    assert delete_expired_auth_sessions(db_session, now) == 1
    assert get_auth_session_user(db_session, "live", now).username == "admin"
    assert delete_expired_auth_sessions(db_session, now) == 0


def test_credit_check_stores_credits_and_keeps_them_on_failure(admin, fake_firecrawl):
    usage = {
        "remainingCredits": 1234.0,
        "planCredits": 3000,
        "billingPeriodStart": "2026-12-01T00:00:00Z",
        "billingPeriodEnd": "2027-01-01T00:00:00Z",
    }
    fake_firecrawl.replies["fc-credit-key"] = (
        200,
        {},
        {"success": True, "data": usage},
    )
    key = admin.post(
        "/admin/provider-keys",
        json={**CLOUD, "name": "main", "api_key": "fc-credit-key"},
    ).json()
    assert fake_firecrawl.requests[0][:2] == ("/v2/team/credit-usage", "fc-credit-key")
    assert (key["credits_remaining"], key["plan_credits"], key["credits_error"]) == (
        1234,
        3000,
        None,
    )
    assert key["billing_period_end"].startswith("2027-01-01")

    fake_firecrawl.replies["fc-credit-key"] = (
        401,
        {},
        {"success": False, "error": "Unauthorized"},
    )
    [key] = admin.post("/admin/provider-keys/check-credits").json()
    assert (key["credits_remaining"], key["credits_error"]) == (
        1234,
        "HTTP 401: Unauthorized",
    )


def test_dashboard_files_it_loads_exist():
    """A missing partial, script, or stylesheet leaves a screen blank."""
    root = Path(__file__).resolve().parent.parent / "dashboard"
    pages = [root / "index.html", *root.glob("partials/*.html")]
    links = set()
    for page in pages:
        text = page.read_text()
        links |= set(re.findall(r'data-partial="([^"]+)"', text))
        links |= set(
            re.findall(
                r'(?:href|src)="((?:css|js|fonts|partials)/[^"]+|[\w-]+\.(?:svg|png|js))"',
                text,
            )
        )
    scripts = list(root.glob("js/**/*.js"))
    for script in scripts:
        for target in re.findall(r"from '(\.[^']+)'", script.read_text()):
            links.add(str((script.parent / target).resolve().relative_to(root)))
    links |= set(
        re.findall(r"url\('?\.\./([^')]+)", (root / "css/tokens.css").read_text())
    )
    links.add("alpine.min.js")
    missing = sorted(link for link in links if not (root / link).is_file())
    assert missing == []
    served = TestClient(app).get("/dashboard/partials/calls.html")
    assert served.status_code == 200


def test_dashboard_preloads_every_module_and_partial():
    """A file left out of the preloads loads 1 import or partial level late."""
    root = Path(__file__).resolve().parent.parent / "dashboard"
    index = (root / "index.html").read_text()
    preloaded = set(re.findall(r'rel="(?:module)?preload" href="([^"]+)"', index))
    files = {
        str(path.relative_to(root))
        for path in [*root.glob("js/**/*.js"), *root.glob("partials/*.html")]
    }
    files.discard("js/main.js")
    assert sorted(files - preloaded) == []


def test_provider_keys_belong_to_a_cloud_provider(admin, db_session):
    providers = admin.get("/admin/key-providers").json()
    units = {p["provider"]: p["credit_unit"] for p in providers}
    assert units == {
        "firecrawl_cloud": "credits",
        "tavily_cloud": "credits",
        "exa_cloud": "usd",
        "tinyfish_cloud": "usd",
    }
    assert providers[:1] == [
        {
            "provider": "firecrawl_cloud",
            "label": "Firecrawl Cloud",
            "key_example": "fc-...",
            "checks_credits": True,
            "credit_unit": "credits",
        }
    ]
    for provider in ("crawl4ai", "firecrawl", "unknown"):
        body = {"provider": provider, "name": "x", "api_key": "k"}
        assert admin.post("/admin/provider-keys", json=body).status_code == 422

    # A second cloud provider, as a later release would add it
    create_provider_key(db_session, "other_cloud", "other", "fc-same")
    create_provider_key(db_session, "firecrawl_cloud", "fire", "fc-same")
    listed = admin.get("/admin/provider-keys").json()
    assert {(k["provider"], k["name"]) for k in listed} == {
        ("other_cloud", "other"),
        ("firecrawl_cloud", "fire"),
    }
    query = {"provider": "firecrawl_cloud"}
    [only] = admin.get("/admin/provider-keys", params=query).json()
    assert only["name"] == "fire"
