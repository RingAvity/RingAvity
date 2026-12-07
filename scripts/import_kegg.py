"""Bounded KEGG flatfile/KGML/SQLite importer, with sample-before-import gating.

KGML reaction observations are preserved separately from verified chemical
equations. They never create unit stoichiometry or turn drawing relations into
reaction edges. Only REACTION flatfile EQUATION records can populate the chemical
participants table. MODULES.db is opened read-only; no SQL from the file is run.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import sqlite3
from defusedxml import ElementTree as ET

VERSION='kegg-import-1.0.0'
MAX_FILE_BYTES=32_000_000
CURRENCY={'C00001','C00002','C00003','C00004','C00005','C00006','C00007','C00008','C00009','C00011','C00013','C00020','C00080'}
SCHEMA='''
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
PRAGMA busy_timeout=5000;
CREATE TABLE IF NOT EXISTS compounds(id TEXT PRIMARY KEY,name TEXT NOT NULL,formula TEXT,smiles TEXT,inchi_key TEXT,molecular_weight REAL,source_url TEXT,payload_json TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS compound_xrefs(compound_id TEXT NOT NULL REFERENCES compounds(id),db_name TEXT NOT NULL,accession TEXT NOT NULL,UNIQUE(compound_id,db_name,accession));
CREATE TABLE IF NOT EXISTS reactions(id TEXT PRIMARY KEY,equation TEXT NOT NULL,ec TEXT,source TEXT NOT NULL,source_url TEXT,payload_json TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS reaction_participants(reaction_id TEXT NOT NULL REFERENCES reactions(id),compound_id TEXT NOT NULL REFERENCES compounds(id),side TEXT NOT NULL,stoichiometry REAL NOT NULL DEFAULT 1,is_currency INTEGER NOT NULL DEFAULT 0,UNIQUE(reaction_id,compound_id,side));
CREATE TABLE IF NOT EXISTS pathways(id TEXT PRIMARY KEY,title TEXT NOT NULL,source TEXT NOT NULL,source_url TEXT,species TEXT,payload_json TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS pathway_steps(pathway_id TEXT NOT NULL REFERENCES pathways(id),reaction_id TEXT NOT NULL REFERENCES reactions(id),ordinal INTEGER NOT NULL,UNIQUE(pathway_id,reaction_id));
CREATE TABLE IF NOT EXISTS dataset_releases(id TEXT PRIMARY KEY,name TEXT NOT NULL,version TEXT NOT NULL,source_url TEXT NOT NULL,license TEXT,sha256 TEXT,retrieved_at TEXT,imported_at TEXT,state TEXT NOT NULL,counts_json TEXT NOT NULL DEFAULT '{}',notes TEXT);
'''


def encode(value):return json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False)
def stamp():return datetime.now(timezone.utc).isoformat()
def source_url(accession):return 'https://www.kegg.jp/entry/'+accession
def cid(accession):return 'kegg:'+accession.removeprefix('cpd:')
def rid(accession):return 'kegg:'+accession.removeprefix('rn:')


def flat_records(text):
    """Fixed-width KEGG records; wrapped fields retain their original order."""
    record=defaultdict(list);key=None
    for line in text.splitlines():
        if line.strip()=='///':
            if record:yield dict(record)
            record=defaultdict(list);key=None;continue
        label=line[:12].strip();value=line[12:].strip()
        if label:key=label
        if key:record[key].append(value)
    if record:yield dict(record)


def chemical_equation(equation):
    """Return exact numeric participants or None for symbolic/unsupported forms."""
    sides=re.split(r'\s*(<=>|=>|<=)\s*',equation)
    if len(sides)!=3:return None
    result=[]
    for side,part in [('substrate',sides[0]),('product',sides[2])]:
        for term in re.split(r'\s+\+\s+',part):
            match=re.fullmatch(r'(?:(\d+(?:\.\d+)?)\s+)?(C\d{5})',term.strip())
            if not match:return None
            coefficient=float(match[1] or 1)
            if coefficient<=0:return None
            result.append((match[2],side,coefficient))
    if sides[1]=='<=':result=[(c,'product' if s=='substrate' else 'substrate',n) for c,s,n in result]
    return result


class Importer:
    def __init__(self,db=None):self.db=db;self.counts=Counter();self.examples=[]

    def compound(self,accession,name=None,formula=None,payload=None):
        if not re.fullmatch(r'C\d{5}',accession):return
        if self.db:
            self.db.execute('INSERT OR IGNORE INTO compounds(id,name,formula,source_url,payload_json) VALUES(?,?,?,?,?)',
                            (cid(accession),name or accession,formula,source_url(accession),encode(payload or {})))
            if name and name!=accession:
                self.db.execute('UPDATE compounds SET name=?,formula=COALESCE(?,formula) WHERE id=?',(name,formula,cid(accession)))
            self.db.execute('INSERT OR IGNORE INTO compound_xrefs(compound_id,db_name,accession) VALUES(?,?,?)',(cid(accession),'KEGG',accession))
        self.counts['compound_observations']+=1

    def reaction(self,accession,equation='',ecs=None,payload=None):
        if not re.fullmatch(r'R\d{5}',accession):return
        if self.db:
            row=self.db.execute('SELECT equation,ec,payload_json FROM reactions WHERE id=?',(rid(accession),)).fetchone()
            if row:
                prior=json.loads(row[2]);prior.update(payload or {})
                # Never replace a verified equation with a KGML placeholder.
                if row[0] and not equation:prior['chemical_status']='verified_equation'
                ec_values=set((row[1] or '').split(','))|set(ecs or []);ec_values.discard('')
                self.db.execute('UPDATE reactions SET equation=?,ec=?,payload_json=? WHERE id=?',
                                (equation or row[0],','.join(sorted(ec_values)),encode(prior),rid(accession)))
            else:self.db.execute('INSERT INTO reactions(id,equation,ec,source,source_url,payload_json) VALUES(?,?,?,?,?,?)',
                                 (rid(accession),equation,','.join(sorted(ecs or [])),'KEGG',source_url(accession),encode(payload or {})))
        self.counts['reaction_observations']+=1

    def pathway(self,accession,title,payload,source='KEGG KGML',species=None):
        if self.db:self.db.execute('INSERT INTO pathways(id,title,source,source_url,species,payload_json) VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,payload_json=excluded.payload_json',
                                  ('kegg:'+accession,title,source,'https://www.kegg.jp/pathway/'+accession,species,encode(payload)))
        self.counts['pathways']+=1

    def link(self,pathway,reaction):
        if self.db:self.db.execute('INSERT OR IGNORE INTO pathway_steps(pathway_id,reaction_id,ordinal) VALUES(?,?,0)',('kegg:'+pathway,rid(reaction)))

    def kgml(self,data,provenance):
        root=ET.fromstring(data)
        if root.tag!='pathway':raise ValueError('Not KGML')
        accession=root.get('name','').removeprefix('path:')
        if not re.fullmatch(r'[a-z]{2,5}\d{5}',accession):raise ValueError('Unexpected pathway ID')
        ec_by_reaction=defaultdict(set);orthologs=[];entries={};compounds=[]
        for node in root.findall('entry'):
            entries[node.get('id')]=node
            tokens=node.get('name','').split()
            if node.get('type')=='compound':
                graphics=node.find('graphics');label=graphics.get('name','') if graphics is not None else ''
                for token in tokens:
                    if not token.startswith('cpd:'):continue
                    compound=token[4:];self.compound(compound,name=label or compound,payload={'source':'KGML entry','identity_status':'id_only','provenance':provenance})
                    compounds.append(compound)
            for reaction in re.findall(r'R\d{5}',node.get('reaction','')):
                ec_by_reaction[reaction].update(token[3:] for token in tokens if token.startswith('ec:'))
            if node.get('type') in ('enzyme','ortholog'):
                orthologs.append({'entry_id':node.get('id'),'names':tokens,'reaction_ids':re.findall(r'R\d{5}',node.get('reaction',''))})
        observations=[];reaction_ids=[]
        for node in root.findall('reaction'):
            rnames=re.findall(r'R\d{5}',node.get('name',''))
            observed={side:[{'entry_id':item.get('id'),'ids':item.get('name','').split()} for item in node.findall(side)] for side in ('substrate','product')}
            for reaction in rnames:
                self.reaction(reaction,ecs=ec_by_reaction[reaction],payload={'chemical_status':'incomplete','kgml_observation':observed,'kgml_reaction_type':node.get('type'),'provenance':provenance})
                reaction_ids.append(reaction)
            observations.append({'reaction_ids':rnames,'direction_label':node.get('type'),**observed})
        payload={'provenance':provenance,'compound_ids':sorted(set(compounds)),'reaction_ids':sorted(set(reaction_ids)),
                 'reaction_observations':observations,'enzyme_groups':orthologs,'step_order':'not_specified',
                 'chemical_status':'awaiting_full_reaction_equations','layout_relations_not_imported':len(root.findall('relation')),
                 'organism_code':root.get('org'),'pathway_number':root.get('number')}
        self.pathway(accession,root.get('title') or accession,payload,species=None if root.get('org') in ('ec','ko','rn','map') else root.get('org'))
        for reaction in set(reaction_ids):self.link(accession,reaction)
        self.counts['kgml_files']+=1;self.counts['ignored_graphic_relations']+=len(root.findall('relation'))
        if len(self.examples)<8:self.examples.append({'format':'KGML','pathway':accession,'title':root.get('title'),'reactions':len(set(reaction_ids))})

    def flatfile(self,text,provenance):
        for record in flat_records(text):
            accession=(record.get('ENTRY') or [''])[0].split()[0]
            name=' '.join(record.get('NAME',[])).rstrip(';')
            if re.fullmatch(r'C\d{5}',accession):
                self.compound(accession,name,formula=' '.join(record.get('FORMULA',[])) or None,payload={'provenance':provenance,'names':record.get('NAME',[])})
                if self.db:
                    for item in record.get('DBLINKS',[]):
                        match=re.match(r'([A-Za-z0-9_-]+):\s*(.+)',item)
                        if match:
                            for value in match[2].split():
                                self.db.execute('INSERT OR IGNORE INTO compound_xrefs(compound_id,db_name,accession) VALUES(?,?,?)',(cid(accession),match[1],value))
                self.counts['compound_flat_records']+=1
            elif re.fullmatch(r'R\d{5}',accession):
                equation=' '.join(record.get('EQUATION',[]));parts=chemical_equation(equation)
                self.reaction(accession,equation,ecs=re.findall(r'\d+\.\d+\.\d+\.(?:\d+|-)', ' '.join(record.get('ENZYME',[]))),
                              payload={'provenance':provenance,'direction':next(iter(re.findall(r'<=>|=>|<=',equation)),None),'chemical_status':'verified_equation' if parts else 'symbolic_or_incomplete_equation'})
                if parts:
                    combined=defaultdict(float)
                    for c,side,coefficient in parts:combined[(c,side)]+=coefficient
                    for (c,side),coefficient in combined.items():
                        self.compound(c)
                        if self.db:self.db.execute('INSERT OR REPLACE INTO reaction_participants(reaction_id,compound_id,side,stoichiometry,is_currency) VALUES(?,?,?,?,?)',(rid(accession),cid(c),side,coefficient,int(c in CURRENCY)))
                    self.counts['verified_equation_records']+=1
                self.counts['reaction_flat_records']+=1
            elif re.fullmatch(r'M\d{5}',accession) or re.fullmatch(r'(?:map|[a-z]{2,5})\d{5}',accession):
                reactions=re.findall(r'R\d{5}',' '.join(record.get('REACTION',[])))
                payload={k:record[k] for k in ('CLASS','DEFINITION','PATHWAY','ORTHOLOGY','REACTION','COMPOUND','REFERENCE') if k in record}
                payload.update(provenance=provenance,step_order='not_specified',chemical_status='module_membership_only')
                self.pathway(accession,name or accession,payload,source='KEGG module' if accession.startswith('M') else 'KEGG flatfile')
                for r in set(reactions):
                    self.reaction(r,payload={'chemical_status':'incomplete','provenance':provenance});self.link(accession,r)
                self.counts['module_flat_records' if accession.startswith('M') else 'pathway_flat_records']+=1
            elif accession:
                # EC-level records are not particular sequenced proteins.
                self.counts['unsupported_flat_records']+=1

    def sqlite(self,path,provenance):
        with closing(sqlite3.connect('file:'+path.resolve().as_posix()+'?mode=ro',uri=True)) as source:
            source.execute('PRAGMA query_only=ON');source.execute('PRAGMA trusted_schema=OFF')
            tables={r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {'self','modules'}<=tables:raise ValueError('Unrecognized SQLite schema; no automatic SQL execution')
            if not {'module','data_name','data_value'}<={r[1] for r in source.execute('PRAGMA table_info(modules)')}:raise ValueError('Invalid modules schema')
            current=None;record=defaultdict(list)
            for module,key,value,definition in source.execute('SELECT module,data_name,data_value,data_definition FROM modules ORDER BY module,line'):
                if module!=current:
                    if record:self.flatfile('\n'.join(k.ljust(12)+v for k,vs in record.items() for v in vs),provenance)
                    current=module;record=defaultdict(list)
                record[key].append((value or '')+('  '+definition if definition else ''))
            if record:self.flatfile('\n'.join(k.ljust(12)+v for k,vs in record.items() for v in vs),provenance)
            self.counts['module_sqlite_files']+=1


def input_files(path):
    if path.is_file():return [path]
    files=[];has_sqlite=(path/'MODULES.db').exists()
    for f in sorted(path.rglob('*')):
        if not f.is_file() or f.is_symlink() or any(x.startswith('._') for x in f.parts):continue
        rel=f.relative_to(path)
        if '2x' in rel.parts or 'HMMs' in rel.parts or 'png' in rel.parts:continue
        if f.suffix.lower() in ('.xml','.kgml','.db','.sqlite') or (not has_sqlite and 'modules' in rel.parts and not f.suffix):files.append(f)
        elif f.name.lower() in ('compound','reaction','enzyme','pathway') or f.suffix.lower() in ('.kegg','.flat','.dat'):files.append(f)
    return files


def inspect_or_import(source,db_path=None,version='user-supplied',limit=None,sample_report=None):
    source=source.resolve();manifest=next((p/'subset_manifest.json' for p in (source,*list(source.parents)[:2]) if (p/'subset_manifest.json').exists()),None)
    source_hash=hashlib.sha256(manifest.read_bytes()).hexdigest() if manifest else hashlib.sha256(str(source).encode()).hexdigest()
    archive_hash=json.loads(manifest.read_text(encoding='utf-8')).get('archive_sha256') if manifest else None
    if db_path is not None:
        if not sample_report:raise ValueError('Run sample mode first and provide --sample-report')
        previous=json.loads(sample_report.read_text(encoding='utf-8'))
        if previous.get('mode')!='sample' or previous.get('source_fingerprint')!=source_hash or previous.get('failures'):
            raise ValueError('Sample report does not match this source or contains failures')
    files=input_files(source);files=files[:limit] if limit else files
    db=None
    if db_path is not None:
        db_path.parent.mkdir(parents=True,exist_ok=True);db=sqlite3.connect(db_path);db.executescript(SCHEMA)
    worker=Importer(db);failures=[];bytes_read=0
    try:
        for index,file in enumerate(files):
            if file.stat().st_size>MAX_FILE_BYTES:raise ValueError('Source member too large')
            data=file.read_bytes();bytes_read+=len(data)
            if bytes_read>500_000_000:raise ValueError('Import byte budget exceeded')
            provenance={'source':'KEGG','version':version,'file':file.relative_to(source).as_posix() if source.is_dir() else file.name,'sha256':hashlib.sha256(data).hexdigest(),'parser_version':VERSION}
            try:
                if data.startswith(b'SQLite format 3\x00'):worker.sqlite(file,provenance)
                elif b'<pathway' in data[:2000]:worker.kgml(data,provenance)
                elif b'ENTRY' in data[:100]:worker.flatfile(data.decode('utf-8'),provenance)
                else:raise ValueError('Format not recognized')
            except Exception as exc:
                failures.append({'file':provenance['file'],'error_type':type(exc).__name__,'message':str(exc)[:160]})
                if db:raise
            if db and index%25==0:db.commit()
        counts=dict(worker.counts)
        if db:
            for table in ('compounds','reactions','pathways','pathway_steps','reaction_participants'):
                counts['db_'+table]=db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]
            release_id='kegg-'+source_hash[:20]
            db.execute('INSERT OR REPLACE INTO dataset_releases(id,name,version,source_url,license,sha256,imported_at,state,counts_json,notes) VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (release_id,'KEGG user-authorized subset',version,'https://www.kegg.jp/','User-authorized KEGG data; raw files not public',source_hash,stamp(),'imported',encode(counts),'KGML observation edges are not complete stoichiometric reactions; reference maps are not species evidence.'))
            db.commit()
        return {'mode':'import' if db else 'sample','parser_version':VERSION,'source':str(source),'source_fingerprint':source_hash,'source_archive_sha256':archive_hash,'source_files':len(files),'decoded_bytes_read':bytes_read,'counts':counts,'examples':worker.examples,'failures':failures,'created_at':stamp()}
    finally:
        if db:db.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path);p.add_argument('--mode',choices=('sample','import'),default='sample')
    p.add_argument('--database',type=Path);p.add_argument('--sample-report',type=Path)
    p.add_argument('--version',default='user-supplied');p.add_argument('--report',type=Path,required=True)
    p.add_argument('--limit',type=int,default=12)
    a=p.parse_args()
    if a.mode=='import' and not a.database:p.error('--database required for import')
    result=inspect_or_import(a.source,a.database if a.mode=='import' else None,a.version,a.limit if a.mode=='sample' else None,a.sample_report)
    a.report.parent.mkdir(parents=True,exist_ok=True);a.report.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if result['failures']:raise SystemExit(1)


if __name__=='__main__':main()
