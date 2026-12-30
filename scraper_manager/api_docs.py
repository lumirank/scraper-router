"""Generate the scraper_manager API reference from the code.

The code is the only place the API is described:

- a route's docstring: its first paragraph is the summary, the rest the description;
- a model field's docstring (DocModel in schemas/): the field's description;
- an enum's docstring (core/enums.py, core/errors.py): every value and its meaning;
- the route's `tags` and `responses` in routes/: its section and errors.

build_openapi() turns that into an OpenAPI schema, served live at /openapi.json and
/docs. The same schema is rendered into the committed files in docs/. Regenerate
them after changing the API:

    python main.py --api-docs

tests/test_api_docs.py fails while they are stale.
"""

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from fastapi.routing import APIRoute

from schemas import ValidationErrorOut

TITLE = "Scraper Router API"
VERSION = "1"
DOCS_DIR = Path(__file__).resolve().parent / "docs"
OPENAPI_PATH = DOCS_DIR / "openapi.json"
MARKDOWN_PATH = DOCS_DIR / "api-reference.md"
POSTMAN_PATH = DOCS_DIR / "postman" / "scraper_manager.postman_collection.json"

# URL clients and browsers use to reach this server; every doc and Swagger use it
# Unset: the local URL
PUBLIC_URL = (os.getenv("PUBLIC_URL") or "http://127.0.0.1:8060").rstrip("/")

DESCRIPTION = (
    "Scraper providers through 1 API: scrape, map, search, and crawl. Clients send "
    "our own fields with a scraper_manager client key. Providers: `firecrawl` "
    "(self-hosted: workers, then the self-hosted Firecrawl), `crawl4ai` (workers, "
    "scrape only), and `firecrawl_cloud` (the Firecrawl API with a pool key). The "
    "body's `providers` lists who may run it, in order; omitted: `DEFAULT_PROVIDERS`. "
    "A failure moves the request to the next listed provider. The reply has the same "
    "shape whichever provider ran it. Admin routes manage access keys, the Firecrawl "
    "key pool, workers, and the call log behind a dashboard login. "
    "Guide: docs/api-guide.md."
)
# Path prefixes of the routes that take a client key
CLIENT_PATHS = ("/scrape", "/map", "/search", "/crawl", "/client/")

# Reference sections, in order
TAGS = [
    {
        "name": "Scrape",
        "description": "Scrape 1 page. The scraper routes take a client key as "
        "`Authorization: Bearer <key>` or `X-API-Key: <key>`.",
    },
    {"name": "Map", "description": "List the URLs of a site without scraping them."},
    {
        "name": "Search",
        "description": "Search the web, and scrape the results when asked.",
    },
    {
        "name": "Crawl",
        "description": "Crawl a site in the background: start it, poll it, cancel it.",
    },
    {"name": "Client", "description": "Check a client key."},
    {
        "name": "Auth",
        "description": "Dashboard login. Admin routes need the session cookie it sets.",
    },
    {
        "name": "Access keys",
        "description": "Keys clients and workers send; the server generates them.",
    },
    {
        "name": "Providers",
        "description": "What each provider can run.",
    },
    {
        "name": "Provider keys",
        "description": "Keys of the cloud providers, 1 pool per provider.",
    },
    {
        "name": "Calls",
        "description": "The log of client requests, with each request and response.",
    },
    {
        "name": "Cache",
        "description": "Cached replies of scrape, map, and search: TTL, stats, and "
        "invalidation.",
    },
    {
        "name": "Workers",
        "description": "Self-hosted workers that connect over the /ws/worker websocket.",
    },
    {
        "name": "Proxies",
        "description": "Outbound proxies, such as residential ones; Update worker "
        "assigns 1 to a worker.",
    },
    {"name": "Service", "description": "Health check."},
]

# Path parameters recur across routes, so they are described once here
PATH_PARAMS = {
    "key_id": "The key's id (`id` from the list or create reply).",
    "entry_id": "The cache entry's id.",
    "call_id": "The call's id (`id` from List calls).",
    "job_id": "The crawl's id (`data.job_id` from Start a crawl).",
    "worker_job_id": "The job's id (`id` from List worker jobs).",
    "proxy_id": "The proxy's id (`id` from List proxies).",
    "worker_id": "The worker's id (`id` from List workers).",
}

VALIDATION_TEXT = (
    "Invalid request: a field is missing, has the wrong type, or is out of range."
)

