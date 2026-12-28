import json
import sys

import pytest

from worker_shell.providers import Crawl4aiClient
from worker_shell.providers.crawl4ai_map_script import PublicOnlyLoop, build_links

OPTIONS = {"mapper_config": {}, "limit": 10, "ignore_query_parameters": True}


async def run_map(tmp_path, body: str, options=None):
    """`body` stands in for `docker compose exec`: argv is `timeout -k 5 N python - JOB`."""
    script = tmp_path / "exec.py"
    script.write_text(f"import json, sys\n{body}\n")
    client = Crawl4aiClient("http://c4", 30, exec_cmd=[sys.executable, str(script)])
    try:
        return await client.run("map", "https://a.io", {**OPTIONS, **(options or {})})
    finally:
        await client.aclose()


@pytest.mark.parametrize(("asked", "used"), [({}, 30), ({"timeout_seconds": 90}, 30)])
async def test_map_sends_the_script_and_the_job(tmp_path, asked, used):
    outcome = await run_map(
        tmp_path,
        "source = sys.stdin.read()\n"
        "link = {'url': sys.argv[-1], 'title': ' '.join(sys.argv[1:-1])}\n"
        "link['description'] = 'yes' if 'DomainMapper' in source else 'no'\n"
        "print(json.dumps({'links': [link]}))",
        asked,
    )
    assert outcome.success
    link = outcome.data["links"][0]
    assert json.loads(link["url"]) == {**OPTIONS, **asked, "url": "https://a.io"}
    assert (link["title"], link["description"]) == (f"timeout -k 5 {used} python -", "yes")


@pytest.mark.parametrize(
    ("body", "error"),
    [
        ("print(json.dumps({'links': []}))", "map found no URLs"),
        ("print(json.dumps({'error': 'ValueError: bad'}))", "ValueError: bad"),
        ("print('not json')", "map returned no JSON"),
        ("sys.exit(124)", "map timed out after 30s"),
        ("sys.exit('service is not running')", "service is not running"),
    ],
)
async def test_map_failures(tmp_path, body, error):
    outcome = await run_map(tmp_path, body)
    assert (outcome.success, outcome.error) == (False, error)


async def test_map_without_docker_fails():
    client = Crawl4aiClient("http://c4", 5, exec_cmd=["/no/such/docker"])
    outcome = await client.run("map", "https://a.io", OPTIONS)
    await client.aclose()
    assert not outcome.success and "FileNotFoundError" in outcome.error


def rows(*urls):
    return [{"url": u, "status": "valid", "head_data": {}} for u in urls]


def test_links_stay_on_the_site_without_repeats():
    found = rows(
        "https://a.io/",
        "https://www.a.io/x?p=1#top",
        "https://www.a.io/x?p=2",
        "https://docs.a.io/y",
        "https://nota.io/z",
        "mailto:me@a.io",
    )
    found.append({"url": "https://a.io/gone", "status": "not_valid"})

    def urls(*args):
        return [link["url"] for link in build_links(found, "a.io", *args)]

    assert urls(False, True, 10) == ["https://a.io/", "https://www.a.io/x"]
    assert urls(True, True, 10)[-1] == "https://docs.a.io/y"
    assert urls(False, False, 10)[1:] == ["https://www.a.io/x?p=1", "https://www.a.io/x?p=2"]
    assert urls(True, True, 1) == ["https://a.io/"]


def test_links_carry_title_and_description():
    row = {"url": "https://a.io", "head_data": {"title": "A", "meta": {"description": "About"}}}
    assert build_links([row], "a.io", False, True, 5) == [
        {"url": "https://a.io", "title": "A", "description": "About"}
    ]


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1"])
def test_private_addresses_are_refused(ip):
    loop = PublicOnlyLoop()
    try:
        with pytest.raises(OSError, match="not a public address"):
            loop.run_until_complete(loop.sock_connect(None, (ip, 80)))
    finally:
        loop.close()
