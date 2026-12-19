"""Audited, owner-scoped Agent research actions; never a compute submitter.

Uploads are immutable data. Direct protein studies have explicit user-defined
lineage, not invented reaction/pathway memberships. Paid confirmation is only
available through the existing researcher-facing HTTP endpoints.
"""
from __future__ import annotations
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
from urllib.parse import urlencode
from .. import context, science, settings, structures
from ..db import get_db, one, all_rows, write, encode, now, uid
from ..errors import AppError
from ..net import fetch_json

SCHEMA = '''
CREATE TABLE IF NOT EXISTS ringagent_attachments(
 id TEXT PRIMARY KEY,owner_id TEXT NOT NULL,study_id TEXT NOT NULL REFERENCES studies(id),
 filename TEXT NOT NULL,format TEXT NOT NULL,relative_path TEXT NOT NULL,sha256 TEXT NOT NULL,
 byte_count INTEGER NOT NULL,metadata_json TEXT NOT NULL,created_at TEXT NOT NULL,
 UNIQUE(owner_id,study_id,sha256,format));
CREATE TABLE IF NOT EXISTS ringagent_actions(
 id TEXT PRIMARY KEY,owner_id TEXT NOT NULL,origin_study_id TEXT NOT NULL,study_id TEXT NOT NULL,
 run_id TEXT,action TEXT NOT NULL,idempotency_key TEXT NOT NULL,input_sha256 TEXT NOT NULL,
 status TEXT NOT NULL,result_json TEXT,error_code TEXT,created_at TEXT NOT NULL,finished_at TEXT,
 UNIQUE(owner_id,origin_study_id,idempotency_key));
CREATE TABLE IF NOT EXISTS ringagent_session_targets(
 session_id TEXT PRIMARY KEY,owner_id TEXT NOT NULL,origin_study_id TEXT NOT NULL,
 study_id TEXT NOT NULL,updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS agent_study_lineages(
 study_id TEXT PRIMARY KEY REFERENCES studies(id),owner_id TEXT NOT NULL,enzyme_id TEXT NOT NULL,
 attachment_id TEXT,ligand_id TEXT NOT NULL,provenance_json TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ringagent_protein_candidates(
 owner_id TEXT NOT NULL,study_id TEXT NOT NULL,enzyme_id TEXT NOT NULL,created_at TEXT NOT NULL,
 PRIMARY KEY(owner_id,study_id,enzyme_id));
'''

def ensure_schema():
    with closing(get_db()) as db:
        db.executescript(SCHEMA); db.commit()

def user_lineage(owner_id, study_id, db=None):
    sql='SELECT * FROM agent_study_lineages WHERE owner_id=? AND study_id=?'
    if db is not None:
        try:row=db.execute(sql,(owner_id,study_id)).fetchone()
        except sqlite3.OperationalError as exc:
            if 'no such table' not in str(exc):raise
            return None
        row=dict(row) if row else None
    else:
        try:row=one(sql,(owner_id,study_id))
        except sqlite3.OperationalError as exc:
            if 'no such table' not in str(exc):raise
            return None
    if row:
        row['provenance']=json.loads(row.pop('provenance_json'))
    return row

def is_user_protein(owner_id, study_id, enzyme_id, db=None):
    lineage=user_lineage(owner_id,study_id,db)
    return bool(lineage and lineage['enzyme_id']==enzyme_id)

def target_study(run):
    """Origin stays immutable for session/run/tool-log audit and permissions."""
    context.require_study(run.owner_id,run.study_id)
    explicit=getattr(run,'active_study_id',None)
    if explicit:
        context.require_study(run.owner_id,explicit)
        return explicit
    try:
        row=one('''SELECT t.study_id FROM ringagent_session_targets t
            JOIN ringagent_runs r ON r.session_id=t.session_id
            WHERE r.id=? AND t.owner_id=? AND t.origin_study_id=?''',
            (run.run_id,run.owner_id,run.study_id))
    except sqlite3.OperationalError as exc:
        if 'no such table' not in str(exc):raise
        row=None
    identifier=row['study_id'] if row else run.study_id
    context.require_study(run.owner_id,identifier)
    return identifier