SECURITY_SCHEMES = {
    "ApiKey": {
        "type": "apiKey",
        "in": "header",
        "name": "X-API-Key",
        "description": "A scraper_manager client key.",
    },
    "Bearer": {
        "type": "http",
        "scheme": "bearer",
        "description": "The same client key as `Authorization: Bearer <key>`.",
    },
    "Session": {
        "type": "apiKey",
        "in": "cookie",
        "name": "scraper_manager_session",
        "description": "The cookie POST /auth/login sets.",
    },
}


def api_routes(app: FastAPI) -> list[APIRoute]:
    """The documented routes: visible in the schema and given a section."""
    return [
        route
        for route in _flat_routes(app.routes)
        if isinstance(route, APIRoute) and route.include_in_schema and route.tags
    ]


def _flat_routes(routes: list) -> list:
    """Every route, with included routers opened up; they add no prefix or tags."""
    flat = []
    for route in routes:
        original = getattr(route, "original_router", None)
        flat += _flat_routes(original.routes) if original is not None else [route]
    return flat


def build_openapi(app: FastAPI, public_url: str = PUBLIC_URL) -> dict[str, Any]:
    """The OpenAPI schema of the documented routes, built from their code."""
    schema = get_openapi(
        title=TITLE,
        version=VERSION,
        description=DESCRIPTION,
        routes=api_routes(app),
        tags=TAGS,
        servers=[{"url": public_url, "description": "PUBLIC_URL"}],
    )
    components = schema.setdefault("components", {})
    components["securitySchemes"] = SECURITY_SCHEMES
    error_schema = ValidationErrorOut.model_json_schema(
        ref_template="#/components/schemas/{model}"
    )
    components["schemas"].update(error_schema.pop("$defs", {}))
    components["schemas"]["ValidationErrorOut"] = error_schema
    for path, item in schema.get("paths", {}).items():
        for operation in item.values():
            _tidy_operation(path, operation)
    _drop_unused_schemas(schema)
    return schema


def _security(path: str) -> list[dict[str, list]]:
    if path.startswith("/admin/"):
        return [{"Session": []}]
    if path.startswith(CLIENT_PATHS):
        return [{"ApiKey": []}, {"Bearer": []}]
    return []


def _tidy_operation(path: str, operation: dict[str, Any]) -> None:
    doc = operation.pop("description", "").strip()
    summary, _, rest = doc.partition("\n\n")
    operation["summary"] = " ".join(summary.split()) or operation.get("summary", "")
    if rest.strip():
        operation["description"] = rest.strip()
    operation.pop("security", None)
    if _security(path):
        operation["security"] = _security(path)
    # Keys and the session cookie are documented once, as security schemes
    params = [p for p in operation.get("parameters", []) if p.get("in") != "cookie"]
    for param in params:
        if not param.get("description"):
            param["description"] = PATH_PARAMS.get(param["name"], "")
    if params:
        operation["parameters"] = params
    else:
        operation.pop("parameters", None)
    responses = operation.get("responses", {})
    if "422" in responses:
        if params or "requestBody" in operation:
            responses["422"] = {
                "description": VALIDATION_TEXT,
                "content": {
                    "application/json": {
                        "schema": {"$ref": "#/components/schemas/ValidationErrorOut"}
                    }
                },
            }
        else:
            responses.pop("422")
    for code, response in responses.items():
        if (
            code.startswith("2")
            and response.get("description") == "Successful Response"
        ):
            response["description"] = "Created." if code == "201" else "Success."
    operation["responses"] = dict(sorted(responses.items()))


def _drop_unused_schemas(schema: dict[str, Any]) -> None:
    """Remove component schemas nothing references any more."""
    components = schema.get("components", {}).get("schemas", {})
    while True:
        text = json.dumps({k: v for k, v in schema.items() if k != "components"})
        text += json.dumps(components)
        unused = [
            name for name in components if f'#/components/schemas/{name}"' not in text
        ]
        if not unused:
            return
        for name in unused:
            del components[name]


# --- Markdown ----------------------------------------------------------------


