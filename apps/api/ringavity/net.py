"""Bounded scientific downloads from an explicit, non-user-extensible allowlist."""
import asyncio
import hashlib
import ipaddress
import json
import socket
import time
from urllib.parse import urlsplit, urljoin
import httpx
from . import settings
from .errors import AppError

OFFICIAL_HOSTS = {'pubchem.ncbi.nlm.nih.gov','rest.uniprot.org','alphafold.ebi.ac.uk','data.rcsb.org','files.rcsb.org','search.rcsb.org','www.ebi.ac.uk','www.rhea-db.org','sparql.rhea-db.org','rest.kegg.jp','api.openai.com','ftp.expasy.org','ftp.ebi.ac.uk'}
_lock = asyncio.Lock()
_last = {}

def validate_url(url):
    u=urlsplit(url)
    if u.scheme!='https' or u.hostname not in OFFICIAL_HOSTS or u.username or u.password or u.port not in (443,None):
        raise AppError('SOURCE_NOT_ALLOWED','数据来源不在允许清单中',400)
    for entry in socket.getaddrinfo(u.hostname,443,type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(entry[4][0]).is_global:
            raise AppError('SOURCE_ADDRESS_REJECTED','数据来源地址不可用',502)

async def fetch(url, *, method='GET', data=None, json_body=None, max_bytes=8_000_000, cache=True, headers=None, timeout=35):
    if method=='GET' and urlsplit(url).hostname=='alphafold.ebi.ac.uk':
        from .alphafold_offline import lookup_bytes,OfflineAFDBError
        try:local=await asyncio.to_thread(lookup_bytes,url)
        except OfflineAFDBError as exc:raise AppError('LOCAL_AFDB_UNAVAILABLE','本地结构数据读取未完成，请稍后重试',503) from exc
        if local is not None:
            if len(local)>max_bytes:raise AppError('SOURCE_TOO_LARGE','结构文件超过处理上限',413)
            return local
    # Only calls in this module build source URLs. No arbitrary URL import endpoint exists.
    key=hashlib.sha256((method+url+json.dumps(data or json_body or {},sort_keys=True)).encode()).hexdigest()
    path=settings.DATA_ROOT/'cache/api'/key
    if cache and path.exists() and time.time()-path.stat().st_mtime<86400:
        return path.read_bytes()
    for retry in range(3):
        current=url
        async with httpx.AsyncClient(timeout=timeout,follow_redirects=False,trust_env=False) as client:
            for _ in range(4):
                await asyncio.to_thread(validate_url,current)
                host=urlsplit(current).hostname
                async with _lock:
                    delay=.55-(time.monotonic()-_last.get(host,0))
                    if delay>0:await asyncio.sleep(delay)
                    _last[host]=time.monotonic()
                try:
                    async with client.stream(method,current,data=data,json=json_body,headers={'User-Agent':'Ringavity/0.1 (contact@ringavity.org)',**(headers or {})}) as response:
                        if response.status_code in (301,302,303,307,308):
                            current=urljoin(current,response.headers.get('location',''))
                            continue
                        if response.status_code in (429,502,503,504) and retry<2:
                            await asyncio.sleep(min(3*(retry+1),6));break
                        if response.status_code==404:raise AppError('SOURCE_NOT_FOUND','未找到对应的数据条目',404)
                        if response.status_code>=400:raise AppError('SOURCE_UNAVAILABLE','数据接口暂不可用',502)
                        if int(response.headers.get('content-length','0') or 0)>max_bytes:raise AppError('SOURCE_TOO_LARGE','数据文件超过处理上限',413)
                        parts=[];total=0
                        async for chunk in response.aiter_bytes():
                            total+=len(chunk)
                            if total>max_bytes:raise AppError('SOURCE_TOO_LARGE','数据文件超过处理上限',413)
                            parts.append(chunk)
                        raw=b''.join(parts)
                        if cache:
                            path.parent.mkdir(parents=True,exist_ok=True)
                            temporary=path.with_suffix('.'+hashlib.sha256(str(time.time_ns()).encode()).hexdigest()[:8]+'.part')
                            temporary.write_bytes(raw);temporary.replace(path)
                        return raw
                except httpx.RequestError as e:
                    if retry>=2:raise AppError('SOURCE_TIMEOUT','数据源连接超时',502) from e
                    break
    raise AppError('SOURCE_UNAVAILABLE','数据接口暂不可用',502)

async def fetch_json(url, **kwargs):
    if urlsplit(url).hostname=='alphafold.ebi.ac.uk':
        from .alphafold_offline import lookup_json,OfflineAFDBError
        try:local=await asyncio.to_thread(lookup_json,url)
        except OfflineAFDBError as exc:raise AppError('LOCAL_AFDB_UNAVAILABLE','本地结构数据读取未完成，请稍后重试',503) from exc
        if local is not None:return local
    if urlsplit(url).hostname=='rest.uniprot.org':
        from .uniprot_offline import lookup_json,OfflineError
        try:local=await asyncio.to_thread(lookup_json,url,settings.DATA_ROOT/'cache')
        except OfflineError as e:raise AppError('LOCAL_UNIPROT_UNAVAILABLE','本地 UniProt 数据读取未完成，请稍后重试',503) from e
        if local is not None:return local
    try:return json.loads(await fetch(url,**kwargs))
    except (ValueError,UnicodeError) as e:raise AppError('SOURCE_FORMAT_ERROR','数据接口格式与预期不符',502) from e
