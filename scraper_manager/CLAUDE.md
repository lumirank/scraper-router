# scraper_manager server: AI Assistant Instructions

> **Single source of truth.** `AGENTS.md` and `GEMINI.md` in this directory are symlinks to this file (`CLAUDE.md`). Edit `CLAUDE.md` only; never write to the symlinks.

This file says how to work on the server. It holds no architecture. **Read [`architecture.md`](./architecture.md) first, before any other file, on every non-trivial task.** For repo-wide rules, see the root [`CLAUDE.md`](../CLAUDE.md).

## Stack

- Python 3.12 or later, venv in `.venv`, pip with exact pins in `requirements.txt`.
- FastAPI and uvicorn; sync routes run in AnyIO's thread pool.
- SQLAlchemy 2 sync with psycopg 3, migrations with Alembic.
- Postgres 16 in Docker, data directory bind-mounted to `./data/postgres`.
- `requests` for Firecrawl and self-hosted Firecrawl calls.
- bcrypt for dashboard passwords.
- Dashboard: static HTML with Alpine.js 3.14.1, no build step.
- `ruff` for lint and format; `pytest` with `httpx2` for FastAPI's `TestClient`.

## Layout

- Create a folder only with the first code that goes in it. No empty placeholder folders.

```
scraper_manager/
  main.py        CLI: --serve, --create-user, --api-docs
  server.py      FastAPI app: routes, auth dependencies, lifespan
  schemas.py     Pydantic request and response models
  db/            models, session, 1 module per table group, migrations/
  utils/         auth helpers, Firecrawl client and fields, Crawl4AI fields, key pool,
                 worker hub, logger
  dashboard/     index.html, partials/, css/, js/, icons, alpine.min.js
  api_docs.py    builds the OpenAPI schema and the docs/ files from the code
  docs/          generated API reference, OpenAPI schema, Postman collection
  tests/         pytest suite and a fake Firecrawl server
```

## Commands

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
docker compose up -d
alembic upgrade head
python main.py --create-user <username>
python main.py --serve
python main.py --api-docs
pytest
ruff check . && ruff format .
```

- `pytest` needs the Postgres container; it uses its own `scraper_manager_test` database.

## Engineering Conventions

1. Sync end to end: `def` routes, sync SQLAlchemy sessions, `requests`. No async driver, no ad hoc event loop.
2. Entry points call `load_dotenv()` before other imports.
3. Config is module-level `os.getenv` constants, each with a comment line above, in the module that reads it.
4. `db/` and `utils/` re-export public names through `__init__.py` `__all__`; import from the package.
5. ORM queries and SQL live in `db/`; other modules call its functions.
6. All Firecrawl calls go through `providers/firecrawl/client.py`. Each cloud provider's calls go through its own `providers/<name>/client.py`. Pool keys come from `providers/key_pool.call_with_key`; keys live in the database only.
7. Provider fields map in `utils/firecrawl_fields.py` and `utils/crawl4ai_fields.py`: our fields to the provider body, its reply to our shape; no page parsing.
8. Scraper route errors use our shape: `{"success": false, "call_id", "error": {"code", "message"}}`; codes are provider-neutral, such as `provider_failed`.
9. Primary keys are Python-assigned UUIDs (`default=uuid.uuid4`); call logs use a `BigInteger` identity id.
10. DB columns, ORM attributes, and the server's own HTTP JSON fields are snake_case; proxied Firecrawl bodies stay as Firecrawl sends them.
11. Passwords: bcrypt hashes only. Session tokens: SHA-256 hashes only.
12. Access keys: stored in full plus a SHA-256 hash; requests look keys up by the hash. Provider keys: stored in full.
13. Routes that return a full key need a login and send `Cache-Control: no-store`.
14. Every route gets `tags`, documented error `responses`, and a docstring: a title line of at most 40 characters, then a description.
15. Every API model inherits `DocModel` in `schemas.py`; each field gets a docstring under it.
16. After an API change, run `python main.py --api-docs` and commit `docs/`; `tests/test_api_docs.py` fails while it is stale.
17. The dashboard renders values with `x-text`, `x-badge`, `x-trunc`, or `x-url`, never `x-html`.
18. Strip NUL characters before writing text or JSONB to Postgres.
19. Get a logger with `get_logger(__name__)`.
20. Lint and format with `ruff`, line length 88, target `py312`. This includes generated migrations.
21. Pin new dependencies in `requirements.txt` with an exact `==` version.
22. Write only important tests: core flows, auth and key exposure, failure paths that matter.
23. Skip trivial tests and tests another test already covers; fold small checks into an existing test.
24. Tests send Firecrawl calls to `tests/fake_firecrawl.py`, never a real key.
25. Worker websocket messages follow [`../docs/websocket_protocol.md`](../docs/websocket_protocol.md).
26. No em dashes and no AI-sounding phrasing, in code, comments, and docs.
27. Dashboard markup goes in `dashboard/partials/`, logic in `dashboard/js/`, and colours and sizes only come from `css/tokens.css`. Follow `dashboard/design_guideline.md`, and update it with any design change.

## Working With Migrations

1. Change `db/models.py` first.
2. Run `alembic revision --autogenerate -m "<message>"`.
3. Read the generated script before committing it. Autogenerate misses renames and data changes.
4. Delete the `### commands auto generated` comment lines.
5. Name every constraint; autogenerate leaves `None`, which breaks downgrade.
6. ruff formats the new file through the `alembic.ini` hooks.
7. Apply with `alembic upgrade head`, then run `alembic check` for drift.
8. Confirm `alembic downgrade -1` works.

## Keeping the Docs Current

- Update [`architecture.md`](./architecture.md) in the same piece of work as a code change that contradicts it: new table, new endpoint, changed worker contract.
- Update this file only when a rule or a command changes.
- Instruction files are manual-accept. State the exact edit and get approval before writing to `CLAUDE.md`.
- `README.md` covers setup and quick start. Keep it short.
