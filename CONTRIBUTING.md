# Contributing

Use Python 3.11+ and Node.js for the JavaScript client checks. From the checkout root:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env
```

Configure the local bot credentials and secrets in `.env`. For development run
`.venv/bin/uvicorn src.app:app` and `.venv/bin/python -m src.bot` in separate terminals.

Run the proof command before submitting a PR:

```bash
.venv/bin/python -m pytest -q && .venv/bin/ruff check src tests && .venv/bin/python -W error::DeprecationWarning -m pytest -q
```

With Docker available, run each real proxy check:

```bash
tests/e2e/forward_auth.sh nginx
tests/e2e/forward_auth.sh traefik
tests/e2e/forward_auth.sh caddy
```

Preserve existing line endings: Python under `src/` and `tests/`, `docker/*.yml` and
`docker/env.example` use CRLF. Markdown, workflow YAML, shell scripts, proxy examples and
new `deploy/` files use LF. Follow `.gitattributes`; avoid whole-file newline churn.

PRs should describe the concrete problem, resulting behavior, relevant tests and any
limitations. Include regression coverage for behavior changes and update affected examples
and documentation. Never commit secrets, runtime databases or private keys. Maintainers
publish releases by tagging; a normal branch or PR does not run the release workflow.
Stable semantic version tags update `latest`; prerelease tags (for example `v2.1.0-rc.1`)
publish their version tag without moving `latest`.

## Development with Docker
For Docker, from the checkout root:

```bash
cp docker/env.example docker/.env
python -c "import secrets; print(secrets.token_urlsafe(48))"
python -c "import secrets; print(secrets.token_urlsafe(48))"
# Put the two generated values in SECRET_KEY and INTERNAL_API_KEY; configure BOT_TOKEN/BOT_USERNAME.
docker compose -f docker/docker-compose.yml up -d --build
```

The shared volume remains at /app/data. The entrypoint starts as root, automatically
migrates the volume to ownership 10001:10001 whenever any entry is owned by someone else,
then drops privileges. API and bot application processes run as UID 10001. When the
container starts as a non-root user, the entrypoint runs the command directly.

Because the image user is root (needed for the automatic migration), `docker compose exec`
opens a root shell. For maintenance, use `docker compose exec --user 10001 api sh`; check
the application's identity with `docker compose exec api grep Uid /proc/1/status`.

## What CI checks

GitHub Actions (`.github/workflows/ci.yml`) runs on every push to main and every pull
request: Ruff, the test suite on Python 3.11 and 3.12 (including the Node client
simulation and a warnings-as-errors pass), development and deploy Compose validation,
the image build and an API smoke test (`/health`, `/auth/me` → 401). A separate e2e job
runs the real nginx, Traefik and Caddy forward-auth checks. Actionlint is a host review
check and is not run in CI.

Host verification: build images, check that the main process (`/proc/1/status`) runs
as UID 10001 and API /health, inspect
both service healthchecks and verify writing an upgraded volume. Bot startup and the
real registration/Confirm/Deny flow require a valid Telegram token.

The pytest suite also runs `node tests/client_refresh.cjs` when Node is available;
otherwise that simulation is skipped.
