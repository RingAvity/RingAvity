"""Stream-import one authorized original PMN/BioCyc database, no PathwayTools.

Use sample mode first, then import with that report. Source archives are read
without extraction. Curated PlantCyc should be imported before species databases.
No derivative GPML/RDF is used, and private download URLs are never stored.
"""
from __future__ import annotations
import argparse
from collections import Counter,defaultdict
from contextlib import closing
import hashlib
import io
import json
import os
from pathlib import Path,PurePosixPath
import re
import shutil
import sqlite3
import tarfile
from import_kegg import SCHEMA
from import_public_sources import encode,now,sha256,store_compound

VERSION='biocyc-flatfile-1.2.2'
FILES={'compounds.dat','reactions.dat','enzrxns.dat','proteins.dat','pathways.dat','species.dat','organisms.dat','publications.dat','citations.dat','pubs.dat'}
EXTRA='''CREATE TABLE IF NOT EXISTS biocyc_source_records(source_db TEXT NOT NULL,kind TEXT NOT NULL,accession TEXT NOT NULL,payload_json TEXT NOT NULL,PRIMARY KEY(source_db,kind,accession));'''

class StreamReader(io.RawIOBase):
    """Python 3.10 tar stream members do not expose a working seekable()."""
    def __init__(self,stream):super().__init__();self.stream=stream
    def readable(self):return True
    def seekable(self):return False
    def readinto(self,buffer):
        data=self.stream.read(len(buffer))
        if not data:return 0
        buffer[:len(data)]=data;return len(data)

def dat_records(stream,max_records=None):
    """Preserve slot values, wrapped values and caret annotations exactly."""
    record=defaultdict(list);last=None;last_field=None;record_bytes=0;seen=0
    for line_number,raw in enumerate(stream,1):
        record_bytes+=len(raw)
        if record_bytes>16_000_000:raise ValueError('BioCyc record exceeds limit')
        line=raw.rstrip('\r\n')
        if line=='//':
            if record:
                yield dict(record);seen+=1
                if max_records and seen>=max_records:return
            record=defaultdict(list);last=None;last_field=None;record_bytes=0;continue
        if not line or line.startswith('#'):continue
        if line.startswith('/'):
            if last is None:raise ValueError('Orphan BioCyc continuation')
            last['value']+='\n'+line[1:];continue
        if ' - ' not in line:
            # The actual official pathways.dat contains nine unprefixed wrapped
            # COMMENT lines; AraCyc pubs.dat has two unprefixed TITLE lines.
            # Accept only these free-text slots, keep their exact text,
            # and explicitly tag each source-format exception for audit.
            if last is not None and last_field in ('COMMENT','TITLE'):
                last['value']+='\n'+line
                last.setdefault('source_format_warnings',[]).append({'kind':'unprefixed_'+last_field.lower()+'_continuation','line':line_number})
                continue
            raise ValueError('Malformed BioCyc line')
        field,value=line.split(' - ',1)
        # N+1-NAME is an actual PlantCyc compounds.dat slot (163 occurrences in
        # the authorized current archive). Plus is a legal part of the name,
        # not a delimiter. Preserve every slot/annotation as inert JSON data.
        if not re.fullmatch(r'\^?[A-Za-z0-9_?+\-]{1,128}',field):raise ValueError('Invalid BioCyc slot token: '+repr(field[:80]))
        if field.startswith('^'):
            if last is None:raise ValueError('Orphan BioCyc slot annotation')
            last['annotations'].setdefault(field[1:],[]).append(value)
        else:
            if field=='UNIQUE-ID' and record.get('UNIQUE-ID'):
                yield dict(record);seen+=1
                if max_records and seen>=max_records:return
                record=defaultdict(list);record_bytes=len(raw)
            item={'value':value,'annotations':{}};record[field].append(item);last=item;last_field=field
    if record:yield dict(record)

def values(record,field):return [item['value'] for item in record.get(field,[])]
def first(record,field,default=None):return next(iter(values(record,field)),default)
def identity(dbid,accession):return 'biocyc:'+dbid+':'+accession
def formula(text):
    if not text:return None
    parts=re.findall(r'\(([A-Z][a-z]?) (\d+)\)',text)
    if not parts or re.sub(r'\([A-Z][a-z]? \d+\)','',text).strip():return None
    return ''.join(symbol+(number if number!='1' else '') for symbol,number in parts)

