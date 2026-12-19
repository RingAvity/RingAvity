"""Public lookup adapters. The preview bridge only runs on the developer's loopback server."""
import asyncio
import json
import os
import re
import time
from collections import OrderedDict
from pathlib import Path

import httpx
from fastapi import APIRouter,Query,Request
from . import settings, papers, reference_views
from .review import budget, result, preview
from .errors import AppError

router=APIRouter(prefix="/api/v1/workspace")
cache=OrderedDict()
slots=asyncio.Semaphore(3)

async def lookup(mode,q):
    key=(mode,q)
    if key in cache and time.monotonic()<cache[key][0]:
        cache.move_to_end(key)
        return cache[key][1]
    async with slots:
        data=await asyncio.to_thread(reference_views.public_query,mode,q,settings.DATABASE_PATH)
    if len(json.dumps(data))<1500000:
        cache[key]=(time.monotonic()+900,data)
        while len(cache)>48:cache.popitem(last=False)
    return data

def paper_keys(row):
    return {k for k in (str(row.get('id') or '').lower(),str(row.get('doi') or '').lower(),
          str(row.get('pmid') or ''),row.get('url','').rstrip('/').lower()) if k}

@router.get("/papers")
async def literature(request:Request,q:str=Query(min_length=2,max_length=128),expand:bool=False):
    budget(request,"papers",100)
    q=q.strip()
    if len(q)<2:raise AppError("QUERY_INVALID","请输入关键词",422)
    unavailable=[]
    try:
        local=(await lookup("papers",q))["items"]
    except Exception:
        local=[]
        unavailable.append("RingAvity")
    rows=list(local)
    if not rows or expand:
        try:
            external=await papers.search(q)
            unavailable.extend(external["unavailable"])
            seen=set().union(*(paper_keys(r) for r in rows))
            for row in external["items"]:
                ids=paper_keys(row)
                if not ids & seen:
                    rows.append(row)
                    seen.update(ids)
        except ValueError:
            if not rows:raise AppError("SOURCES_UNAVAILABLE","文献服务暂不可达，请重试",503)
            unavailable.extend(["PubMed","Europe PMC"])
    return result({"items":rows,"unavailable":unavailable,"local_count":len(local),"expanded":bool(expand or not local)})

@router.get("/route")
async def route(request:Request,q:str=Query(min_length=2,max_length=180)):
    budget(request,"detail",200)
    try:data=await lookup("route",q)
    except Exception:raise AppError("PATH_UNAVAILABLE","暂时无法读取路径库",503) from None
    if not data:raise AppError("PATH_MISSING","未收录该路径的步骤",404)
    return result(data)

async def resolve_accession(accession):
    """Only a single exact versioned cross-reference can bridge NCBI and UniProt."""
    async with httpx.AsyncClient(trust_env=False,timeout=9) as client:
        response=await client.get("https://rest.uniprot.org/uniprotkb/search",
            params={"query":'"'+accession+'"',"format":"json","fields":"accession,xref_embl,xref_refseq","size":12})
        response.raise_for_status()
        mapping=set()
        for hit in response.json()["results"]:
            for ref in hit.get("uniProtKBCrossReferences",[]):
                if ref.get("database") not in ("EMBL","RefSeq"):continue
                if ref.get("id")==accession or any(p.get("key")=="ProteinId" and p.get("value")==accession for p in ref.get("properties",[])):
                    mapping.add(hit["primaryAccession"])
        return next(iter(mapping)) if len(mapping)==1 else None


def own_model(request,accession):
    from .auth import current_user
    from .db import one
    import hashlib
    user=current_user(request)
    if not user:return None
    row=one("""SELECT s.accession,s.provider,s.model_version,s.sequence_sha256,e.sequence,
        f.id AS file_id,f.format FROM structures s JOIN enzymes e ON e.id=s.enzyme_id
        JOIN files f ON f.structure_id=s.id AND f.owner_id=s.owner_id
        WHERE e.accession=? AND s.owner_id=? AND s.variant_id IS NULL
          AND s.provider IN ('boltz','alphafold_db','pdb') AND f.format IN ('cif','mmcif','pdb')
        ORDER BY s.created_at DESC LIMIT 1""",(accession,user["id"]))
    if not row or not row.get("sequence") or hashlib.sha256(row["sequence"].encode()).hexdigest()!=row["sequence_sha256"]:
        return None
    return {"model":row["accession"],"version":row["model_version"],"origin":"study",
            "provider":row["provider"],"format":row["format"],"file_id":row["file_id"]}


