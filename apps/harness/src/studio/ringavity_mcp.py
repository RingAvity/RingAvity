"""RingAvity public metadata MCP. Python 3.10+, stdio, no tokens or private project access."""
import json
import sys
import urllib.parse
import urllib.request

TOOLS = {
    "ringavity_catalog": "Search public compound and enzyme metadata. No sequences.",
    "ringavity_papers": "Look up public publication titles, identifiers and links via Europe PMC.",
}


def lookup(name, q):
    if name not in TOOLS or not isinstance(q, str) or not 2 <= len(q.strip()) <= 128:
        raise ValueError()
    is_paper = name == "ringavity_papers"
    if is_paper:
        url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + urllib.parse.urlencode(
            dict(query=q, format="json", pageSize=6))
    else:
        url = "https://ringavity.org/api/v1/public/search?" + urllib.parse.urlencode(dict(q=q))
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(url, headers={"User-Agent":"RingAvity-MCP/1.0 (+https://ringavity.org/)", "Accept":"application/json"})
    with client.open(request, timeout=24) as r:
        data = json.loads(r.read(2000000))
    if is_paper:
        return [{k:v for k,v in row.items() if k in {"title","journalTitle","doi","pubYear","source","id","pmid"}}
                for row in data["resultList"]["result"]]
    return {kind:[{k:v for k,v in row.items() if k in {"id","name","organism","accession","source_url"}}
                  for row in data["data"][kind][:8]] for kind in ("compounds","enzymes")}


def call(method, params):
    if method == "initialize":
        protocol = params.get("protocolVersion")
        if protocol not in ("2024-11-05","2025-03-26","2025-06-18","2025-11-25"):
            protocol = "2025-06-18"
        return {"protocolVersion":protocol,"capabilities":{"tools":{}},
                "serverInfo":{"name":"ringavity-public","version":"1.0.0"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools":[dict(name=k,description=v,inputSchema={"type":"object","properties":{
                "query":{"type":"string","minLength":2,"maxLength":128}},"required":["query"],
                "additionalProperties":False}) for k,v in TOOLS.items()]}
    if method == "tools/call":
        try:
            values = lookup(params["name"],params["arguments"]["query"])
            return {"content":[{"type":"text","text":json.dumps(values,ensure_ascii=False)}]}
        except Exception:
            return {"isError":True,"content":[{"type":"text","text":"Check query and network. No data returned."}]}
    raise KeyError()


if __name__ == "__main__":
    for raw in sys.stdin.buffer:
        msg = {"jsonrpc":"2.0","id":None}
        try:
            request = json.loads(raw)
            if "id" not in request:
                continue
            msg["id"] = request["id"]
            msg["result"] = call(request["method"],request.get("params",{}))
        except KeyError:
            msg["error"] = {"code":-32601,"message":"Method not found"}
        except Exception:
            msg["error"] = {"code":-32600,"message":"Invalid request"}
        print(json.dumps(msg),flush=True)
