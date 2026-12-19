"""RingAvity public scientific MCP server (v1.1).
Python 3.10+ stdlib only, stdio JSON-RPC, zero API keys, zero private project access.
Exposes:
- ringavity_catalog: Search curated plant aromatic compounds and enzymes.
- ringavity_papers: Parallel public literature search across RingAvity 59k corpus, OpenAlex, and Europe PMC / PubMed.
- ringavity_pathway: Look up ordered BioCyc/PlantCyc plant biosynthetic routes and terminal enzymes.
- ringavity_structure: Fetch 3D mmCIF metadata (Boltz-2 holo / AlphaFold DB) and detect conserved catalytic motifs.
"""
import base64
import gzip
import json
import re
import sys
import urllib.parse
import urllib.request

RINGAVITY_API = "https://ringavity.org"
UA = "RingAvity-MCP/1.1 (+https://ringavity.org/)"

TOOLS = {
    "ringavity_catalog": "Search public plant aromatic compound and enzyme metadata (no private data).",
    "ringavity_papers": "Search RingAvity's 59,772-paper curated corpus, OpenAlex, and Europe PMC / PubMed for verified papers and DOI/PMID links.",
    "ringavity_pathway": "Look up ordered BioCyc/PlantCyc plant biosynthesis routes, EC numbers, and terminal enzymes for a compound.",
    "ringavity_structure": "Fetch public 3D structure metadata (Boltz-2 holo / AlphaFold DB) for an enzyme accession and inspect conserved catalytic motifs.",
}

AA3 = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
    "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
    "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
    "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
}


def _fetch_json(url, timeout=20):
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with client.open(req, timeout=timeout) as r:
        return json.loads(r.read(3_000_000).decode("utf-8", "ignore"))


def _summarize_cif_motifs(cif_text):
    cols, ca_rows = [], []
    for line in cif_text.splitlines():
        if line.startswith("_atom_site."):
            cols.append(line.strip().split(".")[1])
        elif line.startswith("ENDMDL"):
            break
        elif line.startswith("ATOM ") and cols:
            parts = line.split()
            if len(parts) < len(cols):
                continue
            try:
                if parts[cols.index("label_atom_id")] != "CA":
                    continue
                seq_i = cols.index("auth_seq_id") if "auth_seq_id" in cols else cols.index("label_seq_id")
                ch_i = cols.index("auth_asym_id") if "auth_asym_id" in cols else cols.index("label_asym_id")
                ca_rows.append((int(parts[seq_i]), AA3.get(parts[cols.index("label_comp_id")].upper(), "X"), parts[ch_i]))
            except (ValueError, IndexError):
                continue
    if not ca_rows:
        return {}
    ch0 = ca_rows[0][2]
    primary = sorted((r for r in ca_rows if r[2] == ch0), key=lambda x: x[0])
    seq = "".join(r[1] for r in primary)
    motifs = []
    if len(primary) >= 450:
        m = re.search(r"[TVILMA]ASG[DN]L", seq)
        if m:
            motifs.append({"motif": "MIO", "residues": [f"{primary[m.start()+o][1]}{primary[m.start()+o][0]}" for o in (1, 2, 3)]})
    if not motifs and 360 <= len(primary) <= 560:
        hits = [m for m in re.finditer(r"H[A-Z]{3}D", seq) if 110 <= m.start() <= 240]
        if hits:
            b = min(hits, key=lambda m: abs(primary[m.start()][0] - 160))
            motifs.append({"motif": "HXXXD", "residues": [f"H{primary[b.start()][0]}", f"D{primary[b.start()+4][0]}"]})
            g = re.search(r"[DEN][FWY]G[WFYLMV][GASTN]", seq[300:])
            if g:
                motifs.append({"motif": g.group(0), "residues": [f"{primary[300+g.start()+3][1]}{primary[300+g.start()+3][0]}"]})
    return {"chain": ch0, "length": len(primary), "conserved_motifs": motifs}


