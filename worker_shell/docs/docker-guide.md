# worker_shell Docker Guide

Run the worker in a container, and build, publish, and deploy its image.

## Overview

- The worker container drives the host Docker through `/var/run/docker.sock`.
- On start it runs Firecrawl from its own `/app/docker-compose.yml`, then `worker-shell run`.
- Firecrawl runs as the compose project `worker_shell`, beside the worker, not inside it.
- The worker uses the host network; `FIRECRAWL_URL=http://localhost:3002` reaches the Firecrawl API.
- Settings live in `/app/.env`; process env vars override it.
  - Build from source: the host `worker_shell/.env`, mounted; `config_set` writes it.
  - Published image: `environment:` in the compose file.

| Mode                       | Needs on the host                     | Section                       |
| -------------------------- | ------------------------------------- | ----------------------------- |
| Build from the repo        | repo checkout, Docker, Compose v2     | [Build From Source](#build-from-source) |
| Published image, compose   | Docker, Compose v2                    | [Compose With the Published Image](#compose-with-the-published-image) |
| Published image, no compose | Docker                               | [Docker Run](#docker-run)     |

## Requirements

- Linux with Docker and Compose v2.
- Docker Desktop: turn on host networking in Settings, Resources, Network.
- Use either the systemd service or the container on 1 machine, never both.
- The socket mount gives the container root access to the host Docker.

## Build From Source

Run from `worker_shell/`:

```sh
make container-set ARGS="api_key=KEY"
make container-up
```

- `container-up` builds the image, starts the worker, and the worker starts Firecrawl.
- `container-up` and `container-set` create `.env` from `.env.example` when missing.
- `compose.worker.yml` defines the container; the Makefile wraps it.

| Task                     | Command                               |
| ------------------------ | ------------------------------------- |
| Build the image          | `make image`                          |
| Start the worker         | `make container-up`                   |
| Stop the worker          | `make container-down`                 |
| Worker logs              | `make container-logs`                 |
| Change settings          | `make container-set ARGS="key=value"` |
| Status and health checks | `make container-status`               |

- `container-down` stops only the worker; stop Firecrawl with `make down`.
- After `container-set`, apply the settings with `make container-up`.

## Published Image

- Image: `ghcr.io/lumirank/worker-shell`.
- Platforms: `linux/amd64`, `linux/arm64`.
- The image holds the Firecrawl `docker-compose.yml`; the host needs no repo checkout.

| Tag           | Points to                                  |
| ------------- | ------------------------------------------ |
| `0.1.0`       | 1 release; never moves                     |
| `0.1`         | latest patch of `0.1`                      |
| `latest`      | latest release                             |
| `sha-<short>` | 1 commit                                   |
| `<branch>`    | last manual run on that branch             |

- Pin a full version such as `0.1.0` in production.

### Log In

- A public package needs no login.
- A private package needs a classic token with `read:packages`:

```sh
echo "$GHCR_TOKEN" | docker login ghcr.io -u USER --password-stdin
```

## Compose With the Published Image

- Template: [`../docker-compose.example.yml`](../docker-compose.example.yml).
- Settings sit in its `environment:`; they override `/app/.env` inside the container.
- `WORKER_API_KEY` comes from a `.env` beside the compose file.
- `SERVER_WS_URL` defaults to `ws://127.0.0.1:8060/ws/worker`; `.env` can override it.
- The entrypoint copies `/app/.env.example` to `/app/.env` when missing; no `.env` mount.
- Every key has an image default; only `WORKER_API_KEY` needs a value.

### 1. Create the Folder

```sh
sudo mkdir -p /opt/worker-shell && sudo chown "$USER" /opt/worker-shell
cd /opt/worker-shell
```

### 2. Copy the Compose File

```sh
curl -fsSL -o docker-compose.yml \
  https://raw.githubusercontent.com/lumirank/scraper-router/main/worker_shell/docker-compose.example.yml
```

- Private repo: copy the file with `scp` instead.
- Set `image:` to the tag to run, such as `0.1.0` or `sha-<short>`.
- Keep `name: worker_shell_worker`; Firecrawl uses `worker_shell`, so the 2 projects stay apart.
- Keep `network_mode: host`; the worker reaches Firecrawl on `localhost`.

### 3. Create `.env`

```sh
cat > .env <<'EOF'
WORKER_API_KEY=KEY
EOF
chmod 600 .env
```

- `docker compose` reads `.env` and fills `${WORKER_API_KEY}`.
- Another server: add `SERVER_WS_URL=wss://host:port/ws/worker`.
- A missing key stops `docker compose` with `set WORKER_API_KEY in .env`.
- Optional: `WORKER_ID=name`; empty uses the hostname.
- The template lists every other key as `${KEY:-default}`, with the image default.
  - Override 1: add it to `.env`, such as `QUEUE_CONCURRENCY=8`.
  - Removing a key from the template keeps the same default.
  - Key list: "Settings" in [`../README.md`](../README.md#settings).

### 4. Start

```sh
docker compose up -d
docker compose logs -f worker
```

- The worker pulls and starts Firecrawl, then connects to the server.
- The first start pulls the Firecrawl images and takes a few minutes.

### Daily Tasks

Run from the folder with `docker-compose.yml`:

| Task                       | Command                                                  |
| -------------------------- | -------------------------------------------------------- |
| Start the worker           | `docker compose up -d`                                   |
| Stop the worker            | `docker compose down`                                    |
| Worker logs                | `docker compose logs -f worker`                          |
| Status and health checks   | `docker exec worker-shell worker-shell status`           |
| Show settings              | `docker exec worker-shell worker-shell config`           |
| Change settings            | edit `.env` or `environment:`, then `docker compose up -d` |
| Firecrawl container state  | `docker exec worker-shell worker-shell docker`           |
| Firecrawl API logs         | `docker exec worker-shell worker-shell logs --firecrawl` |
| Stop Firecrawl             | `docker exec worker-shell worker-shell docker down`      |
| Start Firecrawl            | `docker exec worker-shell worker-shell docker up`        |

- `docker compose down` stops only the worker; Firecrawl keeps running.
- `docker compose up -d` recreates the worker when a setting changes.
- `worker-shell config`, `status`, and the dashboard show the `environment:` values.
- `worker-shell set` and dashboard `config_set` write `/app/.env` inside the container:
  - keys in `environment:` keep their compose value; `set` prints a warning
  - other keys reset when the container is recreated

### Upgrade

1. Set the new tag in `image:`.
2. Pull and restart:

```sh
docker compose pull
docker compose up -d
```

- A worker upgrade leaves Firecrawl running.
- Upgrade Firecrawl: set `FIRECRAWL_TAG`, `FIRECRAWL_PLAYWRIGHT_IMAGE`, `FIRECRAWL_POSTGRES_IMAGE` together in `.env`.
  - Then `docker compose up -d` and `docker exec worker-shell worker-shell docker up --pull`.

### Remove

```sh
docker exec worker-shell worker-shell docker down
docker compose down
```

- Stop Firecrawl first; the command runs inside the worker container.
- `.env` and `docker-compose.yml` stay in the folder.

## Docker Run

Same setup without compose:

```sh
IMAGE=ghcr.io/lumirank/worker-shell:0.1.0

docker run --rm --entrypoint cat $IMAGE /app/.env.example > .env
chmod 600 .env
docker run --rm -v "$PWD/.env:/app/.env" $IMAGE worker-shell set api_key=KEY

docker run -d --name worker-shell --restart unless-stopped --network host \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v "$PWD/.env:/app/.env" \
  $IMAGE
```

- Upgrade: `docker pull` the new tag, `docker rm -f worker-shell`, then the `docker run -d` line with the new tag.

## Container Environment

| Variable                  | Default | Effect                                              |
| ------------------------- | ------- | --------------------------------------------------- |
| `FIRECRAWL_AUTOSTART`     | `true`  | `false` skips `docker compose up -d` on start       |
| `WORKER_RESTART_ON_EXIT`  | `true`  | Worker exits for `worker_restart`; Docker restarts it |

- Set them under `environment:` in `docker-compose.yml`, or with `-e` on `docker run`.

## Publish the Image

### With GitHub Actions

- Workflow: [`../../.github/workflows/worker-shell-image.yml`](../../.github/workflows/worker-shell-image.yml).
- Bump `version` in `pyproject.toml`, commit, then push a tag:

```sh
git tag worker-shell-v0.1.0
git push origin worker-shell-v0.1.0
```

| Trigger                   | Tags pushed                             |
| ------------------------- | --------------------------------------- |
| Tag `worker-shell-v0.1.0` | `0.1.0`, `0.1`, `latest`, `sha-<short>` |
| Manual run, Actions tab   | `<branch>`, `sha-<short>`               |

- The workflow logs in with `GITHUB_TOKEN`; it needs no secret.
- Org setting: Settings, Actions, General, Workflow permissions must allow package writes.
- A new package starts private; change it in the package settings on GitHub.

### By Hand

Run from `worker_shell/`, with a classic token that has `write:packages`:

```sh
echo "$GHCR_TOKEN" | docker login ghcr.io -u USER --password-stdin
docker build -t ghcr.io/lumirank/worker-shell:0.1.0 .
docker push ghcr.io/lumirank/worker-shell:0.1.0
```

- This builds only the host platform; use the workflow for both platforms.

## Troubleshooting

| Symptom                                    | Fix                                                           |
| ------------------------------------------ | ------------------------------------------------------------- |
| `/app/.env is a folder`                    | `rm -r .env` on the host, create it as a file, start again    |
| `required variable ... is missing a value` | Add the key to `.env` beside `docker-compose.yml`             |
| `denied` on pull                           | Log in to `ghcr.io`, or make the package public               |
| Worker up, Firecrawl down                  | `docker exec worker-shell worker-shell docker up`, then check `logs --firecrawl` |
| Worker cannot reach Firecrawl              | Check `network_mode: host`; on Docker Desktop turn on host networking |
| Settings change has no effect              | `docker compose up -d`; `restart` keeps the old env values    |