def known_xrefs(record):
    result=[]
    for raw in values(record,'DBLINKS'):
        match=re.match(r'\(\s*\|?([^\s|]+)\|?\s+"?([^\s"()]+)',raw)
        if match:result.append({'database':match[1],'accession':match[2]})
    return result

class Importer:
    def __init__(self,db,dbid,species,provenance):self.db=db;self.dbid=dbid;self.species=species;self.provenance=provenance;self.counts=Counter()
    def record(self,kind,record):
        accession=first(record,'UNIQUE-ID')
        if not accession:return
        if len(accession)>240:raise ValueError('BioCyc identifier too long')
        self.counts[kind+'_records']+=1
        self.counts['source_format_warnings']+=sum(len(item.get('source_format_warnings',[])) for items in record.values() for item in items)
        if self.db is None:return
        identifier=identity(self.dbid,accession)
        payload={'source_db':self.dbid,'record':record,'provenance':self.provenance,'xref':known_xrefs(record),'species':self.species}
        self.db.execute('INSERT OR REPLACE INTO biocyc_source_records VALUES(?,?,?,?)',(self.dbid,kind,accession,encode(payload)))
        if kind=='compounds':
            inchikey=first(record,'INCHI-KEY');inchikey=inchikey.removeprefix('InChIKey=') if inchikey else None
            weight=None
            try:weight=float(first(record,'MOLECULAR-WEIGHT'))
            except (TypeError,ValueError):pass
            molecular_formula=formula(' '.join(values(record,'CHEMICAL-FORMULA')))
            store_compound(self.db,identifier,first(record,'COMMON-NAME',accession),molecular_formula,first(record,'SMILES'),inchikey,weight,'https://plantcyc.org/',payload)
            self.db.execute("UPDATE compounds SET name=?,source_url=?,payload_json=? WHERE id=? AND json_extract(payload_json,'$.identity_status')='awaiting_compound_record'",(first(record,'COMMON-NAME',accession),'https://plantcyc.org/',encode(payload),identifier))
            for xref in payload['xref']:
                dbname=xref['database'];acc=xref['accession']
                if dbname.upper() in ('LIGAND-CPD','KEGG') and re.fullmatch(r'C\d{5}',acc):dbname='KEGG'
                elif dbname.upper()=='CHEBI':dbname='ChEBI';acc='CHEBI:'+acc.removeprefix('CHEBI:')
                self.db.execute('INSERT OR IGNORE INTO compound_xrefs VALUES(?,?,?)',(identifier,dbname,acc))
        elif kind=='reactions':
            normalized_ec=','.join(value.removeprefix('EC-') for value in values(record,'EC-NUMBER'))
            direction=first(record,'REACTION-DIRECTION');parts=[];numeric=True
            for field,side in [('LEFT','substrate'),('RIGHT','product')]:
                for item in record.get(field,[]):
                    coefficients=item['annotations'].get('COEFFICIENT',['1'])
                    try:coefficient=float(coefficients[0]);assert coefficient>0
                    except (ValueError,AssertionError):numeric=False;continue
                    parts.append((item['value'],side,coefficient))
            if direction in ('RIGHT-TO-LEFT','PHYSIOL-RIGHT-TO-LEFT'):
                parts=[(c,'product' if s=='substrate' else 'substrate',n) for c,s,n in parts]
            supported=direction in ('LEFT-TO-RIGHT','RIGHT-TO-LEFT','REVERSIBLE','PHYSIOL-LEFT-TO-RIGHT','PHYSIOL-RIGHT-TO-LEFT')
            complete=numeric and supported and bool(record.get('LEFT')) and bool(record.get('RIGHT'))
            equation=' + '.join(values(record,'LEFT'))+(' <=> ' if direction=='REVERSIBLE' else ' => ' if supported else ' = ' )+' + '.join(values(record,'RIGHT'))
            if complete:
                terms=lambda side:' + '.join((str(int(n)) if n.is_integer() else str(n))+' '+c if n!=1 else c for c,s,n in parts if s==side)
                equation=terms('substrate')+(' <=> ' if direction=='REVERSIBLE' else ' => ')+terms('product')
            payload.update(chemical_status='complete' if complete else 'awaiting_preparation',direction=direction,
                           equation_pmn_ids=equation,compartments=[item['annotations'].get('COMPARTMENT') for field in ('LEFT','RIGHT') for item in record.get(field,[])])
            old=self.db.execute('SELECT equation FROM reactions WHERE id=?',(identifier,)).fetchone()
            # Source annotations are retained even if a record needs numeric curation.
            if old is None:
                self.db.execute('INSERT INTO reactions VALUES(?,?,?,?,?,?)',(identifier,equation if complete else '',normalized_ec,'PMN original '+self.dbid,'https://plantcyc.org/',encode(payload)))
            elif not old[0]:self.db.execute('UPDATE reactions SET equation=?,ec=?,payload_json=? WHERE id=?',(equation if complete else '',normalized_ec,encode(payload),identifier))
            if complete and (old is None or not old[0]):
                combined=defaultdict(float)
                for c,s,n in parts:combined[(c,s)]+=n
                for (compound,side),coefficient in combined.items():
                    compound_id=identity(self.dbid,compound)
                    self.db.execute('INSERT OR IGNORE INTO compounds(id,name,source_url,payload_json) VALUES(?,?,?,?)',(compound_id,compound,'https://plantcyc.org/',encode({'source_db':self.dbid,'identity_status':'awaiting_compound_record'})))
                    self.db.execute('INSERT OR IGNORE INTO reaction_participants VALUES(?,?,?,?,?)',(identifier,compound_id,side,coefficient,int(compound in ('WATER','PROTON','ATP','ADP','NAD','NADH','NADP','NADPH','Pi','PPI'))))
            if complete:self.counts['complete_reaction_equations']+=1
        elif kind=='pathways':
            payload.update(step_order='source_predecessors_preserved',reaction_ids=values(record,'REACTION-LIST'),species_evidence=values(record,'SPECIES'),references=values(record,'CITATIONS'))
            self.db.execute('INSERT OR IGNORE INTO pathways VALUES(?,?,?,?,?,?)',(identifier,first(record,'COMMON-NAME',accession),'PMN original '+self.dbid,'https://plantcyc.org/',self.species,encode(payload)))
            for reaction in values(record,'REACTION-LIST'):
                reaction_id=identity(self.dbid,reaction)
                self.db.execute('INSERT OR IGNORE INTO reactions VALUES(?,?,?,?,?,?)',(reaction_id,'','','PMN original '+self.dbid,'https://plantcyc.org/',encode({'chemical_status':'incomplete','source_db':self.dbid})))
                self.db.execute('INSERT OR IGNORE INTO pathway_steps VALUES(?,?,0)',(identifier,reaction_id))
        # enzrxns/proteins retain full provenance in biocyc_source_records. A protein
        # becomes an API enzyme only with an actual amino-acid sequence, never EC alone.
        elif kind=='proteins':
            sequence=first(record,'SEQUENCE','').replace('\n','').replace(' ','')
            if sequence and re.fullmatch(r'[ACDEFGHIKLMNPQRSTVWYXBZUO]+',sequence):
                self.db.execute('INSERT OR IGNORE INTO enzymes(id,accession,name,organism,sequence,source_url,payload_json) VALUES(?,?,?,?,?,?,?)',(identifier,identifier,first(record,'COMMON-NAME',accession),self.species,sequence,'https://plantcyc.org/',encode(payload)))
                self.counts['sequenced_proteins']+=1

