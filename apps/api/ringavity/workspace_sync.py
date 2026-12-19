"""Explicit transfer of local project documents, separate from study-bound RingAgent logs."""
from contextlib import closing
import json
import os
import re
import secrets
import time
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
import httpx
from pydantic import BaseModel, ConfigDict, Field

from . import auth, settings
from .db import all_rows, encode, get_db, now, one, uid
from .errors import AppError

DESKTOP = 'ringavity://app'
ACTION = 'ringavity_workspace_pair'
PAIR_TTL = 300
LINK_TTL = 12 * 3600
DOC_BYTES = 1024 * 1024
ACCOUNT_BYTES = 16 * DOC_BYTES
ACCOUNT_COUNT = 100
LOCAL_ID = r'^local-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
CREDENTIAL = re.compile(
    r'(?:\b(?:sk-|cfut_|ghp_|LTAI|AKIA)[\w-]{12,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|'
    r'\bBearer\s+[\w._~-]{12,}|\b(?:api[_-]?key|access[_-]?key[_-]?secret|password|'
    r'node[_-]?token|ringavity_session)\b[\\"\'\s]*[=:][\\"\'\s]*\S{6,})', re.I
)


def ensure_schema():
    with closing(get_db()) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS workspace_sync_documents(
                owner_id TEXT NOT NULL REFERENCES users(id), doc_id TEXT NOT NULL,
                version INTEGER NOT NULL, title TEXT NOT NULL, updated_at TEXT NOT NULL,
                lines INTEGER NOT NULL, notes INTEGER NOT NULL, payload TEXT NOT NULL,
                bytes INTEGER NOT NULL, PRIMARY KEY(owner_id,doc_id));
            CREATE TABLE IF NOT EXISTS workspace_sync_grants(
                id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id),
                session_digest TEXT NOT NULL, proof_digest TEXT NOT NULL UNIQUE,
                digest TEXT NOT NULL UNIQUE, active INTEGER NOT NULL,
                expires_at REAL NOT NULL, created_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS workspace_sync_expiry ON workspace_sync_grants(expires_at);
        """)


def reply(value):
    return {'data':value, 'meta':{}}


class TransferRoute(APIRoute):
    """Only this router accepts desktop-origin requests; never allow cookies via CORS."""
    def get_route_handler(self):
        dispatch = super().get_route_handler()

        async def route(request):
            if request.headers.get('origin') != DESKTOP:
                return await dispatch(request)
            try:
                if auth.COOKIE in request.cookies:
                    raise AppError('ORIGIN_REJECTED', '桌面同步不使用网页 Cookie', 403)
                response = await dispatch(request)
            except AppError as exc:
                response = JSONResponse({'code':exc.code,'message':exc.message},status_code=exc.status)
            except RequestValidationError:
                response = JSONResponse({'code':'INPUT_INVALID','message':'请检查输入'},status_code=422)
            response.headers['Access-Control-Allow-Origin'] = DESKTOP
            response.headers['Vary'] = 'Origin'
            return response
        return route


router = APIRouter(prefix='/api/v1/workspace-sync', route_class=TransferRoute)


@router.options('/{path:path}')
def cors(request: Request):
    if request.headers.get('origin') != DESKTOP:
        raise AppError('ORIGIN_REJECTED', '不支持的同步来源', 403)
    return Response(status_code=204,headers={
        'Access-Control-Allow-Methods':'GET, POST',
        'Access-Control-Allow-Headers':'Authorization, Content-Type',
        'Access-Control-Max-Age':'600',
    })


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)


class Line(Strict):
    id: str = Field(min_length=1, max_length=80)
    role: Literal['user', 'assistant']
    content: str = Field(max_length=200000)


class Note(Strict):
    body: str = Field(max_length=48000)
    case_id: str | None = Field(default=None, max_length=50)
    angle: float
    tilt: float
    zoom: float = Field(ge=0.5, le=2.5)


class Revision(Strict):
    version: int = Field(ge=1)
    created_at: str = Field(max_length=48)
    note: Note


class Document(Strict):
    id: str = Field(pattern=LOCAL_ID)
    title: str = Field(min_length=1,max_length=160)
    updated_at: str = Field(max_length=48)
    lines: list[Line] = Field(max_length=1000)
    versions: list[Revision] = Field(max_length=500)
    caseId: int | None = Field(default=None,ge=0,le=2)


class Push(Strict):
    doc: Document
    owner: str = Field(min_length=1,max_length=128)
    expected_version: int = Field(ge=0)


class Proof(Strict):
    turnstile_token: str = Field(min_length=1,max_length=2048)


class Exchange(Strict):
    code: str = Field(pattern=r'^[A-F0-9]{24}$')


class Revoke(Strict):
    id: str = Field(min_length=1,max_length=64)


def widget():
    return os.environ.get('RINGAVITY_EMAIL_SITEKEY','') if os.environ.get('RINGAVITY_EMAIL_TURNSTILE_SECRET') else ''


async def verify(token: str):
    if not widget():
        raise AppError('SYNC_UNCONFIGURED','设备授权尚未配置人机验证',503)
    try:
        async with httpx.AsyncClient(trust_env=False,timeout=8) as client:
            response = await client.post('https://challenges.cloudflare.com/turnstile/v0/siteverify',
                data={'secret':os.environ['RINGAVITY_EMAIL_TURNSTILE_SECRET'],'response':token})
            response.raise_for_status()
            result = response.json()
    except (httpx.HTTPError,ValueError):
        raise AppError('SYNC_VERIFY_DOWN','人机验证服务暂不可用',503) from None
    if (not isinstance(result,dict) or result.get('success') is not True
            or result.get('action') != ACTION
            or result.get('hostname') != urlsplit(settings.PUBLIC_BASE_URL).hostname):
        raise AppError('SYNC_CHALLENGE','设备验证已失效，请重试',403)


def identity(request: Request, *, write=False):
    bearer=request.headers.get('authorization','')
    if not bearer and request.headers.get('origin') != DESKTOP:
        user = auth.require_write(request) if write else auth.require_user(request)
        return user['id'], user['name'], None
    if request.headers.get('origin') == DESKTOP and re.fullmatch(r'Bearer [A-Za-z0-9_-]{43}',bearer):
        stamp=time.time()
        row=one("""SELECT g.owner_id, g.id, u.name FROM workspace_sync_grants g
            JOIN sessions s ON s.digest=g.session_digest AND s.user_id=g.owner_id
            JOIN users u ON u.id=g.owner_id
            WHERE g.active=1 AND g.digest=? AND g.expires_at>? AND s.expires_at>?""",
            (auth.digest(bearer[7:]),stamp,stamp))
        if row:
            return row['owner_id'],row['name'],row['id']
    raise AppError('SYNC_EXPIRED','请重新配对桌面端',401)


@router.post('/pair')
async def pair(request: Request, proof: Proof):
    owner=auth.require_write(request)['id']
    await verify(proof.turnstile_token)
    stamp=time.time()
    code=secrets.token_hex(12).upper()
    with closing(get_db()) as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('DELETE FROM workspace_sync_grants WHERE expires_at<=?', (stamp,))
        n=db.execute('SELECT count(*) FROM workspace_sync_grants WHERE owner_id=?',(owner,)).fetchone()[0]
        if n>=10:
            raise AppError('SYNC_LIMIT','请先断开旧设备或等待配对码过期',429)
        inserted=db.execute("""INSERT OR IGNORE INTO workspace_sync_grants
            VALUES(?,?,?,?,?,0,?,?)""",(uid(),owner,auth.digest(request.cookies[auth.COOKIE]),
            auth.digest(proof.turnstile_token),auth.digest(code),stamp+PAIR_TTL,now())).rowcount
        if not inserted:
            raise AppError('SYNC_CHALLENGE','人机验证已使用，请重新验证',403)
        db.commit()
    return reply({'code':code,'expires_in':PAIR_TTL})


@router.post('/exchange')
def exchange(request: Request, value: Exchange):
    if request.headers.get('origin') != DESKTOP:
        raise AppError('ORIGIN_REJECTED','请使用本地客户端完成配对',403)
    token = secrets.token_urlsafe(32)
    stamp=time.time()
    with closing(get_db()) as db:
        db.execute('BEGIN IMMEDIATE')
        grant=db.execute("""SELECT g.id,s.expires_at FROM workspace_sync_grants g
            JOIN sessions s ON s.digest=g.session_digest AND s.user_id=g.owner_id
            WHERE g.digest=? AND g.active=0 AND g.expires_at>? AND s.expires_at>?""",
            (auth.digest(value.code),stamp,stamp)).fetchone()
        if not grant:
            raise AppError('SYNC_CODE','配对码无效或已过期',401)
        db.execute("""UPDATE workspace_sync_grants SET digest=?,active=1,expires_at=?,created_at=?
                      WHERE id=?""", (auth.digest(token),min(stamp+LINK_TTL,grant['expires_at']),now(),grant['id']))
        db.commit()
    return reply({'token':token})


@router.post('/disconnect')
def disconnect(request: Request, value: Revoke):
    owner,_,device=identity(request,write=True)
    with closing(get_db()) as db:
        db.execute('DELETE FROM workspace_sync_grants WHERE owner_id=? AND id=?',(owner,device or value.id))
        db.commit()
    return reply({'ok':True})


@router.get('/state')
def state(request: Request):
    owner,name,device=identity(request)
    docs=all_rows("""SELECT doc_id AS id,title,updated_at,version,lines,notes
        FROM workspace_sync_documents WHERE owner_id=? ORDER BY updated_at DESC""",(owner,))
    stamp=time.time()
    devices=[] if device else all_rows("""SELECT g.id,g.created_at,g.active FROM workspace_sync_grants g
        JOIN sessions s ON s.digest=g.session_digest AND s.user_id=g.owner_id
        WHERE g.owner_id=? AND g.expires_at>? AND s.expires_at>? ORDER BY g.created_at DESC""",(owner,stamp,stamp))
    return reply({'owner':owner,'name':name,'docs':docs,'device':device,'devices':devices,
                  'sitekey':'' if device else widget(), 'action':ACTION})


@router.get('/documents/{identifier}')
def pull(request: Request, identifier: str):
    owner,_,_=identity(request)
    row=one('SELECT payload,version FROM workspace_sync_documents WHERE owner_id=? AND doc_id=?',(owner,identifier))
    if not row:
        raise AppError('SYNC_MISSING','没有找到同步的项目',404)
    return reply({'doc':json.loads(row['payload']),'version':row['version'],'owner':owner})


@router.post('/documents')
def push(request: Request, body: Push):
    owner,_,_=identity(request,write=True)
    if body.owner != owner:
        raise AppError('SYNC_OWNER','同步账号已改变',403)
    doc=body.doc
    payload=encode(doc.model_dump(exclude_none=True))
    size=len(payload.encode())
    if size>DOC_BYTES:
        raise AppError('SYNC_SIZE','单个项目同步上限为 1 MiB',413)
    if not doc.lines and not doc.versions:
        raise AppError('SYNC_EMPTY','该项目还没有对话或笔记',422)
    if CREDENTIAL.search(payload):
        raise AppError('SYNC_SECRET','对话或笔记中可能含有密钥，请移除后重试',422)
    with closing(get_db()) as db:
        db.execute('BEGIN IMMEDIATE')
        existing=db.execute('SELECT version,bytes,payload FROM workspace_sync_documents WHERE owner_id=? AND doc_id=?',
                            (owner,doc.id)).fetchone()
        version=existing['version'] if existing else 0
        if existing and existing['payload']==payload:
            return reply({'version':version, 'id':doc.id})
        if version!=body.expected_version:
            raise AppError('SYNC_CONFLICT','云端已有更新，请先取回对照或保存为副本',409)
        count,used=db.execute('SELECT count(*),coalesce(sum(bytes),0) FROM workspace_sync_documents WHERE owner_id=?',
                              (owner,)).fetchone()
        if (not existing and count>=ACCOUNT_COUNT) or used+size-(existing['bytes'] if existing else 0)>ACCOUNT_BYTES:
            raise AppError('SYNC_QUOTA','已达到账号同步容量上限',413)
        db.execute("""INSERT INTO workspace_sync_documents VALUES(?,?,?,?,?,?,?,?,?)
            ON CONFLICT(owner_id,doc_id) DO UPDATE SET version=excluded.version, title=excluded.title,
            updated_at=excluded.updated_at,lines=excluded.lines,notes=excluded.notes,
            payload=excluded.payload,bytes=excluded.bytes""",
            (owner,doc.id,version+1,doc.title,now(),len(doc.lines),len(doc.versions),payload,size))
        db.commit()
    return reply({'version':version+1,'id':doc.id})
