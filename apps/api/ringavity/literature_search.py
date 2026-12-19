"""Shared bounded read-only retrieval. Models never receive raw paper prose or media."""
import asyncio,functools,heapq,json,math,mmap,os,re,sqlite3,threading
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler,ProxyHandler,Request,build_opener

ROOT=Path(os.environ.get('RINGAVITY_LITERATURE_ROOT',str(Path(__file__).resolve().parents[3] / 'data/literature/v1')))
SECRET=Path(os.environ.get('RINGAVITY_LITERATURE_SECRET',''))
SPACE=1024
WIDTH=SPACE//8
EMBEDDING='qwen3.7-text-embedding'
RERANK='qwen3.7-text-rerank'
LIMIT=6
BUSY=threading.BoundedSemaphore(1)
WORDS=re.compile(r'[a-zA-Z][a-zA-Z0-9-]{1,42}|[\u3400-\u9fff]{2,12}')
STOP=set('can could between using of be from in on to and the some what which how why via both evidence expression found confirm find data literature studies peer reviewed results'.split())
class NoRedirect(HTTPRedirectHandler):
 def redirect_request(self,*a,**kw):return None

def provider(route,payload):
 api_key = os.environ.get('OPENAI_API_KEY', '').strip()
 base = os.environ.get('OPENAI_BASE_URL', 'https://api.openai.com/v1').rstrip('/')
 if not api_key and SECRET and str(SECRET) and SECRET.is_file():
  cfg = json.loads(SECRET.read_text()); base = cfg.get('base_url', base).rstrip('/'); api_key = cfg.get('api_key', '')
 if not api_key: raise ValueError('embedding provider not configured')
 u = urlsplit(base)
 if u.scheme not in ('https', 'http') or not u.hostname: raise ValueError('invalid provider origin')
 headers = {'Authorization': 'Bearer ' + api_key, 'Content-Type': 'application/json'}
 op = build_opener(ProxyHandler({}), NoRedirect())
 url = base + route.replace('/compatible-mode/v1', '')
 with op.open(Request(url, data=json.dumps(payload).encode(), headers=headers), timeout=8) as f:
  return json.loads(f.read(500000))

@functools.lru_cache(maxsize=32)
def embed(query):
 raw=provider('/compatible-mode/v1/embeddings',{'model':EMBEDDING,'input':[query],'dimensions':SPACE,'encoding_format':'float'})
 if raw.get('model') not in (None,EMBEDDING):raise ValueError('wrong vector space')
 vec=raw['data'][0]['embedding']
 if len(vec)!=SPACE or any(not math.isfinite(x) for x in vec):raise ValueError('invalid embedding')
 return sum(1<<i for i,x in enumerate(vec) if x>=0)

def connect(name):
 db=sqlite3.connect((ROOT/name).as_uri()+'?mode=ro&immutable=1',uri=True)
 db.row_factory=sqlite3.Row
 return closing(db)

def expr(query,join=' OR '):
 words=list(dict.fromkeys(x.casefold() for x in WORDS.findall(query) if x.casefold() not in STOP))[:12]
 return join.join('"'+x+'"' for x in words)

