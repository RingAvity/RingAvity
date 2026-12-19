"""Passwordless mailbox identity, using PyOTP and python-email-validator."""
from contextlib import closing
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
import hashlib
import hmac
import json
import os
import re
import secrets
import smtplib
import sqlite3
import ssl
import time
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from . import db, settings

router = APIRouter(prefix='/email')
ACTION = 'ringavity_email_login'
SMTP_HOST = os.environ.get('RINGAVITY_SMTP_HOST', 'smtp.example.org')
SENDER = os.environ.get('RINGAVITY_SMTP_SENDER', 'noreply@ringavity.org')
TTL = 600
MAX_ATTEMPTS = 5

MESSAGES = {
    'AUTH_EMAIL_UNAVAILABLE': ('邮箱登录尚未配置，请配置 SMTP 环境变量或启用本地模式。', 'Email sign-in is not configured. Configure SMTP or enable RINGAVITY_LOCAL_AUTH=true.'),
    'AUTH_EMAIL_ORIGIN': ('请在当前网站重新打开登录页。', 'Reopen the sign-in page on this site.'),
    'AUTH_EMAIL_INPUT': ('请检查邮箱地址或验证码格式。', 'Check the email address or code format.'),
    'AUTH_EMAIL_CHALLENGE': ('人机验证未通过，请重新验证。', 'Human verification did not pass. Please try again.'),
    'AUTH_EMAIL_LIMIT': ('请求过多，请稍后再试。', 'Too many requests. Please try again later.'),
    'AUTH_EMAIL_CODE': ('验证码无效或已过期。请核对，或重新获取。', 'The code is invalid or has expired. Check it or request a new code.'),
    'AUTH_EMAIL_SEND': ('邮件暂未发出，请稍后再试。', 'The email could not be sent. Please try again later.'),
}


def browser_language(value):
    for entry in value.split(','):
        language = entry.split(';', 1)[0].strip().lower().split('-', 1)[0]
        if language in ('zh', 'en'):
            return language
    return 'en'


def error(request, code, status):
    return JSONResponse({'code': code, 'message': MESSAGES[code][browser_language(request.headers.get('accept-language', 'zh')) == 'en']},
                        status_code=status, headers={'Cache-Control': 'no-store'})


def reply(data):
    return JSONResponse({'data': data, 'meta': {}}, headers={'Cache-Control': 'no-store'})


def sitekey():
    names = ('SITEKEY', 'TURNSTILE_SECRET', 'SMTP_PASSWORD', 'PEPPER', 'RATE_DB')
    if all(os.environ.get('RINGAVITY_EMAIL_' + k) for k in names):
        return os.environ['RINGAVITY_EMAIL_SITEKEY']
    return ''


def challenge_cookie():
    from .auth import COOKIE
    return COOKIE + '_email_challenge'


def key(label, value):
    return hmac.new(os.environ['RINGAVITY_EMAIL_PEPPER'].encode(), (label + '\0' + value).encode(), hashlib.sha256).hexdigest()


def origin_ok(request):
    return request.headers.get('origin') == settings.PUBLIC_BASE_URL and request.headers.get('sec-fetch-site') != 'cross-site'


async def json_input(request):
    if request.headers.get('content-type', '').split(';', 1)[0].strip() != 'application/json':
        return None
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 4096:
            return None
        body.extend(chunk)
    try:
        value = json.loads(body)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def normalized_email(value):
    from email_validator import EmailNotValidError, validate_email
    if not isinstance(value, str) or not 3 <= len(value.strip()) <= 254:
        return None
    try:
        return validate_email(value.strip(), check_deliverability=False, allow_smtputf8=False).ascii_email
    except EmailNotValidError:
        return None


def init_local(con):
    con.execute('CREATE TABLE IF NOT EXISTS email_login_challenges (digest TEXT PRIMARY KEY, email TEXT NOT NULL, code_digest TEXT NOT NULL, expires_at REAL NOT NULL, attempts INTEGER NOT NULL, sent INTEGER NOT NULL DEFAULT 0)')
    con.execute('CREATE INDEX IF NOT EXISTS email_login_challenge_expiry ON email_login_challenges(expires_at)')
    con.execute('CREATE TABLE IF NOT EXISTS email_login_identities (email TEXT PRIMARY KEY, user_id TEXT NOT NULL UNIQUE REFERENCES users(id))')