def lookup(name, q):
    if name not in TOOLS or not isinstance(q, str) or not 2 <= len(q.strip()) <= 160:
        raise ValueError("invalid arguments")
    q = q.strip()
    if name == "ringavity_catalog":
        url = f"{RINGAVITY_API}/api/v1/public/search?" + urllib.parse.urlencode({"q": q})
        data = _fetch_json(url, timeout=20)
        return {
            kind: [
                {k: v for k, v in row.items() if k in {"id", "name", "organism", "accession", "ec", "source_url"}}
                for row in (data.get("data") or {}).get(kind, [])[:8]
            ]
            for kind in ("compounds", "enzymes")
        }

    if name == "ringavity_pathway":
        if re.match(r"^(?:biocyc:|PWY)", q, re.I):
            data = _fetch_json(f"{RINGAVITY_API}/api/v1/workspace/route?" + urllib.parse.urlencode({"q": q}), timeout=22)
            return data.get("data") or {}
        srch = _fetch_json(f"{RINGAVITY_API}/api/v1/public/search?" + urllib.parse.urlencode({"q": q}), timeout=18)
        comps = (srch.get("data") or {}).get("compounds") or []
        if not comps:
            return {"query": q, "routes": []}
        cid = comps[0].get("id")
        pw = _fetch_json(f"{RINGAVITY_API}/api/v1/public/pathways?" + urllib.parse.urlencode({"compound_id": cid}), timeout=18)
        routes = (pw.get("data") or {}).get("routes") or []
        selected = None
        if routes and routes[0].get("id"):
            try:
                rt = _fetch_json(f"{RINGAVITY_API}/api/v1/workspace/route?" + urllib.parse.urlencode({"q": routes[0]["id"]}), timeout=22)
                selected = rt.get("data")
            except Exception:
                pass
        return {"compound": comps[0], "routes": routes[:8], "selected_route": selected}

    if name == "ringavity_structure":
        url = f"{RINGAVITY_API}/api/v1/workspace/alpha?" + urllib.parse.urlencode({"q": q})
        data = (_fetch_json(url, timeout=24) or {}).get("data") or {}
        out = {k: data.get(k) for k in ("model", "origin", "accession", "url") if data.get(k)}
        if data.get("gzip"):
            cif = gzip.decompress(base64.b64decode(data["gzip"])).decode("utf-8", "ignore")
            out.update(_summarize_cif_motifs(cif))
        return out

    # ringavity_papers: combine RingAvity curated corpus + OpenAlex + Europe PMC (deduplicated)
    seen, results = set(), []

    def add(row):
        title = (row.get("title") or "").strip()
        if not title:
            return
        doi = (row.get("doi") or "").lower().replace("https://doi.org/", "").replace("http://doi.org/", "").strip()
        key = doi or re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", title.lower())[:64]
        if not key or key in seen:
            return
        seen.add(key)
        results.append(row)

    try:
        rc = _fetch_json(f"{RINGAVITY_API}/api/v1/workspace/papers?" + urllib.parse.urlencode({"q": q, "expand": "true"}), timeout=18)
        for r in ((rc.get("data") or {}).get("items") or [])[:6]:
            add({"title": r.get("title"), "year": r.get("year"), "journal": r.get("journal"), "doi": r.get("doi"), "url": r.get("url"), "source": "RingAvity"})
    except Exception:
        pass
    try:
        oa = _fetch_json(
            "https://api.openalex.org/works?" + urllib.parse.urlencode({"search": q, "per-page": 6}),
            timeout=15,
        )
        for w in oa.get("results") or []:
            if w.get("type") in ("peer-review", "paratext", "erratum"):
                continue
            doi = (w.get("doi") or "").replace("https://doi.org/", "") or None
            add({
                "title": w.get("title"),
                "year": w.get("publication_year"),
                "journal": ((w.get("primary_location") or {}).get("source") or {}).get("display_name"),
                "doi": doi,
                "url": w.get("doi") or ((w.get("primary_location") or {}).get("landing_page_url")),
                "source": "OpenAlex",
            })
    except Exception:
        pass
    try:
        ep = _fetch_json(
            "https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + urllib.parse.urlencode({"query": q, "format": "json", "pageSize": 6}),
            timeout=15,
        )
        for r in ((ep.get("resultList") or {}).get("result") or []):
            url = f"https://pubmed.ncbi.nlm.nih.gov/{r['pmid']}/" if r.get("pmid") else (f"https://doi.org/{r['doi']}" if r.get("doi") else None)
            add({"title": r.get("title"), "year": r.get("pubYear"), "journal": r.get("journalTitle"), "doi": r.get("doi"), "pmid": r.get("pmid"), "url": url, "source": "EuropePMC"})
    except Exception:
        pass
    return results[:12]


def call(method, params):
    if method == "initialize":
        protocol = params.get("protocolVersion")
        if protocol not in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"):
            protocol = "2025-06-18"
        return {
            "protocolVersion": protocol,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "ringavity-public", "version": "1.1.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {
            "tools": [
                {
                    "name": k,
                    "description": v,
                    "inputSchema": {
                        "type": "object",
                        "properties": {"query": {"type": "string", "minLength": 2, "maxLength": 160}},
                        "required": ["query"],
                        "additionalProperties": False,
                    },
                }
                for k, v in TOOLS.items()
            ]
        }
    if method == "tools/call":
        try:
            values = lookup(params["name"], params["arguments"]["query"])
            return {"content": [{"type": "text", "text": json.dumps(values, ensure_ascii=False)}]}
        except Exception:
            return {"isError": True, "content": [{"type": "text", "text": "Check query and network. No data returned."}]}
    raise KeyError(method)


if __name__ == "__main__":
    for raw in sys.stdin.buffer:
        msg = {"jsonrpc": "2.0", "id": None}
        try:
            request = json.loads(raw)
            if "id" not in request:
                continue
            msg["id"] = request["id"]
            msg["result"] = call(request["method"], request.get("params", {}))
        except KeyError:
            msg["error"] = {"code": -32601, "message": "Method not found"}
        except Exception:
            msg["error"] = {"code": -32600, "message": "Invalid request"}
        print(json.dumps(msg, ensure_ascii=False), flush=True)