@router.get("/alpha")
async def alpha(request:Request,q:str=Query(min_length=6,max_length=18)):
    budget(request,"structure",100)
    q=q.upper()
    if not re.fullmatch(r"[A-Z0-9_]{5,14}(?:[.-]\d{1,3})?",q):
        raise AppError("ACCESSION_INVALID","缺少对应的 UniProt 编号",422)
    existing=own_model(request,q)
    if "." in q or "_" in q:
        if existing:return result(existing)
        try:q=await resolve_accession(q)
        except (httpx.HTTPError,KeyError,ValueError):
            raise AppError("REFERENCE_UNAVAILABLE","编号映射服务暂不可用",503) from None
        if not q:return result(None)
    try:data=await lookup("alpha",q)
    except Exception:raise AppError("STRUCTURE_OFFLINE","结构索引或存储暂不可用，请重试",503) from None
    if data:return result(dict(data,accession=q))
    if existing:return result(existing)
    # Only an actual index miss goes upstream. Never substitute a related protein.
    try:
        async with httpx.AsyncClient(timeout=12,trust_env=False) as client:
            r=await client.get("https://alphafold.ebi.ac.uk/api/prediction/"+q)
            if r.status_code==404:return result(None)
            r.raise_for_status()
            match=next((v for v in r.json() if v.get("uniprotAccession")==q and
                       re.fullmatch(r"https://alphafold\.ebi\.ac\.uk/files/AF-"+q+r"-F\d+-model_v\d+\.cif",v.get("cifUrl",""))),None)
            if not match:return result(None)
            return result({"accession":q,"model":match["entryId"],"version":match.get("latestVersion"),"origin":"AlphaFold DB",
                           "url":"https://alphafold.ebi.ac.uk/entry/"+q,"cifUrl":match["cifUrl"]})
    except (httpx.HTTPError,ValueError,TypeError,KeyError):
        raise AppError("AFDB_UNAVAILABLE","AlphaFold DB 暂不可用",503) from None

@router.get("/history/{kind}")
def history(request:Request,kind:str,study:str|None=None):
    from .auth import require_user
    from .db import all_rows
    from .context import require_study
    owner=require_user(request)["id"]
    if kind not in ("docking","dynamics"):raise AppError("HISTORY_UNKNOWN","记录不存在",404)
    if study:require_study(owner,study)
    table="jobs" if kind=="docking" else "md_nac_jobs"
    base="""SELECT j.id,j.study_id,j.created_at,j.status,j.error_code,s.title FROM """+table+""" j
            JOIN studies s ON s.id=j.study_id AND s.owner_id=j.owner_id WHERE j.owner_id=?"""
    if study:base+=" AND j.study_id=?"
    return result(all_rows(base+" ORDER BY j.created_at DESC LIMIT 100",(owner,study) if study else (owner,)))


@router.get("/history/dynamics/{job_id}")
def frames(request:Request,job_id:str):
    from .auth import require_user
    from .db import one
    owner=require_user(request)["id"]
    job=one("""SELECT j.study_id,j.structure_id,j.result_json FROM md_nac_jobs j
               JOIN studies s ON s.id=j.study_id AND s.owner_id=j.owner_id
               WHERE j.id=? AND j.owner_id=?""",(job_id,owner))
    if not job:raise AppError("JOB_NOT_FOUND","记录不存在",404)
    def file_for(structure_id):
        if not isinstance(structure_id,str):return None
        return one("""SELECT s.id,s.accession,s.provider,f.id file_id,f.format
                 FROM structures s JOIN files f ON f.structure_id=s.id AND f.owner_id=s.owner_id
                 WHERE s.id=? AND s.owner_id=?""",(structure_id,owner))
    payload=json.loads(job["result_json"] or '{}')
    saved=payload.get('frame_structure_ids') or []
    frames=[v for sid in saved[:100] if (v:=file_for(sid))] if isinstance(saved,list) else []
    summary=payload.get("nac_summary") or {}
    values=[{key:v.get(key) for key in ("frame","distance_A","angle_deg")} for v in (summary.get("per_frame") or [])[:20000] if isinstance(v,dict)]
    return result({"frames":frames,"input":file_for(job['structure_id']),"summary":{"frame_count":summary.get("frame_count"),"samples":values}})