def semantic(mask,db):
 with (ROOT/'text-signbits.bin').open('rb') as f,mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as mm:
  if len(mm)%WIDTH:raise ValueError('vector index size mismatch')
  best=heapq.nsmallest(1600,(((int.from_bytes(mm[i:i+WIDTH],'little')^mask).bit_count(),i//WIDTH) for i in range(0,len(mm),WIDTH)))
 docs={}
 for _,i in best:
  r=db.execute('SELECT n FROM chunks WHERE text_row=?',(i,)).fetchone()
  if r is not None:docs[r[0]]=None
  if len(docs)>=24:break
 return list(docs)

def citation(db,n):
 r=db.execute('SELECT id,title,url FROM docs WHERE n=?',(n,)).fetchone()
 if not r:return None
 u=urlsplit(r['url'])
 if u.scheme!='https' or u.hostname not in {'doi.org','pubmed.ncbi.nlm.nih.gov','pmc.ncbi.nlm.nih.gov','arxiv.org','europepmc.org'} or u.username or u.password:return None
 return {'id':r['id'],'title':r['title'],'source_url':r['url'],'source':'Literature index'}

def search(query,kind='evidence'):
 query=' '.join(query.split())[:280]
 if kind not in ('evidence','figure_references'):raise ValueError('query mode')
 if not query or not (ROOT/'literature-index.sqlite').is_file():return {'retrieval':'unavailable','evidence':[]}
 if not BUSY.acquire(blocking=False):return {'retrieval':'busy','evidence':[]}
 try:
  modes=[]
  with connect('literature-index.sqlite') as db:
   match=expr(query)
   termrows=[r[0] for r in db.execute('SELECT rowid FROM titles WHERE titles MATCH ? ORDER BY rank LIMIT 24',(match,))] if match else []
   if termrows:modes.append('title')
   graphs={};facts={}
   if match and (ROOT/'graph-index.sqlite').is_file():
    with connect('graph-index.sqlite') as graph:
     predicate='SELECT e.* FROM graph_search f JOIN evidence e ON e.id=f.rowid WHERE graph_search MATCH ? ORDER BY rank LIMIT 90'
     for r in graph.execute(predicate,(match,)):
      doc=db.execute('SELECT n FROM docs WHERE id=?',(r['doc_id'],)).fetchone()
      if not doc:continue
      n=doc[0]
      if n not in graphs and len(graphs)>=22:continue
      rows=graphs.setdefault(n,[])
      fact={k:r[k] for k in ('assertion_id','subject','relation','object','organism','tissue','polarity','evidence_type','section','span','chapter_id')}
      if len(rows)<3 and not any(x['subject']==fact['subject'] and x['relation']==fact['relation'] and x['object']==fact['object'] for x in rows):rows.append(fact)
    if graphs:modes.append('verified_span_graph')
   near=[];degraded=[]
   if SECRET.exists() and (ROOT/'text-signbits.bin').is_file():
    try:near=semantic(embed(query),db);modes.append('vector_signbit')
    except (ValueError,OSError,KeyError,IndexError):degraded.append('embedding_unavailable')
   else:degraded.append('embedding_not_configured')
   scores={}
   for ids,weight in ((list(graphs),1.45),(termrows,1.0),(near,0.85)):
    for i,n in enumerate(ids):scores[n]=scores.get(n,0)+weight/(6+i)
   candidates=[]
   for n in sorted(scores,key=scores.get,reverse=True)[:30]:
    base=citation(db,n)
    if not base:continue
    if kind=='evidence':
     base['assertions']=graphs.get(n,[]);base['evidence_level']='extracted_assertion' if base['assertions'] else 'bibliographic_match'
    else:
     figures=[{'label':f[0],'source_url':f[1]} for f in db.execute('SELECT label,url FROM figures WHERE n=? ORDER BY length(label),label LIMIT 8',(n,))]
     if not figures:continue
     base['figures']=figures;base['evidence_level']='article_figure_locator'
    candidates.append(base)
   # A third party receives only the query and public bibliographic titles.
   # Favor traceable assertions over purely semantic results. Keep both modes.
   if SECRET.exists() and len(candidates)>2:
    try:
     result=provider('/compatible-api/v1/reranks',{'model':RERANK,'query':query,'documents':[d['title'] for d in candidates[:18]],'top_n':min(10,len(candidates)),'return_documents':False})
     ids=[v['index'] for v in result['results']]
     if len(set(ids))!=len(ids) or not all(isinstance(i,int) and 0<=i<min(18,len(candidates)) for i in ids):raise ValueError('bad rank')
     order=[candidates[i] for i in ids]+[base for i,base in enumerate(candidates) if i not in ids]
     candidates=order;modes.append('qwen_title_rerank')
    except (ValueError,OSError,KeyError,IndexError):degraded.append('rerank_unavailable')
   if kind=='evidence' and all(not c['assertions'] for c in candidates[:LIMIT]):
    first=next((c for c in candidates if c['assertions']),None)
    if first:candidates=[first]+[c for c in candidates if c!=first]
   return {'retrieval':'shared_literature_v1','modes':modes,'degraded':degraded,'evidence':candidates[:LIMIT],
    'media_policy':'figure_label_and_original_article_only','source_version':'full-20261129 + vectors-20261130'}
 finally:BUSY.release()

async def lookup(query,kind='evidence'):
 try:return await asyncio.wait_for(asyncio.to_thread(search,query,kind),timeout=16)
 except (OSError,sqlite3.Error,asyncio.TimeoutError):return {'retrieval':'unavailable','evidence':[]}
