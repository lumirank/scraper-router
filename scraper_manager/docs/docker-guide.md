# scraper_manager Docker guide

- The image runs the server: job API, worker websocket, dashboard.
- Postgres 16 runs in its own container, next to it.
- Image: `ghcr.io/lumirank/scraper-manager`.

## Files

- `Dockerfile`: `python:3.12-slim`, `pip install -r requirements.txt`, source in `/app`.
- `docker-entrypoint.sh`: runs `alembic upgrade head`, then `python main.py --serve`.
- `compose.server.yml`: adds the `server` service to `docker-compose.yml`, for a repo checkout.
- `docker-compose.example.yml`: Postgres and the published image, for a host without the repo.
- `.github/workflows/scraper-manager-image.yml`: builds and publishes the image.

## Image

- Workdir `/app`; listens on `0.0.0.0:8060`.
- `SERVER_HOST=0.0.0.0` and `SERVER_PORT=8060` are image env vars.
- Settings come from env vars, then `/app/.env` when mounted, then code defaults.
  - An env var wins over the same key in `/app/.env`.
- `/app/.env` as a folder, from a missing host file: the entrypoint exits with an error.
- The entrypoint migrates before `--serve` only.
  - `DB_MIGRATE_ON_START=false` skips the migration.
- `HEALTHCHECK` calls `GET /health`; it passes when Postgres answers.
- The image holds no `tests/`, `deployment/`, `.env`, or `data/`.

## Run from the repo

```bash
make server-up
make server-create-user USERNAME=admin
make server-logs
make server-down
```

- `server-up` creates `.env` from `.env.example` when missing.
- It builds `scraper-manager:local`, starts Postgres and the server, and waits for both healthchecks.
- `.env` mounts read-only at `/app/.env`.
- `compose.server.yml` sets `DB_URL` to the `postgres` service; the `.env` `DB_URL` has no effect.
- The server publishes `127.0.0.1:${SERVER_PORT}`, `8060` by default.
- Postgres keeps `127.0.0.1:5436` and `./data/postgres`; `make test` and `make migrate` still use it.
- Restart the server after a `.env` change: `docker restart scraper_manager_server`.
- Plain compose: `docker compose -f docker-compose.yml -f compose.server.yml up -d --build`.

## Run the published image

```bash
mkdir scraper_manager && cd scraper_manager
curl -fsSLo docker-compose.yml https://raw.githubusercontent.com/lumirank/scraper-router/main/scraper_manager/docker-compose.example.yml
curl -fsSLo .env https://raw.githubusercontent.com/lumirank/scraper-router/main/scraper_manager/.env.example
```

- Private repo: copy both files with `scp` instead.
- Private package: log in first with a classic token with `read:packages`:
  - `echo "$GHCR_TOKEN" | docker login ghcr.io -u USER --password-stdin`
- Edit `.env` before the first start:
  - `APP_DEBUG=false`
  - `AUTH_COOKIE_SECURE=true` behind HTTPS
  - add `POSTGRES_PASSWORD`; the compose file builds `DB_URL` from it
- Then start it and create the first dashboard user:

```bash
docker compose up -d --wait
docker compose exec server python main.py --create-user admin
```

- `POSTGRES_PASSWORD` applies only when `./data/postgres` is empty.
  - To change it later, run `ALTER USER` in Postgres too.
- Every `.env` key reaches the server through `env_file`.
- `DB_URL`, `SERVER_HOST`, `SERVER_PORT` come from `environment:`; the `.env` values have no effect.
- Postgres publishes no port; only the server reaches it.
- Data lives in `./data/postgres`; it survives `docker compose down`.
- The server publishes `127.0.0.1:${SERVER_PORT}`; put a reverse proxy with TLS in front.
- Pin a version tag, such as `:0.1.0`, in place of `:latest` for repeatable deploys.

## Change settings

- `install.sh` puts the files in `/opt/scraper-manager` by default.
- Edit `.env` beside `docker-compose.yml`, then recreate the server:

```bash
cd /opt/scraper-manager
sudo nano .env
docker compose up -d --force-recreate server
```

- `docker compose restart` keeps the old values; only a new container reads `.env`.
- Data in `./data/postgres` stays.
- Change `POSTGRES_PASSWORD` in Postgres first, then in `.env`, then recreate the server:

```bash
docker compose exec postgres psql -U scraper_manager -c "ALTER USER scraper_manager PASSWORD 'NEW_PASSWORD'"
```

- Check the result: `docker compose logs -f server`.

## Update

```bash
docker compose pull server
docker compose up -d --wait
```

- The new container runs pending migrations at start.

## Build by hand

```bash
docker build -t scraper-manager:local .
```

- Run from `scraper_manager/`.
- Multi-arch: `docker buildx build --platform linux/amd64,linux/arm64 -t <image> --push .`

## Publish

- Push a `scraper-manager-v*` tag, or run the workflow by hand from the Actions tab.

```bash
git tag scraper-manager-v0.1.0
git push origin scraper-manager-v0.1.0
```

- Tag `scraper-manager-v0.1.0` gives `0.1.0`, `0.1`, `latest`, and `sha-<short>`.
- Tag `scraper-manager-v0.1.0-rc.1` gives `0.1.0-rc.1` and `sha-<short>`.
- A manual run gives the branch name and `sha-<short>`.
- Builds `linux/amd64` and `linux/arm64`; logs in with `GITHUB_TOKEN`.
- The first push creates a private package; make it public in the package settings to pull without a login.
