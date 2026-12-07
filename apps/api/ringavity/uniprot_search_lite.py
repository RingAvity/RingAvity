"""Bounded read-only EC/keyword queries over the compact search snapshot.

Only implemented syntax is handled locally. Unknown fields/NOT/phrase queries
return None for official fallback; local matches always resolve real base rows.
"""
import contextlib,hashlib,json,os,re,sqlite3,threading,time
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
ROOT=Path(os.getenv('UNIPROT_SEARCH_ROOT',str(Path(__file__).resolve().parents[3] / 'data/indexes/uniprot/search-lite-v1')))
KINDS=('swissprot','trembl-plants-hosts')
class SearchIndexError(RuntimeError):pass

def parse_query(query):
    query=str(query).strip()
    if not query or len(query)>500 or re.search(r'\bNOT\b',query):return None
    ecs=re.findall(r'\bec:([0-9]+(?:\.(?:[0-9]+|-)){3})\b',query,re.I)
    remaining=re.sub(r'\bec:([0-9]+(?:\.(?:[0-9]+|-)){3})\b',' ',query,flags=re.I)
    tax=re.findall(r'\b(?:taxonomy_id|organism_id):(\d+)\b',remaining,re.I)
    if len(set(tax))>1:return None
    remaining=re.sub(r'\b(?:taxonomy_id|organism_id):\d+\b',' ',remaining,flags=re.I)
    organisms=re.findall(r'\borganism_name:"([^"]{1,160})"',remaining,re.I)
    if len(organisms)>1 or (tax and organisms):return None
    remaining=re.sub(r'\borganism_name:"[^"]*"',' ',remaining,flags=re.I)
    reviewed=re.findall(r'\breviewed:(true|false)\b',remaining,re.I)
    if len(set(v.lower() for v in reviewed))>1:return None
    remaining=re.sub(r'\breviewed:(true|false)\b',' ',remaining,flags=re.I)
    if ':' in remaining or '"' in remaining:return None
    # EC combinations must be explicit OR; don't reinterpret AND as union.
    if len(ecs)>1 and not re.search(r'\bec:[^ ]+\s+OR\s+ec:',query):return None
    words=re.sub(r'[()]',' ',remaining)
    words=re.sub(r'\bAND\b',' ',words)
    if ecs:words=re.sub(r'\bOR\b',' ',words)
    tokens=re.findall(r'[^\W_]+\*?|\bOR\b',words,flags=re.UNICODE)
    if len(tokens)>10:return None
    pieces=[];join=' AND '
    for token in tokens:
        if token=='OR':
            if not pieces:return None
            join=' OR ';continue
        prefix=token.endswith('*');value=token[:-1] if prefix else token
        term='"'+value.replace('"','""')+'"'+('*' if prefix else '')
        pieces.append(('' if not pieces else join)+term);join=' AND '
    expression=''.join(pieces)
    if not ecs and not expression:return None
    return {'ecs':ecs,'taxon':int(tax[0]) if tax else None,'organism':organisms[0].strip() if organisms else None,
      'reviewed':reviewed[0].lower()=='true' if reviewed else None,'match':expression}