def check_disk_floor(database):
    """A large source never fills a shared host while indexing its records."""
    floor=int(os.environ.get('PMN_MIN_FREE_BYTES',str(8*1024**3)))
    if shutil.disk_usage(database.parent).free<floor:
        raise RuntimeError('PMN_IMPORT_PAUSED_DISK_FLOOR')

def local_files(source):
    if source.is_dir():
        found={}
        for path in source.rglob('*.dat'):
            if path.name not in FILES:continue
            if any(x in ('olddata','reports','input') for x in path.relative_to(source).parts):continue
            if path.is_symlink() or path.name in found:raise ValueError('One database only; no duplicate .dat names or symlinks')
            found[path.name]=path
        for name,path in sorted(found.items()):
            if path.stat().st_size>500_000_000:raise ValueError('Single .dat size bound')
            with path.open('rb') as f:yield name,f
    else:
        seen=set();total=0
        with tarfile.open(source,'r|*') as archive:
            for item in archive:
                p=PurePosixPath(item.name)
                if p.is_absolute() or '..' in p.parts or item.issym() or item.islnk():raise ValueError('Unsafe PMN archive')
                if any(x in ('olddata','reports','input') for x in p.parts) or p.parent.name!='data':continue
                if not item.isfile() or p.name not in FILES:continue
                if p.name in seen:raise ValueError('Multiple databases in archive: select one database archive')
                if item.size>500_000_000 or total+item.size>2_000_000_000:raise ValueError('PMN decode budget')
                total+=item.size;seen.add(p.name);stream=archive.extractfile(item);assert stream
                yield p.name,stream

