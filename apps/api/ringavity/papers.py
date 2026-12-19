"""Bibliographic metadata only. Public papers use the same IDs in chat and in the canvas."""
import asyncio
import re
import time
from collections import OrderedDict
import httpx

CACHE = OrderedDict()
_gate = asyncio.Lock()
_last = 0.0


async def ncbi(client, action, **args):
    global _last
    async with _gate:
        await asyncio.sleep(max(0, _last + .38 - time.monotonic()))
        _last = time.monotonic()
        r = await client.get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/" + action + ".fcgi",
            params=dict(db="pubmed", retmode="json", tool="ringavity", email="contact@ringavity.org", **args))
        r.raise_for_status()
        data = r.json()
        if data.get("error"):
            raise ValueError("NCBI error")
        return data


async def pubmed(client, q):
    data = await ncbi(client, "esearch", term=q, retmax=6, sort="relevance")
    ids = [s for s in data["esearchresult"]["idlist"] if s.isdigit()]
    if not ids:
        return []
    rows = (await ncbi(client, "esummary", id=",".join(ids)))["result"]
    return [dict(title=rows[i]["title"], journal=rows[i].get("source", ""),
                 year=rows[i].get("pubdate", "")[:4], pmid=i, source="PubMed",
                 doi=next((v["value"] for v in rows[i].get("articleids",[]) if v["idtype"]=="doi"), ""),
                 preprint="Preprint" in rows[i].get("pubtype", [])) for i in ids if i in rows and rows[i].get("title")]


async def europe(client, q):
    r = await client.get("https://www.ebi.ac.uk/europepmc/webservices/rest/search",
        params={"query":q, "format":"json", "pageSize":8, "resultType":"lite"})
    r.raise_for_status()
    return [dict(title=x["title"], journal=x.get("journalTitle",""), year=x.get("pubYear",""),
        pmid=x.get("pmid",""), doi=x.get("doi",""), source="Europe PMC", preprint=x.get("source")=="PPR",
        epmc=str(x["source"])+"/"+str(x["id"])) for x in r.json()["resultList"]["result"] if x.get("title")]


def merge(batches):
    rows, by_id = [], {}
    for batch in batches:
        for item in batch:
            doi = (item["doi"] or "").strip().lower()
            if not re.fullmatch(r"10\.\d{4,9}/\S+", doi):
                doi = ""
            pmid = str(item["pmid"] or "")
            if not pmid.isdigit():
                pmid = ""
            epmc = item.get("epmc","")
            ids = [s for s in (pmid and "PMID:"+pmid, doi and "DOI:"+doi,
                   "EPMC:"+epmc if re.fullmatch(r"[A-Z]+/[\w.-]+",epmc) else "") if s]
            if not ids:
                continue
            existing = next((by_id[i] for i in ids if i in by_id), None)
            if existing:
                if item["source"] not in existing["providers"]:
                    existing["providers"].append(item["source"])
                existing["preprint"] |= item["preprint"]
                if doi and not existing["doi"]:
                    existing["doi"] = doi
                for key in ids:
                    by_id[key] = existing
                continue
            url = ("https://pubmed.ncbi.nlm.nih.gov/"+pmid+"/" if pmid else
                   "https://doi.org/"+doi if doi else "https://europepmc.org/article/"+epmc)
            row = dict(id=ids[0], title=item["title"][:450], year=item["year"], journal=item["journal"],
                       pmid=pmid, doi=doi, url=url, preprint=item["preprint"], providers=[item["source"]])
            rows.append(row)
            for key in ids:
                by_id[key] = row
    return rows[:10]


async def search(q):
    entry = CACHE.get(q)
    if entry and time.monotonic() < entry[0]:
        return entry[1]
    async with httpx.AsyncClient(timeout=7, trust_env=False) as client:
        batches = await asyncio.gather(pubmed(client, q), europe(client, q), return_exceptions=True)
    missing = [name for name, v in zip(["PubMed","Europe PMC"], batches) if isinstance(v,Exception)]
    if len(missing)==2:
        raise ValueError("Unavailable")
    result = {"items":merge([v for v in batches if isinstance(v,list)]), "unavailable":missing}
    CACHE[q] = (time.monotonic() + (60 if missing else 900), result)
    if len(CACHE)>128:
        CACHE.popitem(last=False)
    return result