def quota(ip, email=None, proof=None):
    """Atomic cross-site reservation. Failed SMTP attempts still count."""
    stamp = time.time()
    ip_key = key('ip', ip)
    kind = 'send' if email else 'challenge'
    with closing(sqlite3.connect(os.environ['RINGAVITY_EMAIL_RATE_DB'], timeout=5)) as con:
        con.execute('CREATE TABLE IF NOT EXISTS email_quota (kind TEXT NOT NULL, at REAL NOT NULL, ip TEXT NOT NULL, address TEXT NOT NULL)')
        con.execute('CREATE INDEX IF NOT EXISTS email_quota_time ON email_quota(kind,at)')
        con.execute('CREATE TABLE IF NOT EXISTS email_used_tokens (digest TEXT PRIMARY KEY, at REAL NOT NULL)')
        con.execute('BEGIN IMMEDIATE')
        con.execute('DELETE FROM email_quota WHERE at<=? OR (kind=? AND at<=?)', (stamp - 86400, 'challenge', stamp - 100))
        con.execute('DELETE FROM email_used_tokens WHERE at<=?', (stamp - 600,))

        def allowed(window, maximum, field=None, value=None):
            sql = 'SELECT COUNT(*) FROM email_quota WHERE kind=? AND at>?'
            args = (kind, stamp - window)
            if field:
                sql += ' AND ' + field + '=?'
                args += (value,)
            return con.execute(sql, args).fetchone()[0] < maximum

        address = key('email-rate', email.casefold()) if email else ''
        if email:
            ok = all((allowed(100, 180), allowed(86400, 430), allowed(600, 15, 'ip', ip_key),
                      allowed(60, 1, 'address', address), allowed(3600, 5, 'address', address)))
        else:
            ok = allowed(100, 500) and allowed(100, 30, 'ip', ip_key)
        if ok and proof:
            ok = con.execute('INSERT OR IGNORE INTO email_used_tokens VALUES(?,?)', (key('turnstile', proof), stamp)).rowcount == 1
        if ok:
            con.execute('INSERT INTO email_quota VALUES(?,?,?,?)', (kind, stamp, ip_key, address))
        con.commit()
        return ok


async def verify_turnstile(response):
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=8) as client:
            result = await client.post('https://challenges.cloudflare.com/turnstile/v0/siteverify',
                data={'secret': os.environ['RINGAVITY_EMAIL_TURNSTILE_SECRET'], 'response': response})
        result.raise_for_status()
        value = result.json()
        return (value.get('success') is True and value.get('action') == ACTION
                and value.get('hostname') == urlsplit(settings.PUBLIC_BASE_URL).hostname)
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


def message(email, code, language):
    zh = language == 'zh'
    brand = 'RingAvity'
    title = '你的登录验证码' if zh else 'Your sign-in code'
    lead = '请在登录页输入以下验证码，完成邮箱登录。' if zh else 'Enter this code on the sign-in page to continue.'
    expiry = '10 分钟内有效，仅可使用一次。' if zh else 'Valid for 10 minutes. Use it once.'
    caution = '请勿转发或透露验证码。若不是你在登录，忽略这封邮件即可。' if zh else 'Keep this code to yourself. If you didn’t try to sign in, you can ignore this email.'
    mail = EmailMessage()
    subj = f'{code} 是你的 {brand} 登录验证码' if zh else f'{code} is your {brand} sign-in code'
    mail['Subject'], mail['From'], mail['To'] = subj, brand + ' <' + SENDER + '>', email
    mail['Date'] = formatdate(usegmt=True)
    mail['Message-ID'] = make_msgid(domain=urlsplit(settings.PUBLIC_BASE_URL).hostname or 'ringavity.local')
    mail.set_content(f'{title}\n\n{code}\n\n{expiry}\n\n{caution}')
    mail.add_alternative(f'''<!doctype html><html lang="{language}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;background:#f2f5f4;color:#18312c;font-family:system-ui,-apple-system,'Segoe UI','Microsoft YaHei',sans-serif">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f2f5f4"><tr><td align="center" style="padding:32px 16px">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:520px;background:white;border:1px solid #dbe6e2;border-radius:12px">
<tr><td style="padding:22px 28px;border-bottom:1px solid #e8eeec;font-size:18px;font-weight:700;letter-spacing:.2px">{brand}</td></tr>
<tr><td style="padding:28px"><h1 style="margin:0 0 12px;font-size:25px;line-height:1.35">{title}</h1>
<p style="margin:0 0 22px;line-height:1.6;font-size:15px;color:#465b55">{lead}</p>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="background:#eaf3f0;border:1px solid #d3e5df;border-radius:8px;padding:16px;font-size:33px;font-weight:700;letter-spacing:7px;font-family:Consolas,'Courier New',monospace;color:#174c40">{code}</td></tr></table>
<p style="margin:15px 0 0;font-size:14px;line-height:1.65;color:#465b55">{expiry}</p></td></tr>
<tr><td style="padding:19px 28px;border-top:1px solid #e8eeec;font-size:13px;line-height:1.7;color:#465b55">{caution}</td></tr>
</table></td></tr></table></body></html>''', subtype='html')
    return mail


