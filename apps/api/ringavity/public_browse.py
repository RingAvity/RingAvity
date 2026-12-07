"""Bounded local, read-only scientific browsing for visitors without accounts."""
from collections import defaultdict,deque
from threading import BoundedSemaphore,Lock
import functools,re,time

from fastapi import APIRouter,Query,Request
from fastapi.responses import JSONResponse

from . import db
from .errors import AppError

router=APIRouter(prefix='/api/v1/public')
_calls=defaultdict(deque);_total=deque();_lock=Lock();_slots=BoundedSemaphore(3)
ALIASES={'苯甲醇':'benzyl alcohol','苯甲醛':'benzaldehyde','水杨酸甲酯':'methyl salicylate','异丁香酚':'isoeugenol','L-苯丙氨酸':'L-phenylalanine','苯丙氨酸':'L-phenylalanine','反式肉桂酸':'trans-cinnamic acid','肉桂酸':'cinnamic acid','乙酸苄酯':'benzyl acetate','苯甲酸':'benzoic acid','水杨酸':'salicylic acid','丁香酚':'eugenol','香兰素':'vanillin','香草醛':'vanillin','对香豆酸':'p-coumaric acid','咖啡酸':'caffeic acid','阿魏酸':'ferulic acid','苯甲酰辅酶A':'benzoyl-CoA','2-苯乙醇':'2-phenylethanol','苯乙醇':'2-phenylethanol'}

def query(sql,args):
    if hasattr(db,'source_rows'):return db.source_rows(sql,args)
    return db.all_rows(sql,args)


def read(request,operation,*args):
    from .auth import client_ip
    ip=client_ip(request);now=time.monotonic()
    with _lock:
        while _total and _total[0]<now-60:_total.popleft()
        if len(_total)>=240 or (ip not in _calls and len(_calls)>=3000):return denied()
        events=_calls[ip]
        while events and events[0]<now-60:events.popleft()
        if len(events)>=36:return denied()
        events.append(now);_total.append(now)
        if len(_calls)>200:
            for key in [k for k,v in _calls.items() if v[-1]<now-60]:_calls.pop(key,None)
    if not _slots.acquire(blocking=False):return denied()
    try:
        return JSONResponse({'data':operation(*args),'meta':{'scope':'public_scientific_sources'}},headers={'Cache-Control':'no-store'})
    finally:_slots.release()


def denied():return JSONResponse({'code':'RATE_LIMITED','message':'公共检索请求过多，请稍后再试。'},status_code=429,headers={'Retry-After':'30','Cache-Control':'no-store'})


@functools.lru_cache(maxsize=160)
def compounds(term):
    from .chemical_identity import resolve as reconcile_compounds
    original=ALIASES.get(term,term)
    if re.fullmatch(r'(?:CHEBI|PUBCHEM):\d+',original,re.I):identifier=original.lower()
    elif re.fullmatch(r'C\d{5}',original,re.I):identifier='kegg:'+original.upper()
    elif original.isascii() and original.isdigit():identifier='pubchem:'+original
    else:identifier=original
    sql='SELECT id,name,formula,smiles,inchi_key,source_url FROM compounds WHERE id=? OR name=? COLLATE NOCASE OR inchi_key=? LIMIT 60'
    values=query(sql,(identifier,original,original.upper()))
    if not values and len(original)>=3 and all(c.isalnum() or c in ' -()' for c in original):
        values=query('SELECT id,name,formula,smiles,inchi_key,source_url FROM compounds WHERE name LIKE ? LIMIT 40',(original+'%',))
    deduped=reconcile_compounds(values,query)
    return deduped[:12]


@functools.lru_cache(maxsize=100)
def pathways(identifier):
    values=query('SELECT id,name,inchi_key FROM compounds WHERE id=?',(identifier,))
    if not values:raise AppError('COMPOUND_NOT_FOUND','未找到化合物',404)
    target=values[0];ids=[identifier]
    key=target.get('inchi_key')
    if key:
        ids=list(dict.fromkeys([identifier]+[r['id'] for r in query('SELECT id FROM compounds WHERE inchi_key=? LIMIT 24',(key,))]))
    marks=','.join('?' for _ in ids)
    routes=query("SELECT DISTINCT p.id,p.title,p.species,p.source,p.source_url FROM reaction_participants rp JOIN pathway_steps ps ON ps.reaction_id=rp.reaction_id JOIN pathways p ON p.id=ps.pathway_id WHERE rp.side IN ('product','substrate') AND rp.compound_id IN ("+marks+") ORDER BY CASE WHEN rp.side='product' THEN 0 ELSE 1 END, p.id LIMIT 12",tuple(ids))
    return {'compound':{'id':target['id'],'name':target['name']},'routes':routes}


@router.get('/compounds')
def search(request:Request,q:str=Query(min_length=2,max_length=150)):
    term=q.strip()
    if len(term)<2:raise AppError('QUERY_INVALID','请输入化合物名称或标识',422)
    return read(request,compounds,term)


@router.get('/pathways')
def sources(request:Request,compound_id:str=Query(min_length=1,max_length=200)):
    return read(request,pathways,compound_id)


@router.get('/search')
def public_unified_search(request:Request,q:str=Query(min_length=2,max_length=150)):
    term=q.strip()
    if len(term)<2:raise AppError('QUERY_INVALID','请输入化合物、酶名或 UniProt 编号',422)
    from . import unified_search
    def _run(t):
        return {'query':t,'compounds':compounds(t),'enzymes':unified_search.search_enzymes_sync(t,limit=8)}
    return read(request,_run,term)
