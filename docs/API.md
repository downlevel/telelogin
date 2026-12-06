# API reference

This page documents the raw API used by custom login UIs, the JavaScript client and the
Telegram bot. Most deployments do not need it: forward auth and OpenID Connect are described
in the [integration guide](INTEGRATION.md).

## Browser endpoints

| Browser endpoint | Method | Purpose |
| --- | --- | --- |
| `/` | GET | Account page with sign-in/logout |
| `/login?app=ID&rd=URL` | GET | Hosted Telegram login |
| `/sso/start` | POST JSON | Begin browser login (username, optional app and rd); returns login_id, verification_code and expires_in (seconds) |
| `/sso/complete` | POST JSON | Poll login_id; deliver browser cookie once |
| `/sso/verify` | GET | Proxy forward-auth; app header/query, optional redirect=1 |
| `/logout?app=ID&rd=URL` | GET | Logout confirmation |
| `/sso/logout` | POST JSON/form | Revoke browser session, clear cookie, redirect |

## Flow overview

### Registration

1. A client posts a username to `/register` and receives a Telegram deep link.
2. The API persists a hash of the random registration token with its expiry.
3. The user opens the link and presses START in the bot.
4. The bot sends the token and the sender's Telegram ID to protected `/auth/link-telegram`.
5. The API consumes the token and links the account in one transaction. A failed
   link leaves the token valid; a Telegram ID can belong to only one account.

### Login

1. The client posts the username to `/auth/start-login` and receives a pending login ID and a two-digit `verification_code`.
   Display the code prominently; selecting a wrong code in Telegram denies the request.
2. For linked users the API schedules a Telegram notification after sending the response.
   Missing or unlinked users receive a dummy request that can only expire.
3. The owner chooses the browser code or Deny. The bot calls the protected confirm or deny
   endpoint with the sender's Telegram ID (and code for confirmation). Only pending, unexpired requests can change.
4. The client polls `POST /auth/status` sequentially with `{"login_id":"..."}`.
5. Confirmation produces `approved` with access and refresh tokens delivered once across POST and the
   deprecated GET endpoint. Later polls return `approved` without either token.
6. Deny produces `denied`; pending requests past the configured TTL become `expired`.
   Clients stop on a terminal state and enforce their own polling deadline.

## Raw API endpoints

| Method and path | Behavior |
| --- | --- |
| GET / | Browser account page (HTML) |
| GET /login | Hosted browser login; optional app and rd parameters |
| GET /health | 200 {"status":"ok","version":"2.0.0"} after a database query |
| POST /register | {"username":"alice"}; returns Telegram registration link; duplicate username 400 |
| GET /.well-known/openid-configuration | OIDC discovery |
| GET /jwks.json | Public RSA signing key |
| GET /authorize | Authorization code flow |
| POST /token | Form-encoded code redemption with client authentication |
| GET, POST /userinfo | Opaque Bearer token identity |
| POST /auth/link-telegram | Internal: {"token":"...","telegram_id":42}; atomic single-use registration link |
| POST /auth/start-login | {"username":"alice"}; always returns pending login_id and verification_code unless rate limited |
| POST /auth/confirm-login | Internal: {"login_id":"...","telegram_id":42,"verification_code":42}; owner approves pending unexpired login; returns only {"status":"authenticated"}, wrong code denies with 400 |
| POST /auth/deny-login | Internal: {"login_id":"...","telegram_id":42}; owner denies pending unexpired login |
| POST /auth/status | {"login_id":"..."}; pending/approved/denied/expired, or 404 |
| GET /status/{login_id} | Deprecated compatibility polling endpoint |
| GET /auth/me | Bearer access token; returns user_id, username, session_id and access expires_at (Unix seconds); invalid/revoked/expired token 401 |
| POST /auth/refresh | {"refresh_token":"..."}; rotates refresh and access tokens; invalid/expired/reused token 401; IP rate limited |
| POST /auth/logout | Bearer access token; revokes current session; idempotent for an already revoked session |
| POST /auth/logout-all | Active Bearer session required; revokes all user sessions; revoked token 401 |
| POST /internal/account | Internal: {"telegram_id":42}; account, active session count and last five real logins; missing account 404 |
| POST /internal/sessions | Internal: {"telegram_id":42}; active sessions with id, creation/last use, IP and user-agent |
| POST /internal/sessions/revoke | Internal: {"telegram_id":42,"session_id":"UUID"}; null means all; invalid UUID 422, unowned session 404 |
| POST /internal/account/delete | Internal: {"telegram_id":42}; atomically deletes account and associated rows; missing account 404 |

Internal endpoints require X-Internal-Key; missing/invalid keys return 401. The bot's
POST /notify-login requires the same key. Bot GET /health returns 200 only while its
Telegram application is running. API and bot healthchecks are defined separately in Compose.
Poll sequentially every two seconds, stop on a terminal status and enforce a timeout.
An approved status includes the original access and refresh tokens only once across both status endpoints.
See examples/curl_examples.md and examples/js_client/telelogin.js.

Tokens issued before this upgrade lack a session ID and are rejected: log in again.

Use `Authorization: Bearer <session_token>` with `GET /auth/me` to obtain
`user_id`, `username`, `session_id`, and the access token's `expires_at` (Unix seconds).
`POST /auth/refresh` accepts `{"refresh_token":"..."}` and returns both replacement
tokens. Refresh tokens are random secrets; only their SHA-256 hashes persist in
sessions. The original login delivery temporarily holds both plaintext tokens until
retrieval. Refresh expiry is fixed at session creation, not extended by rotation.
Reuse of the immediately previous refresh token revokes the session. Two concurrent
refreshes using the same token yield at most one success and revoke that session.
`POST /auth/logout` revokes the current session; `POST /auth/logout-all` revokes all
sessions of the user. Only logout accepts an otherwise valid token for an already revoked
session, making its retries idempotent. Logout-all requires an active session. Every protected request checks the database.

The JavaScript client stores both tokens and offers `me()`, `refresh()`, `logout()`,
and `logoutAll()`. `authenticatedRequest()` refreshes once after a 401 and retries
once. Concurrent requests share a refresh promise; storage is rechecked before
refresh. Where available, Web Locks serializes refreshes across browser tabs using
`telelogin-refresh`. Without Web Locks, simultaneous refreshes across tabs remain
possible and can trigger reuse revocation. `login(username, onStatusChange, onCode)`
exposes the browser code through `onCode`. The `/login` page uses the SSO cookie flow. The raw API and JavaScript client
are the option for storing tokens in the browser.

Telegram commands (private chat only — in groups the bot refuses them, so IPs and
browsers are never shown to other members): `/status` shows the linked account and last five login requests;
`/sessions` shows up to ten most recently used active sessions, reports any omitted
count, and offers individual/all revocation; `/unlink`
asks for confirmation then deletes the account, registration tokens, login history,
and sessions. Its username becomes available again.