def set_target(run, identifier):
    context.require_study(run.owner_id,identifier)
    row=one('SELECT session_id FROM ringagent_runs WHERE id=? AND owner_id=? AND study_id=?',
            (run.run_id,run.owner_id,run.study_id))
    if not row:raise AppError('AGENT_RUN_NOT_FOUND','研究运行不存在',404)
    write('''INSERT INTO ringagent_session_targets VALUES(?,?,?,?,?)
        ON CONFLICT(session_id) DO UPDATE SET study_id=excluded.study_id,updated_at=excluded.updated_at''',
        (row['session_id'],run.owner_id,run.study_id,identifier,now()))
    run.active_study_id=identifier

async def once(run, name, payload, operation):
    """Durable at-most-once dispatch; uncertain actions are never blindly replayed."""
    target=target_study(run)
    content=encode({'action':name,'study_id':target,'input':payload})
    digest=hashlib.sha256(content.encode()).hexdigest()
    supplied=payload.get('idempotency_key')
    key=(name+':'+supplied) if supplied else (run.run_id+':'+digest)
    identifier=uid()
    with closing(get_db()) as db:
        db.execute('BEGIN IMMEDIATE')
        previous=db.execute('SELECT * FROM ringagent_actions WHERE owner_id=? AND origin_study_id=? AND idempotency_key=?',
            (run.owner_id,run.study_id,key)).fetchone()
        if previous:
            if previous['input_sha256']!=digest:raise AppError('ACTION_KEY_CONFLICT','操作标识已用于另一组输入',409)
            if previous['status']=='completed':return json.loads(previous['result_json'])
            raise AppError('ACTION_RECONCILIATION_REQUIRED','该操作已尝试，请先检查研究记录，不会重复写入',409)
        db.execute('INSERT INTO ringagent_actions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (identifier,run.owner_id,run.study_id,target,run.run_id,name,key,digest,'running',None,None,now(),None))
        db.commit()
    try:
        result=await operation()
        write('UPDATE ringagent_actions SET status=?,result_json=?,finished_at=? WHERE id=?',
              ('completed',encode(result),now(),identifier))
        return result
    except BaseException as exc:
        code=getattr(exc,'code','ACTION_INTERRUPTED' if not isinstance(exc,Exception) else 'ACTION_FAILED')
        write('UPDATE ringagent_actions SET status=?,error_code=?,finished_at=? WHERE id=?',('failed',code,now(),identifier))
        raise

def _sequence(text):
    sequence=''.join(text.split()).upper()
    if not re.fullmatch('[ACDEFGHIKLMNPQRSTVWYX]{1,30000}',sequence):
        raise AppError('SEQUENCE_INVALID','请提供1至30000个氨基酸的单条蛋白序列',422)
    return sequence

def _attachment_public(row):
    return {k:row[k] for k in ('id','filename','format','sha256','byte_count','created_at')} | {
        **json.loads(row['metadata_json']),'data_only':True}

def attachments(owner_id, study_id):
    context.require_study(owner_id,study_id)
    return [_attachment_public(row) for row in all_rows('SELECT * FROM ringagent_attachments WHERE owner_id=? AND study_id=? ORDER BY created_at DESC LIMIT 30',(owner_id,study_id))]

def attachment(owner_id, study_id, identifier):
    context.require_study(owner_id,study_id)
    row=one('SELECT * FROM ringagent_attachments WHERE owner_id=? AND study_id=? AND id=?',(owner_id,study_id,identifier))
    if not row:raise AppError('ATTACHMENT_NOT_FOUND','蛋白附件不属于当前研究',404)
    return row

def save_attachment(owner_id, study_id, filename, raw):
    context.require_study(owner_id,study_id)
    suffix=Path(filename or '').suffix.lower()
    formats={'.pdb':'pdb','.cif':'cif','.mmcif':'cif','.fasta':'fasta','.fa':'fasta','.faa':'fasta'}
    if suffix not in formats:raise AppError('STRUCTURE_FORMAT_INVALID','请选择PDB、mmCIF或单条FASTA蛋白文件',422)
    if not raw or len(raw)>min(settings.MAX_UPLOAD_BYTES,30_000_000):raise AppError('UPLOAD_TOO_LARGE','蛋白文件为空或超过30MB上限',413)
    format=formats[suffix];sha=hashlib.sha256(raw).hexdigest()
    existing=one('SELECT * FROM ringagent_attachments WHERE owner_id=? AND study_id=? AND sha256=? AND format=?',(owner_id,study_id,sha,format))
    if existing:return _attachment_public(existing)
    if shutil.disk_usage(settings.DATA_ROOT).free<settings.DISK_HARD_FLOOR_GB*1024**3+len(raw)+2_000_000:
        raise AppError('DISK_LOW','存储空间不足以接收该蛋白文件，请稍后重试',507)
    if format=='fasta':
        try:text=raw.decode('utf-8-sig')
        except UnicodeError as exc:raise AppError('SEQUENCE_INVALID','FASTA需为UTF-8文本',422) from exc
        lines=[line.strip() for line in text.splitlines() if line.strip()]
        if sum(line.startswith('>') for line in lines)>1 or any(line.startswith('>') for line in lines[1:]):
            raise AppError('SEQUENCE_INVALID','每个附件请只包含一条蛋白序列',422)
        sequence=_sequence(''.join(line for line in lines if not line.startswith('>')))
        metadata={'sequence':sequence,'sequence_length':len(sequence),'chains':[],'components':[]}
    else:
        # Only gemmi parses coordinates, exactly as in the normal structure flow.
        with tempfile.TemporaryDirectory(prefix='ringagent-parse-') as temp:
            path=Path(temp)/('coordinates.'+format);path.write_bytes(raw)
            mapping=structures.parse_coordinates(path)
        metadata={'chains':mapping['chains'],'components':mapping['components'],'model_count':mapping['model_count'],
                  'sequence_length':max(len(c['sequence']) for c in mapping['chains'])}
    identifier=uid();path=settings.DATA_ROOT/'cache/agent'/owner_id/study_id/(identifier+'.'+format)
    path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
    name=re.sub(r'[\x00-\x1f\x7f]','',str(filename).replace('\\','/').split('/')[-1])[:160]
    write('INSERT OR IGNORE INTO ringagent_attachments VALUES(?,?,?,?,?,?,?,?,?,?)',
          (identifier,owner_id,study_id,name,format,str(path.relative_to(settings.DATA_ROOT)),sha,len(raw),encode(metadata),now()))
    saved=one('SELECT * FROM ringagent_attachments WHERE owner_id=? AND study_id=? AND sha256=? AND format=?',(owner_id,study_id,sha,format))
    if saved['id']!=identifier:path.unlink(missing_ok=True)
    return _attachment_public(saved)

async def search_proteins(owner_id, study_id, query):
    context.require_study(owner_id,study_id)
    query=query.strip()
    if not 1<=len(query)<=500:raise AppError('QUERY_INVALID','请输入蛋白名称或UniProt编号',422)
    accession=query.upper()
    if re.fullmatch(r'(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})',accession):
        entries=[await fetch_json('https://rest.uniprot.org/uniprotkb/'+accession+'.json')]
    else:
        response=await fetch_json('https://rest.uniprot.org/uniprotkb/search?'+urlencode({'query':query,'format':'json','size':8}))
        entries=response.get('results',[])
    values=[]
    for entry in entries:
        value=science.save_uniprot_enzyme(entry,[],'user protein search; no inferred reaction',None)
        if value:
            values.append(value)
            write('INSERT OR REPLACE INTO ringagent_protein_candidates VALUES(?,?,?,?)',(owner_id,study_id,value['id'],now()))
    return {'enzymes':values,'source':'UniProt','reaction_inferred':False}

def attach_protein(run, args):
    study_id=target_study(run);owner=run.owner_id
    current=context.get_context(owner,study_id)
    if current['revision']!=args.expected_revision:raise AppError('CONTEXT_CONFLICT','研究已更新，请重新载入上下文',409)
    ligand=one('SELECT * FROM compounds WHERE id=?',(args.ligand_id,))
    if not ligand or not ligand.get('smiles'):raise AppError('LIGAND_IDENTITY_REQUIRED','请先检索并明确选择具有化学结构的目标配体',422)
    if bool(args.attachment_id)==bool(args.enzyme_id):raise AppError('INPUT_INVALID','请选择一个附件或一个已检索蛋白',422)
    coordinate=None;attachment_id=None;sequence_chain=None
    if args.attachment_id:
        # Attachment belongs to the run origin (upload surface) or active study.
        row=one('SELECT * FROM ringagent_attachments WHERE id=? AND owner_id=? AND study_id IN (?,?)',
                (args.attachment_id,owner,study_id,run.study_id))
        if not row:raise AppError('ATTACHMENT_NOT_FOUND','蛋白附件不属于本次研究',404)
        metadata=json.loads(row['metadata_json']);attachment_id=row['id']
        if row['format']=='fasta':sequence=metadata['sequence']
        else:
            chains=metadata['chains']
            selected=next((c for c in chains if c['id']==args.chain),None)
            if not selected and len(chains)==1 and not args.chain:selected=chains[0]
            if not selected:raise AppError('CHAIN_REQUIRED','多链结构请明确指定代表蛋白序列的链',422)
            sequence=_sequence(selected['sequence']);coordinate=row;sequence_chain=selected['id']
        enzyme_id='user_'+hashlib.sha256((owner+':'+row['id']+':'+sequence).encode()).hexdigest()[:32]
        provenance={'type':'user_defined_protein','attachment_id':row['id'],'sha256':row['sha256'],
                    'sequence_basis':'uploaded_fasta' if row['format']=='fasta' else 'observed_coordinate_chain',
                    'sequence_chain':sequence_chain,'source_reaction_id':None,'source_database':None}
        write('INSERT OR IGNORE INTO enzymes VALUES(?,?,?,?,?,?,?)',
              (enzyme_id,'USER-'+enzyme_id[5:],args.protein_name or 'User-supplied protein','User-defined',sequence,None,encode({'lineage':provenance})))
    else:
        if not one('SELECT 1 FROM ringagent_protein_candidates WHERE owner_id=? AND study_id IN (?,?) AND enzyme_id=?',(owner,study_id,run.study_id,args.enzyme_id)):
            raise AppError('ENZYME_NOT_FOUND','请先在本研究中检索该蛋白',404)
        enzyme_id=args.enzyme_id;protein=structures.enzyme(enzyme_id)
        provenance={'type':'user_defined_protein','selection_basis':'user selected independent protein',
                    'protein_source':'UniProt','source_url':protein['source_url'],'source_reaction_id':None}
    # The context service commits lineage and the selection version together.
    # This is a separate lineage, never a fake curated PMN/Rhea pathway or reaction.
    patch={'selected_route_id':None,'terminal_reaction_id':None,'enzyme_id':enzyme_id}
    if coordinate:
        path=(settings.DATA_ROOT/coordinate['relative_path']).resolve()
        if not path.is_relative_to(settings.DATA_ROOT.resolve()) or not path.is_file():raise AppError('ATTACHMENT_NOT_FOUND','蛋白文件不可用',404)
        if hashlib.sha256(path.read_bytes()).hexdigest()!=coordinate['sha256']:raise AppError('ATTACHMENT_CHANGED','蛋白文件完整性检查失败',409)
        structure=structures.save_structure(owner,enzyme_id,path.read_bytes(),'user_upload',coordinate['filename'],scope='pending_review',format=coordinate['format'])
        patch['structure_id']=structure['id']
    result=context.update_context(owner,study_id,patch,args.expected_revision,'agent_user_protein_imported',
        user_lineage={'enzyme_id':enzyme_id,'attachment_id':attachment_id,'ligand_id':args.ligand_id,'provenance':provenance})
    return {'context':result,'lineage':provenance,'executed':True,'gpu_submitted':False}