def render_markdown(schema: dict[str, Any]) -> str:
    """The reference as Markdown, readable on GitHub."""
    components = schema.get("components", {}).get("schemas", {})
    by_tag: dict[str, list[tuple[str, str, dict[str, Any]]]] = {
        t["name"]: [] for t in TAGS
    }
    for path, item in schema.get("paths", {}).items():
        for method, operation in item.items():
            tag = (operation.get("tags") or ["Other"])[0]
            by_tag.setdefault(tag, []).append((method.upper(), path, operation))

    out: list[str] = [
        f"# {TITLE} reference",
        "",
        "<!-- Generated by `python main.py --api-docs` from the route and model",
        "     docstrings in routes/, schemas/, and core/. Do not edit by hand. -->",
        "",
        "Generated from the code. The guide (client keys, scrape flow, errors,",
        "quickstart, Postman) is [api-guide.md](api-guide.md); the machine-readable",
        "schema is [openapi.json](openapi.json); a Postman collection is in",
        "`docs/postman/scraper_manager.postman_collection.json`.",
        "The running server serves the same schema at `/docs`.",
        "",
        "| Environment | Base URL |",
        "|---|---|",
        *[f"| {s['description']} | `{s['url']}` |" for s in schema["servers"]],
        "",
        "Authentication:",
        "",
        "- Scrape routes: a client key as `Authorization: Bearer <key>` or "
        "`X-API-Key: <key>`.",
        "- Admin routes: the `scraper_manager_session` cookie from `POST /auth/login`.",
        "- `GET /health`, `POST /auth/login`, and `POST /auth/logout` need neither.",
        "",
        "## Endpoints",
        "",
        "| Method | Path | Summary |",
        "|---|---|---|",
    ]
    for operations in by_tag.values():
        for method, path, operation in operations:
            summary = _summary(operation)
            out.append(f"| `{method}` | `{path}` | [{summary}](#{_slug(summary)}) |")
    out.append("")

    for tag_meta in TAGS:
        operations = by_tag.get(tag_meta["name"], [])
        if not operations:
            continue
        out += [f"## {tag_meta['name']}", "", tag_meta["description"], ""]
        for method, path, operation in operations:
            out += _render_operation(method, path, operation, components)

    out += ["## Objects", ""]
    for name, model in components.items():
        out += _render_object(name, model)
    return "\n".join(out).rstrip() + "\n"


def _summary(operation: dict[str, Any]) -> str:
    return str(operation.get("summary", "")).rstrip(".")


def _render_operation(
    method: str, path: str, operation: dict[str, Any], components: dict[str, Any]
) -> list[str]:
    out = [f"### {_summary(operation)}", "", f"`{method} {path}`", ""]
    if operation.get("description"):
        out += [_flow(operation["description"]), ""]
    auth = " or ".join(f"`{next(iter(s))}`" for s in operation.get("security", []))
    out += [f"**Auth:** {auth or 'none'}", ""]

    params = operation.get("parameters", [])
    path_params = [p for p in params if p.get("in") == "path"]
    query_params = [p for p in params if p.get("in") == "query"]
    if path_params:
        out += [
            "**Path parameters**",
            "",
            "| Name | Type | Description |",
            "|---|---|---|",
        ]
        for p in path_params:
            out.append(
                f"| `{p['name']}` | {_type(p['schema'])} | {_cell(p.get('description'))} |"
            )
        out.append("")
    if query_params:
        out += [
            "**Query parameters**",
            "",
            "| Name | Type | Default | Description |",
            "|---|---|---|---|",
        ]
        for p in query_params:
            param_schema = p.get("schema", {})
            out.append(
                f"| `{p['name']}` | {_type(param_schema)} | {_default(param_schema)} "
                f"| {_cell(p.get('description'))} |"
            )
        out.append("")

    body = (
        operation.get("requestBody", {}).get("content", {}).get("application/json", {})
    )
    body_schema = body.get("schema", {})
    if body_schema:
        ref = _ref_name(body_schema)
        if ref:
            out += [f"**Request body:** [`{ref}`](#{_slug(ref)})", ""]
            out += _fields_table(components.get(ref, {}))
        else:
            out += [f"**Request body:** {_type(body_schema)}", ""]
            if body_schema.get("description"):
                out += [_flow(body_schema["description"]), ""]
        example = _example(body_schema, components)
        if example:
            out += ["```json", json.dumps(example, indent=2), "```", ""]

    out += ["**Responses**", "", "| Status | Body | Description |", "|---|---|---|"]
    for code, response in operation.get("responses", {}).items():
        content = response.get("content", {}).get("application/json", {})
        body_type = _type(content["schema"]) if content.get("schema") else "none"
        out.append(f"| `{code}` | {body_type} | {_cell(response.get('description'))} |")
    out.append("")
    return out