def deliver(email, code, language):
    with smtplib.SMTP_SSL(SMTP_HOST, 465, timeout=8, context=ssl.create_default_context()) as smtp:
        smtp.login(SENDER, os.environ['RINGAVITY_EMAIL_SMTP_PASSWORD'])
        smtp.send_message(message(email, code, language), from_addr=SENDER, to_addrs=[email])


def new_code():
    import pyotp
    return pyotp.HOTP(pyotp.random_base32()).at(0)


def prepare(request, ip, email, language, proof):
    from . import auth
    if not quota(ip, email, proof):
        return None
    nonce = secrets.token_urlsafe(32)
    challenge = auth.digest(nonce)
    code = new_code()
    with closing(db.get_db()) as con:
        init_local(con)
        con.execute('DELETE FROM email_login_challenges WHERE expires_at<=?', (time.time(),))
        con.execute('INSERT INTO email_login_challenges(digest,email,code_digest,expires_at,attempts,sent) VALUES(?,?,?,?,0,0)',
                    (challenge, email, key('code', challenge + ':' + code), time.time() + TTL))
        con.commit()
    try:
        deliver(email, code, language)
    except (OSError, smtplib.SMTPException):
        db.write('DELETE FROM email_login_challenges WHERE digest=?', (challenge,))
        raise
    with closing(db.get_db()) as con:
        previous = request.cookies.get(challenge_cookie(), '')
        if previous:
            con.execute('DELETE FROM email_login_challenges WHERE digest=?', (auth.digest(previous),))
        con.execute('UPDATE email_login_challenges SET sent=1 WHERE digest=?', (challenge,))
        con.commit()
    return nonce


def use_code(request, nonce, code):
    from . import auth
    challenge = auth.digest(nonce)
    with closing(db.get_db()) as con:
        init_local(con)
        con.execute('BEGIN IMMEDIATE')
        con.execute('DELETE FROM email_login_challenges WHERE expires_at<=?', (time.time(),))
        row = con.execute('SELECT * FROM email_login_challenges WHERE digest=? AND sent=1', (challenge,)).fetchone()
        if not row:
            con.commit()
            return None
        if not hmac.compare_digest(row['code_digest'], key('code', challenge + ':' + code)):
            if row['attempts'] + 1 >= MAX_ATTEMPTS:
                con.execute('DELETE FROM email_login_challenges WHERE digest=?', (challenge,))
            else:
                con.execute('UPDATE email_login_challenges SET attempts=attempts+1 WHERE digest=?', (challenge,))
            con.commit()
            return None
        con.execute('DELETE FROM email_login_challenges WHERE digest=?', (challenge,))
        stamp = db.now()
        found = con.execute('SELECT u.id,u.identifier,u.name FROM email_login_identities e JOIN users u ON u.id=e.user_id WHERE e.email=?', (row['email'],)).fetchone()
        if found:
            user_id, identifier, name = found['id'], found['identifier'], found['name']
            con.execute('UPDATE users SET last_login_at=? WHERE id=?', (stamp, user_id))
        else:
            user_id = db.uid()
            identifier = 'email:' + user_id
            name = row['email'].rsplit('@', 1)[0][:64]
            con.execute('INSERT INTO users(id,identifier,name,created_at,last_login_at) VALUES(?,?,?,?,?)', (user_id, identifier, name, stamp, stamp))
            con.execute('INSERT INTO email_login_identities VALUES(?,?)', (row['email'], user_id))
        session = secrets.token_urlsafe(48)
        previous = request.cookies.get(auth.COOKIE, '')
        if previous:
            con.execute('DELETE FROM sessions WHERE digest=?', (auth.digest(previous),))
        qr_cookie = getattr(auth, 'FLOW_COOKIE', None) or auth.FLOW
        qr = request.cookies.get(qr_cookie, '')
        if qr:
            con.execute('DELETE FROM auth_flows WHERE digest=?', (auth.digest(qr),))
        con.execute('INSERT INTO sessions VALUES(?,?,?,?,?)', (auth.digest(session), user_id, auth.digest(auth.digest('csrf:' + session)), time.time() + settings.SESSION_SECONDS, stamp))
        con.execute('INSERT INTO login_events(user_id,identifier,name,occurred_at,ip,method,outcome) VALUES(?,?,?,?,?,?,?)',
                    (user_id, identifier, name, stamp, auth.client_ip(request), 'email_otp', 'success'))
        con.commit()
        return session


