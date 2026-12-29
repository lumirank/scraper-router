# Scraper Router Monorepo: AI Assistant Entry Point

> **Single source of truth.** `AGENTS.md` and `GEMINI.md` are symlinks to this file (`CLAUDE.md`). Edit `CLAUDE.md` only; never write to the symlinks.

This file is the starting point for any AI assistant working in this repository. It holds the repo-wide facts and the coding rules for every part.

**Important: Do not use em-dash and other AI-like words, phrases, symbols - anywhere in any file. Do not use emoji in codebase, may use in documentation only if very apt. Use short phrases; convey technical meaning only; remove filler words; avoid passive voice; avoid nominalizations; write one idea per sentence; skip throat-clearing openers; use concrete terms; write in present tense; remove redundant qualifiers; use digits for numbers.**

**Comments and docs: keep comments to 1-2 lines. Write only what the code does, never what it does not do. Each sub-project's comments and docs cover that sub-project only. Write docs in small points, never paragraphs; use `-` for every point; one fact per point, kept to one line; split a longer point into nested `-` sub-points.**

**Env files: in every `.env` and `.env.example`, put each comment on its own `#` line above the key. Never write a comment after a value; the reader takes it as part of the value.**

**When asked a question - do not change code. Only answer.**

**Commit messages must not include or mention Claude, AI, or any assistant. No `Co-Authored-By` assistant trailer, no "Generated with" line, no tool attribution. Write the message as a plain human-authored change description.**

**Work 1 step at a time. Do not run parallel work: no background agents, no parallel tool calls.**

**Never run commands on or against a deployed server: no ssh, no `make deploy`, no `make server-migrate*`, no remote database or systemctl calls. Give the user the exact commands to run.**

## What This Repo Is

- Scraper Router: an open-source router for scraper providers; Firecrawl, Crawl4AI, Tavily, Exa, and TinyFish today.
- Clients send scrape jobs to `scraper_manager`.
- `scraper_manager` routes each job to the provider in its body. Workers run Firecrawl and Crawl4AI; the `_cloud` providers run through key pools.
- See [`architecture.md`](./architecture.md) for the full picture.

## Structure

**Read `architecture.md` first, before any other file, on every non-trivial task.**

| Path                                    | What it is                                                              |
| --------------------------------------- | ----------------------------------------------------------------------- |
| [`scraper_manager/`](./scraper_manager) | The server: job API, FC key pool, worker websocket, Postgres, dashboard |
| [`worker_shell/`](./worker_shell)       | The self-hosted worker: websocket, in-memory queue, provider compose (Firecrawl, Crawl4AI) |
| [`docs/`](./docs)                       | Flow docs and the websocket protocol                                    |
| [`website/`](./website)                 | Landing page and docs site: static HTML, published to GitHub Pages      |

- The sub-projects build, test, and deploy independently.
- The repo root holds only shared docs, the installer, and the docs site: `CLAUDE.md`, `architecture.md`, `README.md`, `docs/`, `install.sh`, `website/`.
- `.github/workflows/` holds CI; GitHub reads workflows only from the repo root.
- Each part is a standalone uv project with its own `pyproject.toml`, `uv.lock`, `.venv`, `.env`, `.env.example`, `docker-compose.yml`, `Makefile`, and `tests/`.
- Each part keeps its source files directly in `<part>/src/`, installed under the part's package name.
- Run `make` (`make help`), `uv`, and `docker compose` from the part's folder.
- A change to one touches the other only when the feature needs both sides, such as a websocket protocol change.
- The server and the worker never import each other's source. They meet only through the protocol in [`docs/websocket_protocol.md`](./docs/websocket_protocol.md).

## Before You Start Work

- **Working in a part**: read its section in [`architecture.md`](./architecture.md), its `README.md`, and its own `CLAUDE.md` and `architecture.md` when it has them.
- **Changing the websocket protocol**: read [`docs/websocket_protocol.md`](./docs/websocket_protocol.md). Bump the protocol version and update both sides in the same piece of work.
- **Adding, changing, or upgrading a feature**: check both `scraper_manager/` and `worker_shell/` first.
  - Before any edit, show the user a plan for each part:
    - which part does not support the feature yet;
    - which part needs an update, and what changes in it.
  - Wait for the user's confirmation, then update both parts in the same piece of work.
- **Adding or changing a Firecrawl feature**: check [firecrawl/firecrawl](https://github.com/firecrawl/firecrawl) first.
  - Self-hosted support for the operation, format, or field: [`SELF_HOST.md`](https://github.com/firecrawl/firecrawl/blob/main/SELF_HOST.md).
  - Request fields, defaults, and limits.
  - Reply shape, status values, and error statuses.
  - Firecrawl API reference: [docs.firecrawl.dev](https://docs.firecrawl.dev/api-reference/introduction).
  - Add what self-hosted cannot run to `SELF_HOSTED_UNSUPPORTED` in `scraper_manager/.env.example`.
- **Adding or changing a Crawl4AI feature**: check [unclecode/crawl4ai](https://github.com/unclecode/crawl4ai) and its Docker API docs ([docs.crawl4ai.com/core/self-hosting](https://docs.crawl4ai.com/core/self-hosting/)).

## Keeping the Docs Current

- After a code change, update the root `architecture.md`, the part's `architecture.md` when it has one, and the part's `README.md` in the same piece of work.
- The root `CLAUDE.md` and `architecture.md` hold repo-wide rules and the system view.
- A part may keep its own `CLAUDE.md` and `architecture.md` for its internals; `scraper_manager/` does.
  - A part's `CLAUDE.md` adds rules for that part; the root rules still apply.
- Update only what the change contradicts or adds.
- Instruction files are manual-accept: state the exact edit and get approval before writing it.

## Reference Links

| Topic                                      | Doc                                                                  |
| ------------------------------------------ | -------------------------------------------------------------------- |
| Repository overview, setup                 | [`README.md`](./README.md)                                           |
| System architecture, components, phases    | [`architecture.md`](./architecture.md)                               |
| Worker setup and commands                  | [`worker_shell/README.md`](./worker_shell/README.md)                 |
| Websocket protocol                         | [`docs/websocket_protocol.md`](./docs/websocket_protocol.md)         |
| Firecrawl source, self-hosting, API        | [firecrawl/firecrawl](https://github.com/firecrawl/firecrawl)        |