def _render_object(name: str, model: dict[str, Any]) -> list[str]:
    out = [f"### {name}", ""]
    if model.get("description"):
        out += [_flow(model["description"]), ""]
    if model.get("enum"):
        out += ["One of: " + ", ".join(f"`{v}`" for v in model["enum"]) + ".", ""]
    if model.get("properties"):
        out += _fields_table(model)
    return out


def _fields_table(model: dict[str, Any]) -> list[str]:
    properties = model.get("properties", {})
    if not properties:
        return []
    required = set(model.get("required", []))
    out = [
        "| Field | Type | Required | Default | Description |",
        "|---|---|---|---|---|",
    ]
    for field, spec in properties.items():
        out.append(
            f"| `{field}` | {_type(spec)} | {'yes' if field in required else 'no'} | "
            f"{_default(spec)} | {_cell(spec.get('description'))} |"
        )
    out.append("")
    return out


def _type(schema: dict[str, Any]) -> str:
    """A readable type: references link to their object section."""
    if "allOf" in schema and len(schema["allOf"]) == 1:
        return _type(schema["allOf"][0])
    if "$ref" in schema:
        name = _ref_name(schema) or ""
        return f"[{name}](#{_slug(name)})"
    if "anyOf" in schema:
        parts = [s for s in schema["anyOf"] if s.get("type") != "null"]
        text = " or ".join(_type(s) for s in parts)
        return text + (" or null" if len(parts) < len(schema["anyOf"]) else "")
    if "enum" in schema:
        return "one of " + ", ".join(f"`{v}`" for v in schema["enum"])
    if "const" in schema:
        return f"`{json.dumps(schema['const'])}`"
    kind = schema.get("type", "any")
    if kind == "array":
        return "array of " + _type(schema.get("items", {}))
    if kind == "string" and schema.get("format") in ("date-time", "uuid"):
        return f"string ({schema['format']})"
    return str(kind)


def _default(schema: dict[str, Any]) -> str:
    if "default" not in schema:
        return ""
    return f"`{json.dumps(schema['default'])}`"


def _ref_name(schema: dict[str, Any]) -> str | None:
    ref = schema.get("$ref")
    return ref.rsplit("/", 1)[-1] if ref else None


def _slug(text: str) -> str:
    """The heading anchor GitHub generates."""
    text = re.sub(r"[^a-z0-9 _-]", "", text.lower())
    return text.strip().replace(" ", "-")


def _cell(text: str | None) -> str:
    return " ".join((text or "").split()).replace("|", "\\|")


def _flow(text: str) -> str:
    """Docstring paragraphs as Markdown paragraphs, with wrapped lines joined.

    A paragraph of `- ` lines stays a list, 1 item per line."""
    paragraphs = []
    for paragraph in text.split("\n\n"):
        lines = [line.strip() for line in paragraph.strip().splitlines()]
        if lines and lines[0].startswith("- "):
            items: list[str] = []
            for line in lines:
                if line.startswith("- "):
                    items.append(line)
                else:
                    items[-1] += " " + line
            paragraphs.append("\n".join(" ".join(item.split()) for item in items))
        else:
            paragraphs.append(" ".join(" ".join(lines).split()))
    return "\n\n".join(paragraphs)


def _example(schema: dict[str, Any], components: dict[str, Any]) -> dict[str, Any]:
    """A request body: the schema's example, else each field's example."""
    if schema.get("examples"):
        return schema["examples"][0]
    model = components.get(_ref_name(schema) or "", {})
    return {
        field: spec["examples"][0]
        for field, spec in model.get("properties", {}).items()
        if spec.get("examples")
    }


# --- Postman -----------------------------------------------------------------

# Postman variable that fills each path parameter, by path prefix
POSTMAN_PATH_VARIABLES = {
    "/admin/api-keys/": {"key_id": "key_id"},
    "/admin/provider-keys/": {"key_id": "provider_key_id"},
    "/admin/calls/": {"call_id": "call_id"},
    "/crawl/": {"job_id": "job_id"},
}

