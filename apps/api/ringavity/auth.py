"""Session authentication: email OTP, optional SSO bridge, or local self-hosted dev auth.

No guest path, no university passwords/cookies retained. QR flow tokens stay server-side.
"""
from contextlib import closing
import base64
import hashlib
import ipaddress
import re
import secrets
import time
import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse
from . import settings
from .db import get_db, now, uid, one, write
from .errors import AppError
from .email_login import router as email_router

router=APIRouter(prefix='/api/v1/auth')
router.include_router(email_router)
COOKIE='ringavity_session'
FLOW_COOKIE='ringavity_qr'

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def client_ip(request):
    peer=request.client.host if request.client else 'unknown'
    if peer in ('127.0.0.1','::1'):
        value=request.headers.get('x-real-ip',peer)
        try:return str(ipaddress.ip_address(value))
        except ValueError:return peer
    return peer

def current_user(request):
    token=request.cookies.get(COOKIE,'')
    if not token or len(token)>200:return None
    user=one('SELECT u.id,u.identifier,u.name,s.expires_at FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.digest=? AND s.expires_at>?',(digest(token),time.time()))
    if not user:return None
    user.pop('expires_at',None)
    user['csrf_token']=digest('csrf:'+token)
    return user

def require_user(request):
    user=current_user(request)
    if not user:raise AppError('AUTH_REQUIRED','请先登录',401)
    return user

def check_origin(request):
    if request.headers.get('origin') != settings.PUBLIC_BASE_URL:
        raise AppError('ORIGIN_REJECTED','请求来源无效',403)

def require_write(request):
    user=require_user(request)
    check_origin(request)
    csrf=request.headers.get('x-csrf-token','')
    if not secrets.compare_digest(csrf,user['csrf_token']):
        raise AppError('CSRF_REJECTED','请刷新工作台后重试',403)
    return user

async def bridge(method,path,request,**kwargs):
    # This endpoint is configured by the operator, never by uploaded data or user input.
    if not settings.AUTH_BRIDGE_BASE:
        raise AppError('AUTH_UNAVAILABLE','扫码服务尚未配置',503)
    try:
        async with httpx.AsyncClient(timeout=35,trust_env=False,follow_redirects=False) as client:
            response=await client.request(method,settings.AUTH_BRIDGE_BASE+path,headers={'X-Forwarded-For':client_ip(request)},**kwargs)
        if response.status_code==410:return {'status':'expired'}
        if response.status_code==429:raise AppError('RATE_LIMITED','请求较频繁，请稍后再试',429)
        if response.status_code!=200:raise AppError('AUTH_UNAVAILABLE','扫码服务暂不可用',502)
        return response.json()
    except (httpx.RequestError,ValueError) as e:
        raise AppError('AUTH_UNAVAILABLE','扫码服务暂不可用',502) from e

@router.get('/start')
def start():
    return RedirectResponse('/login',status_code=303)

@router.get('/me')
def me(request:Request):
    return {'data':require_user(request),'meta':{}}

