import json
import re

from fastapi.testclient import TestClient

import api_docs
from server import app

REGENERATE = "run `python main.py --api-docs` and commit the result"


def test_generated_docs_are_up_to_date():
    # The files hold PUBLIC_URL of the machine that wrote them; render with it
    committed = json.loads(api_docs.OPENAPI_PATH.read_text())
    public_url = committed["servers"][0]["url"]
    for path, expected in api_docs.render_files(app, public_url).items():
        assert path.exists(), f"{path.name} is missing: {REGENERATE}"
        current = path.read_bytes().decode().replace("\r\n", "\n")
        assert current == expected, f"{path.name} is out of date: {REGENERATE}"


def test_every_route_and_field_is_documented():
    schema = api_docs.build_openapi(app)
    tags = {t["name"] for t in api_docs.TAGS}
    operations = 0
    for path, item in schema["paths"].items():
        for method, operation in item.items():
            operations += 1
            where = f"{method.upper()} {path}"
            assert operation.get("summary"), f"{where} needs a docstring"
            assert len(operation["summary"]) <= 40, f"{where}: shorten the first line"
            assert operation["tags"][0] in tags, f"{where} needs a documented tag"
            for param in operation.get("parameters", []):
                assert param.get("description"), f"{where}: describe {param['name']}"
    assert operations == len(api_docs.api_routes(app))

    missing = [
        f"{name}.{field}"
        for name, model in schema["components"]["schemas"].items()
        for field, spec in model.get("properties", {}).items()
        if not spec.get("description") and "$ref" not in spec
    ]
    assert not missing, f"add a docstring under these fields: {', '.join(missing)}"

    text = api_docs.render_markdown(schema)
    anchors = {api_docs._slug(h) for h in re.findall(r"^#+ (.+)$", text, re.M)}
    links = set(re.findall(r"\]\(#([a-z0-9_-]+)\)", text))
    assert not links - anchors, f"broken links: {sorted(links - anchors)}"
    assert text.isascii()

    with TestClient(app) as client:
        assert client.get("/openapi.json").json() == schema
    assert schema["servers"] == [
        {"url": api_docs.PUBLIC_URL, "description": "PUBLIC_URL"}
    ]
