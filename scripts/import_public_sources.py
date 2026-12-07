"""Stream-import local ChEBI and Rhea files; never download data or parse RDF.

PlantCyc GPML/RDF execution is intentionally absent: authorized original PMN
flatfiles are handled by import_biocyc.py. All imported science is shared source
knowledge, not personal research records. Existing nonempty equations survive.
"""
from __future__ import annotations
import argparse
from collections import Counter
from contextlib import closing
import csv
from datetime import datetime, timezone
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import tarfile
import tempfile
from import_kegg import SCHEMA

VERSION='public-import-1.0.1'
ALLOWED_RHEA={'rhea-directions.tsv','rhea2ec.tsv','rhea2kegg_reaction.tsv','rhea2metacyc.tsv','rhea-reaction-smiles.tsv','rhea-chebi-smiles.tsv','chebiId_name.tsv','README.txt'}

def encode(value):return json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False)
def now():return datetime.now(timezone.utc).isoformat()
def sha256(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

def guarded_commit(db):
    filename=db.execute('PRAGMA database_list').fetchone()[2]
    floor=int(os.environ.get('PMN_MIN_FREE_BYTES',str(8*1024**3)))
    if filename and shutil.disk_usage(Path(filename).parent).free<floor:
        raise RuntimeError('SCIENTIFIC_IMPORT_PAUSED_DISK_FLOOR')
    db.commit()

def quote_value(text):
    match=re.search(r'"((?:\\.|[^"\\])*)"',text)
    if not match:return None
    try:return json.loads('"'+match[1]+'"')
    except ValueError:return match[1].replace('\\"','"').replace('\\\\','\\')

def obo_terms(stream):
    """At most one OBO term in memory; no ontology graph materialization."""
    term=None;budget=0
    for line in stream:
        if len(line)>4_000_000:raise ValueError('OBO line exceeds limit')
        budget+=len(line)
        if budget>1_500_000_000:raise ValueError('Decoded ontology budget exceeded')
        text=line.rstrip('\r\n')
        if text=='[Term]':
            if term:yield term
            term={};continue
        if text.startswith('['):
            if term:yield term
            term=None;continue
        if term is not None and ': ' in text:
            key,value=text.split(': ',1);term.setdefault(key,[]).append(value)
    if term:yield term

def store_compound(db,identifier,name,formula=None,smiles=None,inchikey=None,weight=None,url=None,payload=None):
    db.execute('''INSERT INTO compounds(id,name,formula,smiles,inchi_key,molecular_weight,source_url,payload_json) VALUES(?,?,?,?,?,?,?,?)
    ON CONFLICT(id) DO UPDATE SET formula=COALESCE(compounds.formula,excluded.formula),smiles=COALESCE(compounds.smiles,excluded.smiles),inchi_key=COALESCE(compounds.inchi_key,excluded.inchi_key),molecular_weight=COALESCE(compounds.molecular_weight,excluded.molecular_weight)''',
               (identifier,name,formula,smiles,inchikey,weight,url,encode(payload or {})))

def import_obo_stream(stream,db,provenance,limit=None):
    counts=Counter()
    for term in obo_terms(stream):
        if limit and counts['terms']>=limit:break
        accession=term.get('id',[''])[0]
        if not re.fullmatch(r'CHEBI:\d+',accession):continue
        counts['terms']+=1
        if term.get('is_obsolete')==['true']:counts['obsolete_skipped']+=1;continue
        props={}
        for raw in term.get('property_value',[]):
            key=raw.split(' ',1)[0].rsplit('/',1)[-1].lower();value=quote_value(raw)
            if value is not None:props[key]=value
        name=term.get('name',[accession])[0];identifier='chebi:'+accession.split(':')[1]
        weight=None
        try:weight=float(props.get('mass') or props.get('monoisotopicmass'))
        except (TypeError,ValueError):pass
        store_compound(db,identifier,name,props.get('formula'),props.get('smiles'),props.get('inchikey'),weight,
                       'https://www.ebi.ac.uk/chebi/searchId.do?chebiId='+accession,
                       {'source':'ChEBI','synonyms':[v for x in term.get('synonym',[])[:256] if (v:=quote_value(x))],
                        'alt_ids':term.get('alt_id',[]),'provenance':provenance})
        db.execute('INSERT OR IGNORE INTO compound_xrefs VALUES(?,?,?)',(identifier,'ChEBI',accession))
        for alt in term.get('alt_id',[]):db.execute('INSERT OR IGNORE INTO compound_xrefs VALUES(?,?,?)',(identifier,'ChEBI',alt))
        for raw in term.get('xref',[]):
            match=re.match(r'(KEGG(?:\s+COMPOUND)?|PubChem_Compound|PubChemCID|Pubchem|PubChem):\s*([^\s"]+)',raw,re.I)
            if not match:continue
            namespace,value=match.groups();normalized='KEGG' if namespace.upper().startswith('KEGG') else 'PubChem_CID' if namespace.lower() in ('pubchem_compound','pubchemcid') else 'PubChem_raw'
            if normalized=='KEGG' and not re.fullmatch(r'C\d{5}',value):continue
            db.execute('INSERT OR IGNORE INTO compound_xrefs VALUES(?,?,?)',(identifier,normalized,value));counts['xrefs']+=1
            # ChEBI names a specific entity. Enrich only an already explicit KEGG xref.
            if normalized=='KEGG':
                existing=db.execute('SELECT id FROM compounds WHERE id=?',('kegg:'+value,)).fetchone()
                if existing:
                    db.execute('UPDATE compounds SET formula=COALESCE(formula,?),smiles=COALESCE(smiles,?),inchi_key=COALESCE(inchi_key,?),molecular_weight=COALESCE(molecular_weight,?) WHERE id=?',
                               (props.get('formula'),props.get('smiles'),props.get('inchikey'),weight,existing[0]))
                    db.execute('INSERT OR IGNORE INTO compound_xrefs VALUES(?,?,?)',(existing[0],'ChEBI',accession))
        if counts['terms']%100==0:guarded_commit(db)
    return dict(counts)

def reaction_merge(db,identifier,patch,ecs=None):
    old=db.execute('SELECT equation,ec,payload_json FROM reactions WHERE id=?',(identifier,)).fetchone()
    if old:
        payload=json.loads(old[2] or '{}');prior_status=payload.get('chemical_status');payload.update(patch)
        # Do not relabel a completed KEGG/curated reaction as incomplete.
        if old[0] and payload.get('chemical_status')=='awaiting_id_stoichiometry':
            if prior_status:payload['chemical_status']=prior_status
            else:payload.pop('chemical_status',None)
        ec_set=set(re.findall(r'\d+\.\d+\.\d+\.(?:\d+|-)',old[1] or ''))|set(ecs or [])
        db.execute('UPDATE reactions SET ec=?,payload_json=? WHERE id=?',(','.join(sorted(ec_set)),encode(payload),identifier))
    else:
        db.execute('INSERT INTO reactions(id,equation,ec,source,source_url,payload_json) VALUES(?,?,?,?,?,?)',
                   (identifier,'',','.join(sorted(ecs or [])),'Rhea','https://www.rhea-db.org/rhea/'+identifier.split(':')[1],encode(patch)))

def import_rhea_directory(directory,db,provenance,limit=None):
    counts=Counter();directions={}
    path=directory/'rhea-directions.tsv'
    if path.exists():
        with path.open(encoding='utf-8',newline='') as stream:
            for row in csv.DictReader(stream,delimiter='\t'):
                master=row.get('RHEA_ID_MASTER')
                if not master:continue
                for field,code in [('RHEA_ID_LR','LR'),('RHEA_ID_RL','RL'),('RHEA_ID_BI','BI')]:
                    if row.get(field):directions[row[field]]=(master,code)
                counts['direction_masters']+=1
    for filename,kind in [('rhea2ec.tsv','ec'),('rhea2kegg_reaction.tsv','kegg'),('rhea2metacyc.tsv','metacyc')]:
        path=directory/filename
        if not path.exists():continue
        with path.open(encoding='utf-8',newline='') as stream:
            for n,row in enumerate(csv.DictReader(stream,delimiter='\t')):
                if limit and n>=limit:break
                master=row.get('MASTER_ID');value=row.get('ID');direct=row.get('RHEA_ID')
                if not master or not value or not master.isdigit():continue
                patch={'rhea_master_id':master,'provenance':provenance}
                if kind=='ec':reaction_merge(db,'rhea:'+master,patch,ecs=[value])
                else:
                    patch[kind+'_xref']={'id':value,'rhea_direction_id':direct,'direction':row.get('DIRECTION')}
                    reaction_merge(db,'rhea:'+master,patch)
                    if kind=='kegg' and re.fullmatch(r'R\d{5}',value):
                        old=db.execute('SELECT id FROM reactions WHERE id=?',('kegg:'+value,)).fetchone()
                        if old:reaction_merge(db,old[0],{'rhea_xref':{'master_id':master,'direction_id':direct,'direction':row.get('DIRECTION')},'rhea_provenance':provenance})
                counts[kind+'_mappings']+=1
                if n%100==0:guarded_commit(db)
    path=directory/'rhea-reaction-smiles.tsv'
    if path.exists():
        with path.open(encoding='utf-8',newline='') as stream:
            for n,row in enumerate(csv.reader(stream,delimiter='\t')):
                if limit and n>=limit:break
                if len(row)!=2 or not row[0].isdigit() or '>>' not in row[1]:continue
                master,direction=directions.get(row[0],(None,None))
                reaction_merge(db,'rhea:'+row[0],{'reaction_smiles':row[1],'rhea_master_id':master,'direction':direction,'chemical_status':'awaiting_id_stoichiometry','provenance':provenance})
                counts['reaction_smiles']+=1
                if n%100==0:guarded_commit(db)
    path=directory/'rhea-chebi-smiles.tsv'
    if path.exists():
        with path.open(encoding='utf-8',newline='') as stream:
            for n,row in enumerate(csv.reader(stream,delimiter='\t')):
                if limit and n>=limit:break
                if len(row)!=2 or not re.fullmatch(r'CHEBI:\d+',row[0]):continue
                identifier='chebi:'+row[0].split(':')[1]
                store_compound(db,identifier,row[0],smiles=row[1],url='https://www.ebi.ac.uk/chebi/searchId.do?chebiId='+row[0],payload={'source':'Rhea ChEBI structure mapping','provenance':provenance})
                counts['chebi_smiles']+=1
                if n%100==0:guarded_commit(db)
    guarded_commit(db);return dict(counts)

def source_metadata(path,source_url):
    metadata_path=path.with_suffix(path.suffix+'.metadata.json')
    saved=json.loads(metadata_path.read_text()) if metadata_path.exists() else {}
    actual=sha256(path)
    if saved.get('sha256') and actual!=saved['sha256']:raise ValueError('Downloaded source checksum differs')
    version=saved.get('version')
    if not version or version.lower().startswith('latest'):version=saved.get('last_modified') or 'downloaded-snapshot-'+actual[:12]
    return {'file':path.name,'sha256':actual,'bytes':path.stat().st_size,'source_url':saved.get('source_page') or source_url,
            'version':version,'retrieved_at':saved.get('retrieved_at'),
            'license':saved.get('license'),'parser_version':VERSION}

def release(db,name,metadata,counts):
    db.execute('INSERT OR REPLACE INTO dataset_releases(id,name,version,source_url,license,sha256,retrieved_at,imported_at,state,counts_json,notes) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
               (name.lower()+'-'+metadata['sha256'][:20],name,metadata['version'],metadata['source_url'],metadata.get('license'),metadata['sha256'],metadata.get('retrieved_at'),now(),'imported',encode(counts),'Actual local source; parser '+VERSION+'; no GPML/RDF execution.'))
    guarded_commit(db)

def run(source_root,database,report_path,limit=None):
    result={'parser_version':VERSION,'started_at':now(),'sources':[],'plantgpml':'disabled_original_PMN_preferred'}
    with closing(sqlite3.connect(database,timeout=30)) as db:
        db.executescript(SCHEMA);db.execute('PRAGMA busy_timeout=30000')
        obo=source_root/'chebi.obo.gz'
        if obo.exists():
            meta=source_metadata(obo,'https://www.ebi.ac.uk/chebi/downloads')
            with gzip.open(obo,'rt',encoding='utf-8') as stream:counts=import_obo_stream(stream,db,meta,limit)
            release(db,'ChEBI',meta,counts);result['sources'].append({'name':'ChEBI',**meta,'counts':counts})
        archive=source_root/'rhea-tsv.tar.gz'
        if archive.exists():
            meta=source_metadata(archive,'https://www.rhea-db.org/help/download')
            with tempfile.TemporaryDirectory(prefix='ringavity-rhea-') as tmp:
                directory=Path(tmp);total=0;seen=set()
                with tarfile.open(archive,'r|gz') as source:
                    for member in source:
                        p=PurePosixPath(member.name)
                        # Do not reproduce archive paths. Only exact allowlisted
                        # basenames below are written inside a fresh private dir.
                        # The official bundle contains version-alias links. Never
                        # follow or extract links; import only bounded regular TSVs.
                        if member.issym() or member.islnk():continue
                        if not member.isfile() or p.name not in ALLOWED_RHEA:continue
                        if p.name in seen or member.size>40_000_000 or total+member.size>100_000_000:raise ValueError('Rhea size/duplicate bound')
                        seen.add(p.name);total+=member.size;stream=source.extractfile(member);assert stream
                        with (directory/p.name).open('xb') as target:shutil.copyfileobj(stream,target,1024*1024)
                counts=import_rhea_directory(directory,db,meta,limit)
            release(db,'Rhea',meta,counts);result['sources'].append({'name':'Rhea',**meta,'counts':counts,'id_stoichiometry':'not_present_in_downloaded_TSV'})
    result['finished_at']=now();report_path.parent.mkdir(parents=True,exist_ok=True)
    report_path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source_root',type=Path);p.add_argument('database',type=Path);p.add_argument('--report',type=Path,required=True);p.add_argument('--limit',type=int)
    a=p.parse_args();run(a.source_root,a.database,a.report,a.limit)
