"""Read only public catalog data. No access to user studies, files, tasks or credentials."""
import base64
import gzip
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import unquote, urlsplit

def indexed_papers(q):
    from ringavity import literature_search as index
    key = "literature-index.sqlite"
    term = q.strip()
    words = index.expr(term, " AND ")
    with index.connect(key) as db:
        ranked = {}
        def hit(n, source):
            ranked.setdefault(n, set()).add(source)
        identifier = term.removeprefix("https://doi.org/").removeprefix("doi:").strip()
        if identifier.lower().startswith("10.") or re.fullmatch(r"(?:PMID:)?\d{5,10}",identifier,re.I):
            value = identifier.split(":")[-1] if not identifier.startswith("10.") else identifier
            for row in db.execute("SELECT n FROM docs WHERE lower(rtrim(url,'/')) IN (?,?)",
                  ('https://doi.org/'+value.lower(),'https://pubmed.ncbi.nlm.nih.gov/'+value)):
                hit(row[0],"id")
        elif words:
            for row in db.execute("SELECT rowid FROM titles WHERE titles MATCH ? ORDER BY rank LIMIT 20",(words,)):
                hit(row[0],"title")
            if (index.ROOT/"graph-index.sqlite").is_file():
                with index.connect("graph-index.sqlite") as graph:
                    matches=graph.execute("SELECT e.doc_id FROM graph_search f JOIN evidence e ON e.id=f.rowid WHERE graph_search MATCH ? ORDER BY rank LIMIT 70",(words,))
                    for row in matches:
                        doc=db.execute("SELECT n FROM docs WHERE id=?",(row[0],)).fetchone()
                        if doc:hit(doc[0],"graph")
        rows=[]
        for n in sorted(ranked,key=lambda n:-len(ranked[n])):
            ref=index.citation(db,n)
            if not ref or not ref.get("title"):continue
            link=ref["source_url"]
            parts=urlsplit(link)
            doi=unquote(parts.path[1:]).lower() if parts.hostname=="doi.org" else ""
            pmid=parts.path.strip("/") if parts.hostname=="pubmed.ncbi.nlm.nih.gov" else ""
            figures=[x[0] for x in db.execute("SELECT label FROM figures WHERE n=? AND url=? ORDER BY length(label), label LIMIT 8",(n,link))]
            rows.append(dict(id="DOI:"+doi if doi else "PMID:"+pmid if pmid else ref["id"],
                title=ref["title"][:450],url=link,providers=["RingAvity"],doi=doi,pmid=pmid,
                preprint=parts.hostname=="arxiv.org",figures=figures,matched=sorted(ranked[n])))
            if len(rows)==10:break
        return {"items":rows, "index":"shared_literature_v1"}

def pathway(q, path):
    with closing(sqlite3.connect(Path(path).as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        route=db.execute("SELECT id,title,source,source_url FROM pathways WHERE id=?",(q,)).fetchone()
        if not route:return None
        steps=[]
        count=db.execute("SELECT count(*) FROM pathway_steps WHERE pathway_id=?",(q,)).fetchone()[0]
        for r in db.execute("""SELECT r.id,r.equation,r.ec,r.source_url FROM pathway_steps p JOIN reactions r
                ON p.reaction_id=r.id WHERE p.pathway_id=? ORDER BY p.ordinal,r.id LIMIT 12""",(q,)):
            step={"reaction_id":r["id"],"equation":r["equation"],"ec":r["ec"] or "",
                  "source_url":r["source_url"],"substrates":[],"products":[],"cofactors":[]}
            for part in db.execute("""SELECT c.id,c.name,c.formula,c.smiles,c.source_url,p.side,p.is_currency
                   FROM reaction_participants p JOIN compounds c ON p.compound_id=c.id
                   WHERE p.reaction_id=? ORDER BY c.id LIMIT 60""",(r["id"],)):
                if part["is_currency"]:
                    step["cofactors"].append(part["name"])
                elif part["side"] in ("substrate","product"):
                    step[part["side"]+"s"].append({k:part[k] for k in ("id","name","formula","smiles","source_url")})
            steps.append(step)
        return {**dict(route),"steps":steps,"count":count}

def alpha(q):
    from ringavity import alphafold_offline
    if not re.fullmatch(r"[A-Z0-9]{6,10}(?:-\d+)?",q):
        return None
    reader=alphafold_offline.reader()
    if not reader:raise RuntimeError("index unavailable")
    rows=reader.models(q)
    if not rows:return None
    accession,fragment,version=rows[0]
    data=reader.coordinates(accession,fragment,version)
    if not data:raise RuntimeError("missing coordinates")
    return {"model":f"AF-{accession}-F{fragment}", "version":version,"origin":"ESSD + OSS",
            "url":"https://alphafold.ebi.ac.uk/entry/"+accession,
            "gzip":base64.b64encode(gzip.compress(data,compresslevel=1)).decode()}

def public_query(mode, query, database):
    if mode=="papers":return indexed_papers(query)
    if mode=="route":return pathway(query,database)
    if mode=="alpha":return alpha(query)
    raise ValueError("unknown public query")