@router.get('/qr')
async def qr(request:Request):
    # Fetch metadata/QR does not establish a login or spend computation budget.
    if request.headers.get('sec-fetch-site')=='cross-site':
        raise AppError('ORIGIN_REJECTED','请求来源无效',403)
    payload=await bridge('POST','/auth/start',request,json={'next':'/chat/'})
    login_id=payload.get('login_id');image=payload.get('qr_image','')
    if not isinstance(login_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{20,150}',login_id):
        raise AppError('AUTH_FORMAT_ERROR','扫码服务响应格式不符',502)
    if not isinstance(image,str) or not image.startswith('data:image/png;base64,') or len(image)>1_000_000:
        raise AppError('AUTH_FORMAT_ERROR','二维码格式不符',502)
    try:base64.b64decode(image.split(',',1)[1],validate=True)
    except ValueError as e:raise AppError('AUTH_FORMAT_ERROR','二维码格式不符',502) from e
    token=secrets.token_urlsafe(32);expires=min(int(payload.get('expires_in',180)),600)
    with closing(get_db()) as db:
        db.execute('DELETE FROM auth_flows WHERE expires_at<?',(time.time(),))
        old=request.cookies.get(FLOW_COOKIE)
        if old:db.execute('DELETE FROM auth_flows WHERE digest=?',(digest(old),))
        db.execute('INSERT INTO auth_flows(digest,login_id,expires_at) VALUES(?,?,?)',(digest(token),login_id,time.time()+expires))
        db.commit()
    response=JSONResponse({'data':{'qr_image':image,'expires_in':expires,'status':'waiting'},'meta':{}})
    response.set_cookie(FLOW_COOKIE,token,max_age=expires,secure=settings.COOKIE_SECURE,httponly=True,samesite='lax',path='/')
    return response

@router.get('/status')
async def status(request:Request):
    token=request.cookies.get(FLOW_COOKIE,'')
    flow=one('SELECT login_id,expires_at FROM auth_flows WHERE digest=?',(digest(token),)) if token else None
    if not flow or flow['expires_at']<time.time():return {'data':{'status':'expired'},'meta':{}}
    payload=await bridge('GET','/auth/status',request,params={'login_id':flow['login_id']})
    identity=payload.get('user') or {}
    # Only the university-verified sno + real name pair is accepted. Never accept client IDs.
    if payload.get('status')=='success' or (payload.get('kind')=='school' and identity):
        identifier=str(identity.get('sno','')).strip()
        name=str(identity.get('username','')).strip()
        if not identifier or not name or len(identifier)>80 or len(name)>100:
            raise AppError('AUTH_IDENTITY_MISSING','认证未返回完整姓名和学工号',502)
        session=secrets.token_urlsafe(48);stamp=now()
        with closing(get_db()) as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT login_id FROM auth_flows WHERE digest=? AND expires_at>?',(digest(token),time.time())).fetchone()
            if not row:raise AppError('AUTH_EXPIRED','二维码已使用，请刷新',410)
            user=db.execute('SELECT id FROM users WHERE identifier=?',(identifier,)).fetchone()
            user_id=user['id'] if user else uid()
            db.execute('INSERT INTO users VALUES(?,?,?,?,?) ON CONFLICT(identifier) DO UPDATE SET name=excluded.name,last_login_at=excluded.last_login_at',(user_id,identifier,name,stamp,stamp))
            db.execute('INSERT INTO sessions VALUES(?,?,?,?,?)',(digest(session),user_id,digest(digest('csrf:'+session)),time.time()+settings.SESSION_SECONDS,stamp))
            db.execute('INSERT INTO login_events(user_id,identifier,name,occurred_at,ip,method,outcome) VALUES(?,?,?,?,?,?,?)',(user_id,identifier,name,stamp,client_ip(request),'sso_bridge','success'))
            db.execute('DELETE FROM auth_flows WHERE digest=?',(digest(token),))
            db.execute('DELETE FROM sessions WHERE expires_at<?',(time.time(),))
            db.commit()
        response=JSONResponse({'data':{'status':'success'},'meta':{}})
        response.set_cookie(COOKIE,session,max_age=settings.SESSION_SECONDS,secure=settings.COOKIE_SECURE,httponly=True,samesite='lax',path='/')
        response.delete_cookie(FLOW_COOKIE,path='/',secure=settings.COOKIE_SECURE,httponly=True,samesite='lax')
        return response
    state=payload.get('status','waiting')
    return {'data':{'status':state if state in ('waiting','scanned','expired') else 'waiting'},'meta':{}}

@router.post('/logout')
def logout(request:Request):
    require_write(request)
    token=request.cookies.get(COOKIE,'')
    write('DELETE FROM sessions WHERE digest=?',(digest(token),))
    response=JSONResponse({'data':{'ok':True},'meta':{}})
    response.delete_cookie(COOKIE,path='/',secure=settings.COOKIE_SECURE,httponly=True,samesite='lax')
    return response


from .public_browse import router as public_router
@router.post('/local')
async def local_sign_in(request: Request):
    """Self-hosted local workbench sign-in (enabled only when RINGAVITY_LOCAL_AUTH=true)."""
    if not settings.LOCAL_AUTH_ENABLED:
        raise AppError('AUTH_UNAVAILABLE', 'Local quick sign-in is disabled; use email OTP or configured SSO.', 403)
    body = {}
    try:
        body = await request.json()
    except Exception:
        pass
    name = str(body.get('name') or 'Local Researcher').strip()[:80] or 'Local Researcher'
    ident = str(body.get('identifier') or 'local@ringavity.local').strip().lower()[:120]
    stamp = now()
    token = secrets.token_urlsafe(32)
    tok_digest = digest(token)
    csrf_tok = digest('csrf:' + token)
    with closing(get_db()) as db:
        row = db.execute('SELECT id FROM users WHERE identifier=?', (ident,)).fetchone()
        if row:
            user_id = row['id']
            db.execute('UPDATE users SET name=?,last_login_at=? WHERE id=?', (name, stamp, user_id))
        else:
            user_id = uid()
            db.execute('INSERT INTO users(id,identifier,name,created_at,last_login_at) VALUES(?,?,?,?,?)', (user_id, ident, name, stamp, stamp))
        db.execute('INSERT INTO sessions(digest,user_id,csrf_digest,expires_at,created_at) VALUES(?,?,?,?,?)',
                   (tok_digest, user_id, digest(csrf_tok), time.time() + settings.SESSION_SECONDS, stamp))
        db.commit()
    resp = JSONResponse({'data': {'id': user_id, 'identifier': ident, 'name': name, 'csrf_token': csrf_tok}, 'meta': {}})
    resp.set_cookie(COOKIE, token, max_age=settings.SESSION_SECONDS, secure=settings.COOKIE_SECURE, httponly=True, samesite='lax', path='/')
    return resp

site_router=APIRouter()
site_router.include_router(router)
site_router.include_router(public_router)
router=site_router