def run(source,database,dbid,mode,report_path,sample_report=None,species=None,version='authorized-local-snapshot',limit=5,encoding='utf-8',archive_sha256=None):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',dbid):raise ValueError('Invalid source database ID')
    source=source.resolve()
    fingerprint=sha256(source) if source.is_file() else hashlib.sha256(encode(sorted((str(p.relative_to(source)),p.stat().st_size,p.stat().st_mtime_ns) for p in source.rglob('*.dat') if p.name in FILES)).encode()).hexdigest()
    if archive_sha256:
        if not re.fullmatch(r'[0-9a-f]{64}',archive_sha256):raise ValueError('Invalid archive SHA256')
        if source.is_file() and archive_sha256!=fingerprint:raise ValueError('Archive SHA256 mismatch')
        # The materializer verifies every extracted member against its private
        # extraction manifest before passing this original archive identity.
        fingerprint=archive_sha256
    if mode=='import':
        if not sample_report:raise ValueError('Sample report required')
        sample=json.loads(sample_report.read_text(encoding='utf-8'))
        if sample.get('mode')!='sample' or sample.get('source_fingerprint')!=fingerprint or sample.get('source_db')!=dbid:raise ValueError('Sample report mismatch')
    db=sqlite3.connect(database,timeout=30) if mode=='import' else None
    if db:
        db.executescript(SCHEMA+EXTRA)
        # SCHEMA includes a 5s startup timeout; restore a generous live-import
        # wait after it runs. Small commits leave the application writer room.
        db.execute('PRAGMA busy_timeout=30000')
    provenance={'source':'PMN original','source_db':dbid,'version':version,'source_fingerprint':fingerprint,'parser_version':VERSION,'encoding':encoding}
    worker=Importer(db,dbid,species,provenance);files=[];sample_checks=[];processed=0
    try:
        for name,stream in local_files(source):
            text=io.TextIOWrapper(io.BufferedReader(StreamReader(stream)),encoding=encoding,errors='strict')
            try:
                for record in dat_records(text,max_records=limit if mode=='sample' else None):
                    worker.record(name[:-4],record);processed+=1
                    if mode=='sample':
                        sample_checks.append({'kind':name[:-4],'id':first(record,'UNIQUE-ID'),'formula_slots':values(record,'CHEMICAL-FORMULA'),'parsed_formula':formula(' '.join(values(record,'CHEMICAL-FORMULA'))),'direction':first(record,'REACTION-DIRECTION'),'left_coefficients':[item['annotations'].get('COEFFICIENT') for item in record.get('LEFT',[])],'right_coefficients':[item['annotations'].get('COEFFICIENT') for item in record.get('RIGHT',[])]})
                    if db and processed%100==0:
                        check_disk_floor(database)
                        db.commit()
            finally:
                # Detach archive-owned streams rather than close the containing tar.
                text.detach()
            if db:
                check_disk_floor(database)
                db.commit()
            files.append(name)
        result={'mode':mode,'source_db':dbid,'version':version,'source_fingerprint':fingerprint,'files':files,'counts':dict(worker.counts),'parser_version':VERSION,'encoding':encoding,'sample_checks':sample_checks,'created_at':now()}
        if db:
            db.execute('INSERT OR REPLACE INTO dataset_releases(id,name,version,source_url,license,sha256,imported_at,state,counts_json,notes) VALUES(?,?,?,?,?,?,?,?,?,?)',('pmn-'+dbid+'-'+fingerprint[:12],'PMN original '+dbid,version,'https://plantcyc.org/','User-authorized original PMN database',fingerprint,now(),'imported',encode(result['counts']),'Source URL private; raw source not published; '+VERSION))
            db.commit()
        report_path.parent.mkdir(parents=True,exist_ok=True);report_path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False,indent=2))
        return result
    finally:
        if db:db.close()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('database',type=Path);p.add_argument('--database-id',required=True);p.add_argument('--mode',choices=('sample','import'),default='sample');p.add_argument('--report',type=Path,required=True);p.add_argument('--sample-report',type=Path);p.add_argument('--species');p.add_argument('--version',default='authorized-local-snapshot');p.add_argument('--sample-records',type=int,default=5);p.add_argument('--encoding',choices=('utf-8','latin-1'),default='utf-8')
    p.add_argument('--archive-sha256')
    a=p.parse_args();run(a.source,a.database,a.database_id,a.mode,a.report,a.sample_report,a.species,a.version,a.sample_records,a.encoding,a.archive_sha256)
