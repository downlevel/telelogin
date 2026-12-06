# Architecture and security model

## Project structure

```text
telelogin/
├── src/
│   ├── app.py                    # FastAPI application and lifespan
│   ├── admin.py                  # Operator CLI
│   ├── bot.py                    # Telegram bot and notification server
│   ├── config.py                 # Validated environment settings
│   ├── database/                 # Schema, migrations and atomic operations
│   ├── models/                   # User model
│   ├── services/                 # Authentication, registration and user operations
│   ├── utils/                    # API token signing and verification
│   └── web/
│       ├── routes.py             # Raw API
│       ├── sso.py                # Browser sessions and forward auth
│       ├── oidc.py               # OpenID Connect provider
│       ├── dependencies.py       # Application-scoped providers
│       ├── schemas.py            # Request/response validation
│       ├── security.py           # Internal key checks and rate limiter
│       └── templates/
│           ├── index.html        # Hosted login page
│           ├── page.html         # Account, logout and access denied pages
│           └── style.css         # Shared style, inlined into every page
├── deploy/
│   ├── docker-compose.yml        # Release images
│   ├── docker-compose.docker-proxy.yml # Remove published port for Docker proxies
│   └── .env.example              # Release configuration template
├── docker/                       # Development Compose, Dockerfile and entrypoint
├── docs/
│   ├── INTEGRATION.md            # Deployment and app integration guide
│   ├── CONFIGURATION.md          # Environment variables
│   ├── API.md                    # Raw API, login flow and JavaScript client
│   └── ARCHITECTURE.md           # This file
├── examples/
│   ├── nginx/                    # Forward auth configurations
│   ├── traefik/                  # Dynamic configuration and labels
│   ├── caddy/                    # Forward auth Caddyfiles
│   ├── oidc_fastapi/             # Authlib client
│   ├── js_client/                # Raw API JavaScript client and demo
│   └── curl_examples.md
├── tests/                        # Unit/integration tests and e2e/ proxy harness
├── .github/workflows/            # CI and tag-only image releases
├── .env.example                  # Local development configuration
├── .gitattributes
├── pyproject.toml
├── requirements.txt
├── requirements-dev.txt
├── CHANGELOG.md
├── SECURITY.md
├── CONTRIBUTING.md
├── README.md
└── LICENSE
```

## Database structure

The API initializes SQLite and applies idempotent migrations without replacing existing data.

### users

| Column | Storage / purpose |
| --- | --- |
| id | INTEGER primary key |
| username | TEXT, unique and required |
| telegram_id | INTEGER, nullable until linked |
| created_at | DATETIME, creation timestamp |
| linked_at | UTC ISO 8601 string for new links |

`idx_users_username` indexes usernames. `idx_users_telegram_id` is a unique partial
index on `telegram_id WHERE telegram_id IS NOT NULL`. Migration retains the oldest
known link for each duplicate ID, disconnects the others and logs a warning for each.

### login_requests

| Column | Storage / purpose |
| --- | --- |
| id | TEXT primary key, random UUID |
| user_id | INTEGER, account owner; reserved 0 for dummy requests |
| status | TEXT: pending, approved, denied or expired |
| session_token | TEXT access JWT, cleared after delivery |
| refresh_token | TEXT refresh secret, cleared with the access token after delivery |
| verification_code | INTEGER 10–99, never included in status responses |
| ip | TEXT requesting IP, NULL for dummy requests |
| user_agent | TEXT browser header, truncated to 200 characters; NULL for dummy requests |
| created_at | DATETIME, creation timestamp |
| expires_at | REAL Unix timestamp, login deadline |
| token_delivered_at | REAL Unix timestamp, nullable until delivery |

`idx_login_requests_user_id` indexes the owner. Approval, denial and expiry use
conditional updates. One-time delivery uses a serialized transaction to read the
original token pair and clear both before releasing the lock.

### registration_tokens

| Column | Storage / purpose |
| --- | --- |
| token_hash | TEXT primary key, SHA-256 of the random token |
| user_id | INTEGER, target account |
| expires_at | REAL Unix timestamp |
| used_at | REAL Unix timestamp, NULL until consumed |

The raw token is returned in the registration link and is never stored in this table.
Token consumption and account linking share one transaction and roll back together.

### sessions

| Column | Storage / purpose |
| --- | --- |
| id | TEXT primary key, UUID; access token sid |
| user_id | INTEGER, account owner |
| refresh_hash | TEXT unique, SHA-256 of the current refresh secret |
| previous_refresh_hash | TEXT SHA-256 of the last rotated secret, for reuse detection |
| created_at | REAL Unix timestamp |
| expires_at | REAL Unix timestamp, fixed session deadline |
| last_used_at | REAL Unix timestamp, nullable until refresh |
| revoked_at | REAL Unix timestamp, NULL while not revoked |
| ip | TEXT requesting IP, removed after retention threshold |
| user_agent | TEXT truncated browser header, removed after retention threshold |

An index on user_id supports listing and revocation. Access JWTs include sub,
user_id, sid, jti (UUID), type="access", iat and exp. Only refresh hashes persist
in sessions. User/session operations and account deletion are serialized with
BEGIN IMMEDIATE; dummy requests use user_id=0 and SQLite foreign keys stay disabled.

## Security and deployment

Registration tokens are random, hashed in SQLite, expire and are consumed atomically
with linking. Telegram IDs are unique; approval/denial checks the owner atomically.
Missing and unlinked usernames receive dummy expiring requests. Notifications run after
the response. Registration still reveals duplicate usernames. Keep login IDs and tokens private.
Rate limits are in memory: run one worker; limits are not shared across instances.
Username limits allow an attacker to temporarily lock out a known username.

Terminate HTTPS at a reverse proxy (nginx, Traefik or Caddy). Uvicorn must trust the proxy so
that IP rate limits and the IP shown in Telegram confirmations are the real client address. A
proxy on the host reaches the container through the Docker gateway (e.g. 172.17.0.1), never
from 127.0.0.1, so the Compose default is `FORWARDED_ALLOW_IPS=*`, which is safe only because the
API port is published on 127.0.0.1. If you publish the port on another interface, set the proxy's
exact address instead. When running uvicorn directly on the host, 127.0.0.1 is correct. Restrict
network access to the API and notification service and never use '*' on an externally reachable
API.

Privacy: real linked login requests and sessions record the requesting IP and
user-agent (at most 200 characters; notifications show at most 100). Fictitious
requests store no IP or user-agent. No geolocation is performed. `/unlink` deletes
all account data immediately. `LOGIN_HISTORY_RETENTION_DAYS=30` controls login
history deletion, deletion of sessions closed beyond that period, and removal of
IP/user-agent from older sessions even while those sessions remain active.
`REFRESH_TOKEN_TTL_DAYS=30` controls fixed session lifetime.
`PURGE_INTERVAL_SECONDS=3600` controls periodic retention cleanup, also run at API
startup. Maximum normal deletion delay is the retention threshold plus this interval;
a failed pass is logged and retried at the next interval. These positive settings
are present in both environment templates and Docker Compose.
