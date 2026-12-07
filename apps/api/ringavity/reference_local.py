"""Small, read-only ESSD references shared by both workbenches.

No SQLite connection is opened on OSS. M-CSA uses its accession index; Plant
Ontology fits in a bounded memory cache. PDB sequences are streamed only for
explicit UniProt cross-references, never used to infer enzyme function by name.
"""
from contextlib import closing
from functools import lru_cache
import hashlib,json,os,re,sqlite3,time
from pathlib import Path

class ReferenceError(RuntimeError):pass

def root():return Path(os.getenv('REFERENCE_DATA_ROOT',str(Path(__file__).resolve().parents[3] / 'data/reference')))

def latest(group, filename):
    base=root()/group
    matches=sorted(base.glob('*/'+filename)) if base.is_dir() else []
    if not matches:return None
    path=matches[-1]
    if path.is_symlink() or not path.resolve().is_relative_to(root().resolve()):raise ReferenceError('REFERENCE_PATH_INVALID')
    return path

def mcsa_entries(accession):
    if not re.fullmatch(r'[A-Z0-9]{6,10}(?:-\d+)?',accession):return []
    path=latest('mcsa','accessions.sqlite')
    if not path:return None
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
            db.execute('PRAGMA query_only=ON')
            rows=db.execute('SELECT e.payload_json FROM accessions a JOIN entries e ON e.id=a.entry_id WHERE a.accession=? ORDER BY e.id LIMIT 20',(accession,)).fetchall()
        if sum(len(row[0]) for row in rows)>4_000_000:raise ReferenceError('REFERENCE_RESPONSE_BOUND')
        return [json.loads(row[0]) for row in rows]
    except (sqlite3.Error,ValueError,OSError) as exc:raise ReferenceError('MCSA_LOCAL_UNAVAILABLE') from exc

def catalytic_sites(accession,sequence):
    """Same accession AND matching WT residue; no homolog numbering transfer."""
    entries=mcsa_entries(accession)
    if entries is None:return {'status':'not_installed','sites':[]}
    import gemmi
    sites=[]
    for entry in entries:
        positions=set()
        for residue in entry.get('residues',[]):
            for mapped in residue.get('residue_sequences',[]):
                position=mapped.get('resid');code=str(mapped.get('code','')).upper()
                aa=gemmi.find_tabulated_residue(code).one_letter_code.upper() if len(code)==3 else code
                if mapped.get('uniprot_id')==accession and type(position) is int and 1<=position<=len(sequence) and aa==sequence[position-1]:positions.add(position)
        if positions:
            sites.append({'id':'mcsa:'+str(entry['mcsa_id'])+':'+accession,'entry_id':entry['mcsa_id'],'accession':accession,'positions':sorted(positions),'title':entry.get('enzyme_name',accession),'source':'M-CSA ESSD','source_url':'https://www.ebi.ac.uk/thornton-srv/m-csa/entry/'+str(entry['mcsa_id'])+'/','evidence_level':'curated_same_accession_wt_validated'})
    return {'status':'local_exact_accession' if sites else 'no_verified_residue','sites':sites}

@lru_cache(maxsize=2)
def _ontology(path,mtime):
    file=Path(path)
    if file.stat().st_size>3_000_000:raise ReferenceError('ONTOLOGY_BOUND')
    result=[]
    for block in file.read_text(encoding='utf-8').split('[Term]')[1:]:
        if '\nis_obsolete: true' in block:continue
        term={};synonyms=[]
        for line in block.splitlines():
            if line.startswith('id: PO:'):term['id']=line[4:].strip()
            if line.startswith('name: '):term['name']=line[6:].strip()
            if line.startswith('synonym: '):
                match=re.match(r'synonym: "(.*?)" (EXACT|RELATED|BROAD|NARROW)',line)
                if match and match[2]=='EXACT':synonyms.append(match[1])
        if term.get('id') and term.get('name'):result.append({**term,'synonyms':synonyms,'source':'Plant Ontology ESSD'})
    return result

def plant_terms(query,limit=12):
    path=latest('plant-ontology','po.obo')
    if not path:return {'status':'not_installed','terms':[]}
    q=str(query).strip().casefold()
    if not q or len(q)>150:return {'status':'query_required','terms':[]}
    # These are search translations, not inferred tissue-expression evidence.
    q={'叶':'leaf','叶片':'leaf','根':'root','茎':'stem','花':'flower','种子':'seed','果实':'fruit'}.get(q,q)
    try:terms=_ontology(str(path),path.stat().st_mtime_ns)
    except (OSError,UnicodeError) as exc:raise ReferenceError('ONTOLOGY_LOCAL_UNAVAILABLE') from exc
    ranked=[]
    for term in terms:
        names=[term['id'].casefold(),term['name'].casefold(),*[s.casefold() for s in term['synonyms']]]
        if any(q in value for value in names):ranked.append((0 if q in names else 1,term['name'],term))
    ranked.sort(key=lambda r:(r[0],r[1]))
    return {'status':'available','terms':[r[2] for r in ranked[:max(1,min(limit,20))]],'data_version':path.parent.name}

@lru_cache(maxsize=64)
def _pdb_chains(path,mtime,identifiers):
    wanted=set(identifiers);result=[];header=None;parts=[];started=time.monotonic()
    def collect():
        if not header:return
        match=re.match(r'>([0-9][A-Za-z0-9]{3})_(\S+)\s+mol:protein\s',header)
        if not match or match[1].upper() not in wanted:return
        sequence=''.join(parts).upper()
        result.append({'pdb_id':match[1].upper(),'chain_id':match[2],'sequence':sequence,'length':len(sequence),'sha256':hashlib.sha256(sequence.encode()).hexdigest(),'source':'PDB SEQRES ESSD'})
    try:
        with open(path,encoding='ascii',errors='replace') as stream:
            for number,line in enumerate(stream):
                if number%32768==0 and time.monotonic()-started>15:raise ReferenceError('PDB_SEQUENCE_QUERY_TIMEOUT')
                if line.startswith('>'):
                    collect()
                    if len(result)>128:raise ReferenceError('PDB_SEQUENCE_QUERY_BOUND')
                    header=line.strip();parts=[]
                elif header and header[1:5].upper() in wanted:parts.append(line.strip())
            collect()
    except OSError as exc:raise ReferenceError('PDB_SEQUENCE_LOCAL_UNAVAILABLE') from exc
    return result

def pdb_chains(identifiers,sequence=''):
    ids=tuple(sorted({str(x).upper() for x in identifiers if re.fullmatch(r'[0-9][A-Za-z0-9]{3}',str(x))}))[:12]
    path=latest('pdb-sequences','pdb_seqres.fasta')
    if not path:return {'status':'not_installed','chains':[]}
    if not ids:return {'status':'no_explicit_pdb_cross_reference','chains':[]}
    rows=_pdb_chains(str(path),path.stat().st_mtime_ns,ids)
    return {'status':'available','chains':[{k:v for k,v in row.items() if k!='sequence'}|{'exact_sequence_match':bool(sequence and row['sequence']==sequence)} for row in rows],'data_version':path.parent.name}
