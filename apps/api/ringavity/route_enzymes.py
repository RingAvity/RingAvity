"""Read-only public protein cards, scoped to an indexed pathway step."""
import asyncio
import re
import time
from collections import OrderedDict
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Query, Request

from .collections_api import lookup
from .errors import AppError
from .review import budget, preview, result

router=APIRouter(prefix="/api/v1/workspace")
EC=re.compile(r"(?<![\d.])\d+\.\d+\.\d+\.\d+(?![\d.])")
ACC=re.compile(r"(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})")
cache=OrderedDict()
slots=asyncio.Semaphore(3)

def card(acc,name,organism):
    if not acc or not ACC.fullmatch(acc):return None
    return dict(id="uniprot_"+acc,accession=acc,name=(name or acc)[:420],
                organism=(organism or "")[:230],source_url="https://www.uniprot.org/uniprotkb/"+acc)

def direct_links(rid):
    if not rid.startswith("biocyc:") or preview():return []
    from .science import pmn_enzyme_links
    rows,accessions=pmn_enzyme_links(rid)
    cards=[card(r.get("accession"),r.get("name"),r.get("organism")) for r in rows]
    cards.extend(card(a,a,"") for a in accessions)
    return list({v["id"]:v for v in reversed(cards) if v}.values())[:15]

def local_ec(number):
    if preview():return []
    try:
        from . import unified_search,uniprot_search_lite
    except ImportError:
        return []
    if not uniprot_search_lite.available():return []
    store=unified_search._offline_store()
    if not store:return []
    url="https://rest.uniprot.org/uniprotkb/search?"+urlencode(
        {"query":"ec:"+number+" AND taxonomy_id:33090","format":"json","size":6})
    rows=uniprot_search_lite.lookup(url,store) or {}
    found=[]
    for raw in rows.get("results",[]):
        entry=unified_search._uniprot_entry_to_card(raw)
        if number not in EC.findall(entry.get("ec") or ""):continue
        match=card(entry["accession"],entry["name"],entry["organism"])
        if match:found.append(match)
    return found

async def ec_group(number):
    async with slots:
        if number in cache and cache[number][0]>time.monotonic():return cache[number][1]
        try:rows=await asyncio.to_thread(local_ec,number)
        except Exception:rows=[]
        source="plant_index"
        if not rows:
            source="reviewed"
            try:
                async with httpx.AsyncClient(trust_env=False,timeout=8) as http:
                    r=await http.get("https://rest.uniprot.org/uniprotkb/search",params={
                        "query":f"(ec:{number}) AND (reviewed:true)","format":"tsv",
                        "fields":"accession,protein_name,organism_name,ec","size":6})
                    r.raise_for_status()
                lines=r.text.splitlines()
                if not lines or not lines[0].startswith("Entry\t"):raise ValueError("unexpected format")
                for line in lines[1:]:
                    acc,name,organism,ecs=line.split("\t")
                    if number not in EC.findall(ecs):continue
                    item=card(acc,name,organism)
                    if item:rows.append(item)
            except (httpx.HTTPError,ValueError):
                return dict(ec=number,source=source,records=[],unavailable=True)
        group=dict(ec=number,source=source,records=rows)
        cache[number]=(time.monotonic()+(900 if rows else 90),group)
        if len(cache)>192:cache.popitem(last=False)
        return group

@router.get("/route-enzymes")
async def route_enzymes(request:Request,q:str=Query(min_length=4,max_length=184)):
    budget(request,"detail",200)
    index,_,route_id=q.partition(":")
    if not re.fullmatch(r"[0-9]{1,2}",index) or not 2<=len(route_id)<=180:
        raise AppError("BAD_STEP","请选择路径中的反应",400)
    try:data=await lookup("route",route_id)
    except Exception:raise AppError("PATH_UNAVAILABLE","暂时无法读取路径库",503) from None
    if not data or data.get("id")!=route_id or int(index)>=len(data["steps"]):
        raise AppError("STEP_MISSING","当前路径没有这一步反应",404)
    step=data["steps"][int(index)]
    rid=step["reaction_id"]
    numbers=list(dict.fromkeys(EC.findall(str(step.get("ec") or ""))))
    if len(numbers)>12:raise AppError("STEP_TOO_LARGE","此反应关联的酶分类过多",422)
    try:direct=await asyncio.to_thread(direct_links,rid)
    except Exception:direct=None
    groups=await asyncio.gather(*(ec_group(n) for n in numbers))
    if direct or direct is None:
        groups.insert(0,dict(ec="",source="pathway",records=direct or [],unavailable=direct is None))
    return result(dict(route_id=route_id,reaction_id=rid,groups=groups))