def search_ids(connection,parsed,size=15):
    size=max(1,min(int(size),50));where=[];args=[]
    tax_clause='';tax_args=[]
    if parsed['taxon']==33090:
        tax_clause=' IN (SELECT taxon_id FROM taxa WHERE plant=1)'
    elif parsed['taxon'] is not None:
        if not connection.execute('SELECT 1 FROM taxa WHERE taxon_id=?',(parsed['taxon'],)).fetchone():return None
        tax_clause='=?';tax_args=[parsed['taxon']]
    elif parsed['organism']:
        taxa=[r[0] for r in connection.execute('SELECT taxon_id FROM taxa WHERE scientific_name=? COLLATE NOCASE OR organism=? COLLATE NOCASE',(parsed['organism'],parsed['organism']))]
        if not taxa:return None
        tax_clause=' IN ('+','.join('?' for _ in taxa)+')';tax_args=taxa
    ec_query=''
    if parsed['ecs']:
        choices=[]
        for value in parsed['ecs']:
            if '-' in value:
                prefix=value.split('-',1)[0].rstrip('.')+'.*';choices.append('ec GLOB ?');args.append(prefix)
            else:choices.append('ec=?');args.append(value)
        ec_query='SELECT row_id FROM ec_members WHERE ('+' OR '.join(choices)+')'
        if tax_clause:ec_query+=' AND taxon_id'+tax_clause;args+=tax_args
    if parsed['match']:
        sql='SELECT rowid FROM keyword_index WHERE keyword_index MATCH ?'
        query_args=[parsed['match']]
        if ec_query:sql+=' AND rowid IN ('+ec_query+')';query_args+=args
        elif tax_clause:
            # Organism IDs are indexed as search terms too, so keyword+species
            # stays an inverted-index intersection, not a 18M-row table scan.
            if parsed['taxon']==33090:query_args[0]='('+parsed['match']+') AND "cladeviridiplantae"'
            else:
                taxa=tax_args if parsed['organism'] else [parsed['taxon']]
                terms=' OR '.join('"tx'+str(v)+'"' for v in taxa)
                query_args[0]='('+parsed['match']+') AND ('+terms+')'
    else:sql='SELECT DISTINCT row_id FROM ('+ec_query+')';query_args=args
    if parsed['reviewed'] is not None:
        if parsed['match']:sql+=' AND rowid % 2=?'
        else:sql='SELECT row_id FROM ('+sql+') WHERE row_id % 2=?'
        query_args.append(0 if parsed['reviewed'] else 1)
    sql+=' LIMIT ?';query_args.append(max(size*4,40))
    started=time.monotonic();connection.set_progress_handler(lambda:int(time.monotonic()-started>3),10000)
    try:rows=[r[0] for r in connection.execute(sql,query_args)]
    except sqlite3.OperationalError as exc:raise SearchIndexError('LOCAL_SEARCH_LIMIT_OR_QUERY_INVALID') from exc
    finally:connection.set_progress_handler(None,0)
    # Prefer curated Swiss-Prot; preserve encoded source identity for retrieval.
    rows.sort(key=lambda v:(v%2,v))
    return rows[:size]

_valid=None;_guard=threading.Lock()
def available():
    global _valid
    if os.getenv('UNIPROT_SEARCH_ENABLED','0')!='1':return False
    with _guard:
        if _valid is None:
            try:
                proof=json.loads((ROOT/'enabled.json').read_text())
                if not proof.get('enabled') or proof.get('records')!=18063619:raise SearchIndexError('SEARCH_NOT_VERIFIED')
                # The installer verified the full hash and immutable base hashes.
                # Runtime checks the immutable artifact identity, not 2GB per request.
                info=(ROOT/'search.sqlite').stat()
                if info.st_size!=proof['bytes']:raise SearchIndexError('SEARCH_INDEX_SIZE_CHANGED')
                _valid=True
            except SearchIndexError:raise
            except Exception as exc:raise SearchIndexError('SEARCH_INDEX_UNAVAILABLE') from exc
    return True
def _lookup(url,store):
    u=urlsplit(url)
    if u.scheme!='https' or u.hostname!='rest.uniprot.org' or u.path!='/uniprotkb/search':return None
    args=parse_qs(u.query)
    if args.get('format',['json'])[0]!='json' or not available():return None
    parsed=parse_query(args.get('query',[''])[0])
    if parsed is None:return None
    try:size=max(1,min(int(args.get('size',['15'])[0]),50))
    except ValueError:return None
    with contextlib.closing(sqlite3.connect((ROOT/'search.sqlite').as_uri()+'?mode=ro&immutable=1',uri=True,timeout=5)) as c:
        c.execute('PRAGMA query_only=ON');c.execute('PRAGMA cache_size=-8192')
        ids=search_ids(c,parsed,size)
    if not ids:return None
    results=[];seen=set()
    for encoded in ids:
        kind=KINDS[encoded%2];rowid=encoded//2
        with contextlib.closing(store.db(kind)) as base:
            row=base.execute('SELECT accession FROM entries WHERE rowid=?',(rowid,)).fetchone()
        if row is None:raise SearchIndexError('SEARCH_BASE_ROWID_MISMATCH')
        if row[0] in seen:continue
        value=store.protein(row[0])
        if value is None:raise SearchIndexError('SEARCH_BASE_ACCESSION_MISMATCH')
        seen.add(row[0]);results.append(value)
        if len(results)>=size:break
    return {'results':results,'_ringavity_source':{'mode':'essd_search_oss','snapshot':'local-snapshot-20261104',
      'scope':'all Swiss-Prot; TrEMBL Viridiplantae and selected production hosts','match_count_returned':len(results),
      'keyword_mode':'compact_terms','global_uniprot_total_not_claimed':True}}

_SEARCH_SLOT=threading.BoundedSemaphore(1)
def lookup(url,store):
    if os.getenv('UNIPROT_SEARCH_ENABLED','0')!='1':return None
    if not _SEARCH_SLOT.acquire(timeout=3):raise SearchIndexError('LOCAL_SEARCH_BUSY')
    try:return _lookup(url,store)
    finally:_SEARCH_SLOT.release()