@router.get('/config')
def config():
    value = sitekey()
    return reply({'enabled': bool(value), 'sitekey': value})


@router.post('/request')
async def request_code(request: Request):
    from . import auth
    if not origin_ok(request):
        return error(request, 'AUTH_EMAIL_ORIGIN', 403)
    if not sitekey():
        return error(request, 'AUTH_EMAIL_UNAVAILABLE', 503)
    data = await json_input(request)
    if not data or not (email := normalized_email(data.get('email'))):
        return error(request, 'AUTH_EMAIL_INPUT', 422)
    response = data.get('turnstile_token')
    if not isinstance(response, str) or not 1 <= len(response) <= 2048:
        return error(request, 'AUTH_EMAIL_CHALLENGE', 403)
    ip = auth.client_ip(request)
    try:
        if not await run_in_threadpool(quota, ip):
            return error(request, 'AUTH_EMAIL_LIMIT', 429)
        if not await verify_turnstile(response):
            return error(request, 'AUTH_EMAIL_CHALLENGE', 403)
        language = data.get('language')
        if language not in ('zh', 'en'):
            language = browser_language(request.headers.get('accept-language', ''))
        nonce = await run_in_threadpool(prepare, request, ip, email, language, response)
    except (OSError, smtplib.SMTPException):
        return error(request, 'AUTH_EMAIL_SEND', 503)
    except sqlite3.Error:
        return error(request, 'AUTH_EMAIL_UNAVAILABLE', 503)
    if not nonce:
        return error(request, 'AUTH_EMAIL_LIMIT', 429)
    result = reply({'sent': True, 'expires_in': TTL, 'resend_after': 60})
    result.set_cookie(challenge_cookie(), nonce, max_age=TTL, secure=settings.COOKIE_SECURE, httponly=True, samesite='strict', path='/api/v1/auth/email')
    return result


@router.post('/verify')
async def verify_code(request: Request):
    from . import auth
    if not origin_ok(request):
        return error(request, 'AUTH_EMAIL_ORIGIN', 403)
    if not sitekey():
        return error(request, 'AUTH_EMAIL_UNAVAILABLE', 503)
    data = await json_input(request)
    code = data.get('code') if data else None
    nonce = request.cookies.get(challenge_cookie(), '')
    if not isinstance(code, str) or not re.fullmatch('[0-9]{6}', code) or not re.fullmatch('[A-Za-z0-9_-]{43}', nonce):
        return error(request, 'AUTH_EMAIL_CODE', 422)
    try:
        session = await run_in_threadpool(use_code, request, nonce, code)
    except sqlite3.Error:
        return error(request, 'AUTH_EMAIL_UNAVAILABLE', 503)
    if not session:
        return error(request, 'AUTH_EMAIL_CODE', 422)
    result = reply({'status': 'success'})
    result.set_cookie(auth.COOKIE, session, max_age=settings.SESSION_SECONDS, secure=settings.COOKIE_SECURE, httponly=True, samesite='lax', path='/')
    result.delete_cookie(challenge_cookie(), path='/api/v1/auth/email', secure=settings.COOKIE_SECURE, httponly=True, samesite='strict')
    result.delete_cookie(getattr(auth, 'FLOW_COOKIE', None) or auth.FLOW, path='/', secure=settings.COOKIE_SECURE, httponly=True, samesite='lax')
    return result