# Test script: keeps the ids later requests need
POSTMAN_SAVE_IDS = [
    'if (pm.response.headers.get("Content-Type", "").includes("json")) {',
    "  const body = pm.response.json();",
    "  const path = pm.request.url.getPath();",
    "  const first = Array.isArray(body) ? body[0] : body;",
    "  if (first && first.id) {",
    '    if (path.includes("/admin/api-keys")) pm.collectionVariables.set("key_id", first.id);',
    '    if (path.includes("/admin/provider-keys")) pm.collectionVariables.set("provider_key_id", first.id);',
    '    if (path.includes("/admin/calls")) pm.collectionVariables.set("call_id", first.id);',
    "  }",
    '  if (body.data && body.data.job_id) pm.collectionVariables.set("job_id", body.data.job_id);',
    "}",
]


def build_postman(schema: dict[str, Any]) -> dict[str, Any]:
    """A Postman collection with 1 request per endpoint, built from the schema."""
    components = schema.get("components", {}).get("schemas", {})
    items = []
    for tag_meta in TAGS:
        requests = [
            _postman_request(method, path, operation, components)
            for path, item in schema.get("paths", {}).items()
            for method, operation in item.items()
            if (operation.get("tags") or [""])[0] == tag_meta["name"]
        ]
        if requests:
            items.append({"name": tag_meta["name"], "item": requests})
    return {
        "info": {
            "_postman_id": str(uuid.uuid5(uuid.NAMESPACE_URL, "scraper-manager-api")),
            "name": TITLE,
            "description": DESCRIPTION
            + " Admin requests use the cookie Sign in sets; run Sign in first.",
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
        },
        "auth": {
            "type": "apikey",
            "apikey": [
                {"key": "key", "value": "X-API-Key", "type": "string"},
                {"key": "value", "value": "{{api_key}}", "type": "string"},
            ],
        },
        "variable": [
            {"key": "BASE", "value": schema["servers"][0]["url"], "type": "string"},
            {"key": "api_key", "value": "", "type": "string"},
            {"key": "key_id", "value": "", "type": "string"},
            {"key": "provider_key_id", "value": "", "type": "string"},
            {"key": "call_id", "value": "", "type": "string"},
            {"key": "job_id", "value": "", "type": "string"},
        ],
        "item": items,
    }


def _postman_request(
    method: str, path: str, operation: dict[str, Any], components: dict[str, Any]
) -> dict[str, Any]:
    names = next(
        (v for prefix, v in POSTMAN_PATH_VARIABLES.items() if path.startswith(prefix)),
        {},
    )
    segments = [
        re.sub(r"\{(\w+)\}", lambda m: "{{" + names.get(m[1], m[1]) + "}}", part)
        for part in path.strip("/").split("/")
    ]
    request: dict[str, Any] = {
        "method": method.upper(),
        "header": [],
        "url": {
            "raw": "{{BASE}}/" + "/".join(segments),
            "host": ["{{BASE}}"],
            "path": segments,
        },
    }
    if not path.startswith(CLIENT_PATHS):
        request["auth"] = {"type": "noauth"}
    body = (
        operation.get("requestBody", {}).get("content", {}).get("application/json", {})
    )
    if body:
        request["body"] = {
            "mode": "raw",
            "raw": json.dumps(_example(body.get("schema", {}), components), indent=2),
            "options": {"raw": {"language": "json"}},
        }
    ok = min(int(c) for c in operation["responses"] if c.startswith("2"))
    script = [
        f'pm.test("status is {ok}", () => pm.response.to.have.status({ok}));',
        *POSTMAN_SAVE_IDS,
    ]
    return {
        "name": _summary(operation),
        "request": request,
        "response": [],
        "event": [
            {"listen": "test", "script": {"type": "text/javascript", "exec": script}}
        ],
    }


# --- Files -------------------------------------------------------------------


def render_files(app: FastAPI, public_url: str = PUBLIC_URL) -> dict[Path, str]:
    """The generated files and their content."""
    schema = build_openapi(app, public_url)
    return {
        OPENAPI_PATH: json.dumps(schema, indent=2, ensure_ascii=True) + "\n",
        MARKDOWN_PATH: render_markdown(schema),
        POSTMAN_PATH: json.dumps(build_postman(schema), indent=2, ensure_ascii=True)
        + "\n",
    }


def write_api_docs() -> list[Path]:
    """Write the generated files into docs/; returns their paths."""
    from app import app

    files = render_files(app)
    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode())
    return list(files)
