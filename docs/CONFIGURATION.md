# Configuration

TeleLogin reads its settings from environment variables. The release template
[`deploy/.env.example`](../deploy/.env.example) and the development templates
[`.env.example`](../.env.example) and [`docker/env.example`](../docker/env.example) declare
every supported variable. Required secrets must be supplied; `python -m src.admin gen-secrets`
prints random values for `SECRET_KEY` and `INTERNAL_API_KEY`.

## Browser and SSO

| Browser/SSO setting | Default | Purpose |
| --- | --- | --- |
| `PUBLIC_URL` | `http://localhost:8000` | External base URL, including any proxy-stripped prefix |
| `SSO_COOKIE_NAME` | `tl_sso` | Browser cookie name |
| `SSO_COOKIE_SECURE` | `true` | Set false only for plain HTTP local development |
| `SSO_COOKIE_DOMAIN` | empty | Host-only; set a validated trusted parent domain for sibling apps |

## Server

| Variable | Default / purpose |
| --- | --- |
| BOT_TOKEN | Required Telegram token |
| BOT_USERNAME | YourBot, without @ |
| DB_URL | sqlite:///db.sqlite3; Docker sqlite:///data/db.sqlite3 |
| SECRET_KEY | Required, minimum 32 characters; JWT signing |
| INTERNAL_API_KEY | Required, minimum 32 characters; shared API/bot secret |
| ALGORITHM | HS256 |
| ACCESS_TOKEN_EXPIRE_MINUTES | 15; access JWT lifetime |
| REFRESH_TOKEN_TTL_DAYS | 30; fixed session lifetime from creation |
| LOGIN_HISTORY_RETENTION_DAYS | 30; login history and session metadata retention |
| PURGE_INTERVAL_SECONDS | 3600; cleanup interval, also run at startup |
| OIDC_KEY_FILE | data/oidc-signing-key.pem; persistent private RSA signing key |
| OIDC_CODE_TTL_SECONDS | 60; authorization code lifetime |
| OIDC_TOKEN_TTL_SECONDS | 600; access token and ID token lifetime |
| DEBUG | false |
| CORS_ORIGINS | [] (JSON list) |
| LOGIN_REQUEST_TTL_SECONDS | 120 |
| REGISTRATION_TOKEN_TTL_SECONDS | 1800 |
| RATE_LIMIT_WINDOW_SECONDS | 600 |
| RATE_LIMIT_USERNAME | 5 per operation/window |
| RATE_LIMIT_IP | 20 per operation/window |
| API_PORT | 8000; host published port in Compose (internal API stays 8000) |
| API_BASE_URL | http://api:8000 (Docker), http://localhost:8000 (local template); bot calls API |
| BOT_NOTIFY_URL | http://bot:8001/notify-login (Docker), localhost:8001 (local template); API calls bot |
| FORWARDED_ALLOW_IPS | Trusted proxy addresses. 127.0.0.1 when running uvicorn directly; the Docker Compose default is `*` because the port is published on 127.0.0.1 only |
