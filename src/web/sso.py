"""Hosted browser login and forward authentication."""
import html
import json
import logging
import re
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from src.config import settings
from src.services.auth_service import AuthService
from src.web.dependencies import get_db, get_limiter
from src.web.schemas import LoginStartRequest, LoginStatusRequest

router = APIRouter()
logger = logging.getLogger(__name__)
TEMPLATES = Path(__file__).with_name('templates')
STYLE = TEMPLATES.joinpath('style.css').read_text(encoding='utf-8')
PAGE = TEMPLATES.joinpath('page.html').read_text(encoding='utf-8').replace('/*STYLE*/', STYLE)


def page(title, body, status_code=200, headers=None):
    """Render a small HTML page in the hosted login style; body must already be escaped."""
    return HTMLResponse(PAGE.replace('{{TITLE}}', html.escape(title)).replace('{{BODY}}', body), status_code, headers=headers)


def origin(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('Invalid origin')
    port = parsed.port
    host = parsed.hostname.lower()
    if ':' in host:
        host = '[' + host + ']'
    return f'{parsed.scheme.lower()}://{host}' + (f':{port}' if port and port != (443 if parsed.scheme == 'https' else 80) else '')


def return_url(value, app=None):
    """Return an approved absolute target, or None. Reject ambiguous encodings."""
    if not isinstance(value, str) or not value or len(value) > 2048 or '\\' in value or any(ord(c) < 32 or ord(c) == 127 for c in value):
        return None
    # Reject encoded controls, backslashes and network-path references too, while
    # permitting ordinary encoded path/query values such as ?next=a%2Fb.
    decoded = value
    for _ in range(len(value)):
        next_value = unquote(decoded)
        if next_value == decoded:
            break
        decoded = next_value
        if "\\" in decoded or decoded.startswith('//') or any(ord(c) < 32 or ord(c) == 127 for c in decoded):
            return None
    if value.startswith('/') and not value.startswith('//'):
        return origin(settings.PUBLIC_URL) + value
    try:
        allowed = [origin(settings.PUBLIC_URL)] + (json.loads(app['origins']) if app else [])
        if origin(value) in allowed:
            return value
    except (ValueError, TypeError):
        pass
    return None


def csrf(request, form=False):
    content_type = request.headers.get('content-type', '').split(';')[0].lower()
    if content_type not in (('application/json', 'application/x-www-form-urlencoded') if form else ('application/json',)):
        raise HTTPException(403, 'Content-Type must be application/json' + (' or form' if form else ''))
    if 'origin' in request.headers and request.headers['origin'] != origin(settings.PUBLIC_URL):
        raise HTTPException(403, 'Invalid Origin')


def cookie(response, value='', clear=False):
    response.set_cookie(settings.SSO_COOKIE_NAME, value, max_age=0 if clear else settings.REFRESH_TOKEN_TTL_DAYS * 86400,
                        httponly=True, secure=settings.SSO_COOKIE_SECURE, samesite='lax', path='/', domain=settings.SSO_COOKIE_DOMAIN or None)


@router.get('/login')
async def login(request: Request, db=Depends(get_db)):
    app = await db.get_app(request.query_params.get('app'))
    rd = return_url(request.query_params.get('rd'), app)
    session = await db.browser_session(request.cookies.get(settings.SSO_COOKIE_NAME))
    if session and rd and request.query_params.get('force') != '1':
        return RedirectResponse(rd, 302)
    title = 'Sign in to ' + app['name'] if app else 'Sign in with Telegram'
    return HTMLResponse(request.app.state.login_html.replace('/*STYLE*/', STYLE).replace('{{TITLE}}', html.escape(title)))


@router.get('/')
async def home(request: Request, db=Depends(get_db)):
    session = await db.browser_session(request.cookies.get(settings.SSO_COOKIE_NAME))
    base = html.escape(settings.PUBLIC_URL, quote=True)
    if session:
        return page('Account', f'<h1>Signed in as {html.escape(session["username"])}</h1>'
                    '<p class="hint">This browser stays signed in to the apps that use TeleLogin. '
                    'To see or end your sessions, send /sessions to the bot in Telegram.</p>'
                    f'<div class="actions"><a class="secondary" href="{base}/logout">Log out</a></div>')
    return page('Account', '<h1>You are not signed in</h1>'
                '<p class="hint">Sign in with your username and confirm in Telegram.</p>'
                f'<div class="actions"><a class="primary" href="{base}/login">Sign in</a></div>')


@router.post('/sso/start')
async def start(request: Request, background_tasks: BackgroundTasks, db=Depends(get_db), limiter=Depends(get_limiter)):
    csrf(request)
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError('Expected object')
    except ValueError:
        raise HTTPException(422, 'Invalid JSON object') from None
    try:
        username = LoginStartRequest(**body).username
    except (ValueError, TypeError):
        raise HTTPException(422, 'Invalid username') from None
    ip = request.client.host if request.client else 'unknown'
    limiter.check('login', username, ip)
    app = await db.get_app(body.get('app'))
    rd = return_url(body.get('rd'), app) or settings.PUBLIC_URL + '/'
    login_id, code, user = await db.start_request(username, ip, request.headers.get('user-agent', ''), 'sso', app['id'] if app else None, rd)
    if user:
        import datetime
        background_tasks.add_task(AuthService(db).send_login_notification, user['telegram_id'], login_id, username, code,
                                  datetime.datetime.now(datetime.timezone.utc).isoformat(), ip, request.headers.get('user-agent', '')[:200], app['name'] if app else None)
    return {'login_id': login_id, 'status': 'pending', 'verification_code': code, 'expires_in': settings.LOGIN_REQUEST_TTL_SECONDS}


@router.post('/sso/complete')
async def complete(request: Request, db=Depends(get_db)):
    csrf(request)
    try:
        body = LoginStatusRequest(**await request.json())
    except (ValueError, TypeError):
        raise HTTPException(422, 'Invalid login_id') from None
    result = await db.complete_browser_login(body.login_id)
    if result is None:
        raise HTTPException(404, 'Login request not found')
    secret = result.pop('secret', None)
    response = JSONResponse(result)
    if secret:
        cookie(response, secret)
    return response


@router.get('/logout')
async def logout_page(request: Request, db=Depends(get_db)):
    app_id = request.query_params.get('app', '')
    app = await db.get_app(app_id)
    back = return_url(request.query_params.get('rd'), app)
    rd = back or settings.PUBLIC_URL + '/login'
    cancel = back or settings.PUBLIC_URL + '/'
    return page('Log out', '<h1>Log out?</h1>'
                '<p class="hint">This browser will be signed out of every app that uses TeleLogin.</p>'
                f'<form method="post" action="{html.escape(settings.PUBLIC_URL, quote=True)}/sso/logout">'
                f'<input type="hidden" name="app" value="{html.escape(app_id, quote=True)}">'
                f'<input type="hidden" name="rd" value="{html.escape(rd, quote=True)}">'
                '<div class="actions"><button class="primary">Confirm logout</button>'
                f'<a class="secondary" href="{html.escape(cancel, quote=True)}">Cancel</a></div></form>')


@router.post('/sso/logout')
async def logout(request: Request, db=Depends(get_db)):
    csrf(request, form=True)
    try:
        if request.headers.get('content-type', '').split(';')[0].lower() == 'application/json':
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError('Expected object')
        else:
            # URL-encoded forms need no multipart parser dependency.
            fields = parse_qs((await request.body()).decode('utf-8'), keep_blank_values=True)
            body = {key: values[-1] for key, values in fields.items()}
    except (ValueError, UnicodeError):
        raise HTTPException(422, 'Invalid logout body') from None
    app = await db.get_app(body.get('app'))
    rd = return_url(body.get('rd'), app) or settings.PUBLIC_URL + '/login'
    await db.browser_session(request.cookies.get(settings.SSO_COOKIE_NAME), revoke=True)
    response = RedirectResponse(rd, 303)
    cookie(response, clear=True)
    return response


@router.get('/sso/verify')
async def verify(request: Request, db=Depends(get_db)):
    headers = {'Cache-Control': 'no-store'}
    header, query = request.headers.get('x-telelogin-app'), request.query_params.get('app')
    redirect = request.query_params.get('redirect') == '1'
    if header is not None and query is not None and header != query:
        return Response(status_code=403, headers=headers)
    app_id = header if header is not None else query
    app = await db.get_app(app_id)
    if not app and (app_id is None or re.fullmatch(r'[a-z0-9][a-z0-9-]{0,39}', app_id)):
        logger.warning('Missing or unknown forward-auth app: %s', repr(app_id)[:80])
    session = await db.browser_session(request.cookies.get(settings.SSO_COOKIE_NAME))
    if not session:
        original = request.headers.get('x-original-url')
        if original is None:
            original = request.headers.get('x-forwarded-proto', '') + '://' + request.headers.get('x-forwarded-host', '') + request.headers.get('x-forwarded-uri', '')
        params = {'app': app_id or ''}
        rd = return_url(original, app)
        if rd:
            params['rd'] = rd
        target = settings.PUBLIC_URL + '/login?' + urlencode(params)
        if redirect:
            return RedirectResponse(target, 302, headers=headers)
        headers['X-TeleLogin-Login'] = target
        return Response(status_code=401, headers=headers)
    if not await db.allowed(app, session):
        if not redirect:
            return Response(status_code=403, headers=headers)
        base = html.escape(settings.PUBLIC_URL, quote=True)
        return page('Access denied', '<h1>Access denied</h1>'
                    f'<p class="hint">You are signed in as {html.escape(session["username"])}, but this account is not allowed '
                    'to use this app. Ask the administrator for access, or sign in with another account.</p>'
                    f'<div class="actions"><a class="secondary" href="{base}/logout">Log out</a></div>', 403, headers)
    headers.update({'X-TeleLogin-User': quote(session['username'], safe=''), 'X-TeleLogin-User-Id': session['public_id']})
    return Response(status_code=200, headers=headers)
