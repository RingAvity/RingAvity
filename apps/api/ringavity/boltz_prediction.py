"""Official Boltz only: priced confirmation, durable submission and local results.

Predictions are not docking tasks. Both use SQLite, with their own single-active
work slot. A known prediction ID is always retrieved, never submitted again.
"""
from contextlib import closing
from decimal import Decimal, InvalidOperation
import hashlib,json,logging,math,os,re,shutil,time
from pathlib import Path
from threading import Lock
from . import settings,context,structures
from .db import get_db,one,all_rows,write,encode,now,uid
from .errors import AppError

SCHEMA='''CREATE TABLE IF NOT EXISTS boltz_predictions(
 id TEXT PRIMARY KEY,owner_id TEXT NOT NULL,study_id TEXT NOT NULL REFERENCES studies(id),variant_id TEXT,
 enzyme_id TEXT NOT NULL,context_revision INTEGER NOT NULL,sequence_sha256 TEXT NOT NULL,input_sha256 TEXT NOT NULL,
 model TEXT NOT NULL,input_json TEXT NOT NULL,estimated_cost_usd TEXT NOT NULL,status TEXT NOT NULL,
 prediction_id TEXT UNIQUE,idempotency_key TEXT NOT NULL UNIQUE,structure_id TEXT,metrics_json TEXT NOT NULL DEFAULT '{}',
 result_json TEXT NOT NULL DEFAULT '{}',error_code TEXT,confirmed_at TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS boltz_owner_study ON boltz_predictions(owner_id,study_id,created_at);
CREATE UNIQUE INDEX IF NOT EXISTS boltz_one_submission ON boltz_predictions((1)) WHERE status='submitting';
'''
ACTIVE=('queued','submitting','submitted','running','downloading','reconciling')
_tick_lock=Lock()
_request_lock=Lock()
_log=logging.getLogger(__name__)

def ensure_schema():
 with closing(get_db()) as db:db.executescript(SCHEMA);db.commit()

def configured():return bool(os.environ.get('BOLTZ_API_KEY'))
def client():
 from boltz_api import Boltz
 base=os.environ.get('BOLTZ_BASE_URL','https://api.boltz.bio').rstrip('/')
 if base!='https://api.boltz.bio':raise AppError('BOLTZ_CONFIG_INVALID','结构预测官方地址配置不符',503)
 if not configured():raise AppError('BOLTZ_NOT_CONFIGURED','结构预测密钥尚未配置',503)
 return Boltz(api_key=os.environ['BOLTZ_API_KEY'],base_url=base,timeout=45,max_retries=0)

def public(row):
 value={k:row[k] for k in ('id','study_id','variant_id','enzyme_id','model','status','prediction_id','estimated_cost_usd','structure_id','error_code','created_at','updated_at')}
 value['metrics']=json.loads(row['metrics_json']);value['result']=json.loads(row['result_json'])
 protein=one('SELECT accession,name FROM enzymes WHERE id=?',(row['enzyme_id'],))
 value['enzyme_accession']=protein['accession'] if protein else None
 value['enzyme_name']=protein['name'] if protein else None
 value['result'].pop('original_cif_path',None)
 if not value['prediction_id']:value['prediction_id']=value['result'].get('cached_prediction_id')
 if row['structure_id']:value['structure']=structures.public_structure(row['owner_id'],row['structure_id'])
 return value

def get(owner,study_id,identifier):
 context.require_study(owner,study_id);row=one('SELECT * FROM boltz_predictions WHERE id=? AND owner_id=? AND study_id=?',(identifier,owner,study_id))
 if not row:raise AppError('PREDICTION_NOT_FOUND','未找到结构预测任务',404)
 return public(row)

def listing(owner,study_id):
 context.require_study(owner,study_id)
 return [public(row) for row in all_rows('SELECT * FROM boltz_predictions WHERE owner_id=? AND study_id=? ORDER BY created_at DESC LIMIT 100',(owner,study_id))]

CHAIN_POOL='ABCDEFGHIJKLMNOPQRSTUVWXYZ'
SMILES_PATTERN=re.compile(r'^[A-Za-z0-9@+\-\[\]\(\)\\\/=#$%\.\*:~]+$')
CCD_PATTERN=re.compile(r'^[A-Z0-9]{1,5}$')

def normalize_boltz_ligands(ligands):
 if not ligands:return []
 if not isinstance(ligands,list) or len(ligands)>8:raise AppError('INPUT_INVALID','配体列表最多支持8个条目',422)
 out=[]
 for item in ligands:
  if isinstance(item,str):item={'smiles':item}
  if not isinstance(item,dict):raise AppError('INPUT_INVALID','配体格式无效',422)
  smiles=item.get('smiles');ccd=item.get('ccd');count=item.get('count',1)
  if bool(smiles)==bool(ccd):raise AppError('INPUT_INVALID','每个配体必须且仅能指定 smiles 或 ccd 之一',422)
  if type(count) is not int or not 1<=count<=8:raise AppError('INPUT_INVALID','配体拷贝数需在1至8之间',422)
  entry={'count':count}
  if item.get('name'):entry['name']=str(item['name'])[:120]
  if smiles:
   s=str(smiles).strip()
   if not 1<=len(s)<=2000 or not SMILES_PATTERN.fullmatch(s):raise AppError('INPUT_INVALID','配体 SMILES 格式无效',422)
   entry['smiles']=s
  else:
   c=str(ccd).strip().upper()
   if not CCD_PATTERN.fullmatch(c):raise AppError('INPUT_INVALID','配体 CCD 编码格式无效',422)
   entry['ccd']=c
  out.append(entry)
 return out

def build_boltz_input(sequence,*,oligomer_count=1,ligands=None,num_samples=1):
 """Construct Boltz-2.1 prediction payload. Default single-chain output stays byte-identical."""
 if type(oligomer_count) is not int or not 1<=oligomer_count<=8:raise AppError('INPUT_INVALID','寡聚体拷贝数需在1至8之间',422)
 if type(num_samples) is not int or not 1<=num_samples<=5:raise AppError('INPUT_INVALID','采样数需在1至5之间',422)
 norm_ligands=normalize_boltz_ligands(ligands)
 protein_chains=list(CHAIN_POOL[:oligomer_count])
 entities=[{'type':'protein','value':sequence,'chain_ids':protein_chains}]
 cursor=oligomer_count
 for lig in norm_ligands:
  count=lig['count']
  if cursor+count>len(CHAIN_POOL):raise AppError('INPUT_INVALID','复合物总链数超出上限',422)
  lig_chains=list(CHAIN_POOL[cursor:cursor+count]);cursor+=count
  entity={'type':'ligand','chain_ids':lig_chains}
  if 'smiles' in lig:entity['smiles']=lig['smiles']
  else:entity['ccd']=lig['ccd']
  entities.append(entity)
 return {'entities':entities,'num_samples':num_samples}

def validated_sequence(owner,study_id,variant_id=None):
 current=context.get_context(owner,study_id)
 if not current['enzyme_id']:raise AppError('ENZYME_NOT_FOUND','请先选择研究酶',422)
 protein=structures.enzyme(current['enzyme_id']);sequence=protein['sequence']
 if variant_id:
  variant=one('SELECT v.* FROM variants v JOIN study_variants sv ON sv.variant_id=v.id WHERE v.id=? AND v.owner_id=? AND sv.study_id=?',(variant_id,owner,study_id))
  if not variant or variant['enzyme_id']!=current['enzyme_id']:raise AppError('VARIANT_NOT_FOUND','变体与当前研究蛋白不匹配',422)
  mutations,truncation=structures.parse_variant_spec(variant['mutations_json'])
  try:
   rebuilt,_,_=structures.build_variant_sequence(sequence,mutations,truncation)
  except AppError as exc:
   if exc.code=='MUTATION_WT_MISMATCH':raise AppError('MUTATION_WT_MISMATCH','WT序列与变体版本不符',409) from exc
   raise
  if rebuilt!=variant['sequence']:raise AppError('SEQUENCE_INVALID','变体序列校验失败',422)
  sequence=rebuilt
 if not re.fullmatch('[ACDEFGHIKLMNPQRSTVWY]{10,3000}',sequence):raise AppError('SEQUENCE_INVALID','预测需10至3000个标准氨基酸',422)
 return current,sequence

def _create_plan(owner,study_id,variant_id,current,sequence,model,input,digest,price,status='estimated',metadata=None):
 identifier=uid();stamp=now()
 details={'reference_wt_structure_id':current.get('structure_id'),**(metadata or {})}
 with closing(get_db()) as db:
  db.execute('INSERT INTO boltz_predictions(id,owner_id,study_id,variant_id,enzyme_id,context_revision,sequence_sha256,input_sha256,model,input_json,estimated_cost_usd,status,idempotency_key,result_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
   (identifier,owner,study_id,variant_id,current['enzyme_id'],current['revision'],hashlib.sha256(sequence.encode()).hexdigest(),digest,model,encode(input),price,status,'ringavity-'+identifier,encode(details),stamp,stamp));db.commit()
 return one('SELECT * FROM boltz_predictions WHERE id=?',(identifier,))

def estimate(owner,study_id,variant_id=None,*,oligomer_count=1,ligands=None):
 current,sequence=validated_sequence(owner,study_id,variant_id)
 model=os.environ.get('BOLTZ_MODEL','boltz-2.1')
 if model!='boltz-2.1':raise AppError('BOLTZ_CONFIG_INVALID','本版本只接入boltz-2.1',503)
 input=build_boltz_input(sequence,oligomer_count=oligomer_count,ligands=ligands,num_samples=1)
 digest=hashlib.sha256(encode({'model':model,'input':input}).encode()).hexdigest()
 cached=one("SELECT * FROM boltz_predictions WHERE owner_id=? AND input_sha256=? AND status='succeeded' ORDER BY created_at DESC LIMIT 1",(owner,digest))
 if cached:
  # A cache reuse is itself a durable Study record, not an in-memory rewrite of
  # the original task's study_id. Re-parse/re-align the local coordinates for the
  # destination protein/variant and preserve the real originating prediction ID.
  details=json.loads(cached['result_json'])
  source=one('SELECT * FROM structures WHERE id=? AND owner_id=?',(cached['structure_id'],owner))
  if not source:raise AppError('PREDICTION_CACHE_MISSING','已存预测的结构文件需要恢复',409)
  source_path=settings.DATA_ROOT/(details.get('original_cif_path') or source['local_path'])
  if not source_path.is_file() or not source_path.resolve().is_relative_to(settings.DATA_ROOT.resolve()):raise AppError('PREDICTION_CACHE_MISSING','已存预测的结构文件需要恢复',409)
  expected_sha=details.get('original_cif_sha256') if details.get('original_cif_path') else source['sha256']
  if expected_sha and hashlib.sha256(source_path.read_bytes()).hexdigest()!=expected_sha:raise AppError('PREDICTION_CACHE_INVALID','已存预测结构校验未通过',409)
  actual_id=cached['prediction_id'] or details.get('cached_prediction_id')
  if cached['study_id']==study_id and cached['variant_id']==variant_id and cached['enzyme_id']==current['enzyme_id'] and details.get('reference_wt_structure_id')==current.get('structure_id'):
   return {'cached':True,'prediction':public(cached),'estimated_cost_usd':'0','input_sha256':digest,'num_samples':1,'requires_confirmation':False}
  # This is local materialization, not a remotely submitted prediction. Keep it
  # out of the paid scheduler's states even if a polling tick overlaps this call.
  row=_create_plan(owner,study_id,variant_id,current,sequence,model,input,digest,'0','cache_linking',{'cached_from_id':cached['id'],'cached_prediction_id':actual_id})
  try:save_result(row,source_path.parent,source_path=source_path,metrics=json.loads(cached['metrics_json']))
  except AppError as error:_status(row['id'],'failed',error_code=error.code);raise
  return {'cached':True,'prediction':get(owner,study_id,row['id']),'estimated_cost_usd':'0','input_sha256':digest,'num_samples':1,'requires_confirmation':False}
 try:
  with client() as api:cost=api.predictions.structure_and_binding.estimate_cost(model=model,input=input)
 except AppError:raise
 except Exception as error:raise AppError('BOLTZ_ESTIMATE_FAILED','官方费用估算未完成',502) from error
 price=str(cost.estimated_cost_usd)
 try:valid_price=Decimal(price).is_finite() and Decimal(price)>=0
 except InvalidOperation:valid_price=False
 if not valid_price:raise AppError('BOLTZ_ESTIMATE_INVALID','费用估算无效',502)
 row=_create_plan(owner,study_id,variant_id,current,sequence,model,input,digest,price)
 return {'cached':False,'prediction':get(owner,study_id,row['id']),'estimated_cost_usd':price,'input_sha256':digest,'num_samples':1,'requires_confirmation':True}

def confirm(owner,study_id,identifier,price,confirmed):
 context.require_study(owner,study_id)
 existing=one('SELECT * FROM boltz_predictions WHERE id=? AND owner_id=? AND study_id=?',(identifier,owner,study_id))
 if not existing:raise AppError('PREDICTION_NOT_FOUND','未找到预测计划',404)
 if confirmed is not True or str(price)!=existing['estimated_cost_usd']:raise AppError('CONFIRMATION_REQUIRED','请确认展示的预测费用和任务',422)
 if existing['status']!='estimated':return get(owner,study_id,identifier)
 current,sequence=validated_sequence(owner,study_id,existing['variant_id'])
 with closing(get_db()) as db:
  db.execute('BEGIN IMMEDIATE');row=db.execute('SELECT * FROM boltz_predictions WHERE id=? AND owner_id=? AND study_id=?',(identifier,owner,study_id)).fetchone()
  if not row:raise AppError('PREDICTION_NOT_FOUND','未找到预测计划',404)
  if confirmed is not True or str(price)!=row['estimated_cost_usd']:raise AppError('CONFIRMATION_REQUIRED','请确认展示的预测费用和任务',422)
  if row['status']=='estimated':
   revision=db.execute('SELECT revision FROM study_contexts WHERE study_id=?',(study_id,)).fetchone()
   if current['revision']!=row['context_revision'] or not revision or revision[0]!=row['context_revision'] or hashlib.sha256(sequence.encode()).hexdigest()!=row['sequence_sha256']:raise AppError('CONTEXT_CONFLICT','研究已变化，请重新估算',409)
   if time.time()-__import__('datetime').datetime.fromisoformat(row['created_at']).timestamp()>1800:raise AppError('ESTIMATE_EXPIRED','费用估算已过期，请重新获取',409)
   db.execute('UPDATE boltz_predictions SET status=?,confirmed_at=?,updated_at=? WHERE id=?',('queued',now(),now(),identifier))
  db.commit()
 return get(owner,study_id,identifier)


def predict(owner,study_id,variant_id=None,*,oligomer_count=1,ligands=None):
 """An explicit Predict click authorizes one task, not a second payment dialog.

 Keep the real official quote and sequence/revision checks on the server. A
 repeated click returns an existing active task; it never enqueues it twice.
 The API runs one process; the lock also serializes thread-pool requests.
 """
 with _request_lock:
  current,sequence=validated_sequence(owner,study_id,variant_id)
  model=os.environ.get('BOLTZ_MODEL','boltz-2.1')
  input_payload=build_boltz_input(sequence,oligomer_count=oligomer_count,ligands=ligands,num_samples=1)
  digest=hashlib.sha256(encode({'model':model,'input':input_payload}).encode()).hexdigest()
  active=one("SELECT * FROM boltz_predictions WHERE owner_id=? AND study_id=? AND enzyme_id=? AND input_sha256=? AND model=? AND variant_id IS ? AND status IN ('queued','submitting','submitted','running','downloading','reconciling') ORDER BY created_at DESC LIMIT 1",
   (owner,study_id,current['enzyme_id'],digest,model,variant_id))
  if active:return public(active)
  quote=estimate(owner,study_id,variant_id,oligomer_count=oligomer_count,ligands=ligands)
  if quote['cached']:return quote['prediction']
  return confirm(owner,study_id,quote['prediction']['id'],quote['estimated_cost_usd'],True)

def _status(identifier,status,**fields):
 allowed={'prediction_id','structure_id','metrics_json','result_json','error_code'}
 assert set(fields)<=allowed
 with closing(get_db()) as db:
  db.execute('UPDATE boltz_predictions SET status=?,updated_at=?'+''.join(','+key+'=?' for key in fields)+' WHERE id=?',(status,now(),*fields.values(),identifier));db.commit()

def _sequence_positions(path,sequence,expected_protein_chains=1):
 import gemmi
 mapping=structures.parse_coordinates(path,sequence)
 model=gemmi.read_structure(str(path));model.setup_entities()
 if mapping['model_count']!=1 or len(mapping['chains'])!=expected_protein_chains or any(ch['sequence']!=sequence for ch in mapping['chains']):raise AppError('PREDICTION_SEQUENCE_MISMATCH','官方结果序列与提交序列不符',502)
 if any(not all(math.isfinite(v) for v in (a.pos.x,a.pos.y,a.pos.z)) for m in model for c in m for r in c for a in r):raise AppError('PREDICTION_COORDINATES_INVALID','官方结果含无效空间坐标',502)
 return model,mapping

def _coordinate_file(root,source_path=None):
 """Choose the downloaded original, never a prior locally aligned derivative."""
 root=Path(root).resolve();data_root=settings.DATA_ROOT.resolve()
 if not root.is_relative_to(data_root):raise AppError('PREDICTION_PATH_INVALID','结构结果目录无效',502)
 candidates=[Path(source_path)] if source_path else sorted(root.rglob('*.cif'),key=lambda p:(not p.name.endswith('_predicted.cif') and p.name!='sample_0.cif',str(p)))
 for path in candidates:
  resolved=path.resolve()
  if not resolved.is_relative_to(root) or path.name=='aligned-to-WT.cif':continue
  if path.is_symlink() or any(p.is_symlink() for p in path.parents if p.is_relative_to(root)):continue
  if path.is_file() and 0<path.stat().st_size<=30_000_000:return path
 raise AppError('PREDICTION_STRUCTURE_MISSING','官方结果中没有有效CIF结构',502)

def save_result(row,download_dir,prediction=None,source_path=None,metrics=None):
 import gemmi
 owner=row['owner_id'];parsed_input=json.loads(row['input_json']);protein_entity=parsed_input['entities'][0]
 sequence=protein_entity['value'];expected_chains=len(protein_entity.get('chain_ids') or ['A'])
 root=Path(download_dir).resolve();original=_coordinate_file(root,source_path)
 structure,mapping=_sequence_positions(original,sequence,expected_protein_chains=expected_chains)
 n_term_offset=0
 if row['variant_id']:
  var_row=one('SELECT mutations_json FROM variants WHERE id=? AND owner_id=?',(row['variant_id'],owner))
  if var_row:
   _,trunc=structures.parse_variant_spec(var_row['mutations_json']);n_term_offset=trunc['n_term_del']
 if metrics is None:
  output=prediction.output if prediction else None
  metrics=output.best_sample.metrics.model_dump(mode='json') if output and output.best_sample else {}
 for key,value in metrics.items():
  if value is not None and isinstance(value,(int,float)) and (not math.isfinite(value) or (key in ('structure_confidence','ptm','iptm','complex_plddt','complex_iplddt') and not 0<=value<=1)):
   raise AppError('PREDICTION_METRICS_INVALID','官方预测指标无效',502)
 previous=json.loads(row['result_json']);actual_id=row['prediction_id'] or previous.get('cached_prediction_id')
 metadata={**previous,'source':'Boltz official API','model':row['model'],'prediction_id':actual_id,'sequence_sha256':row['sequence_sha256'],'num_samples':1,'original_cif_path':str(original.relative_to(settings.DATA_ROOT.resolve()))}
 coordinates=original;scope='pending_review'
 # A rigid geometric alignment is not a new structure model. Keep original CIF
 # untouched and save an aligned copy with transform provenance for comparisons.
 if previous.get('reference_wt_structure_id'):
  wt=one('SELECT * FROM structures WHERE id=? AND owner_id=?',(previous['reference_wt_structure_id'],owner))
  if wt and not wt['variant_id'] and wt['enzyme_id']==row['enzyme_id']:
   wt_model=gemmi.read_structure(str(settings.DATA_ROOT/wt['local_path']));wm=json.loads(wt['chain_mapping_json'])
   def points(model,ma,offset=0):
    chain=ma['chains'][0]['id'];atoms={}
    for ch in model[0]:
     if ch.name==chain:
      for residue in ch:
       atom=residue.find_atom('CA','*')
       if atom:atoms[(residue.seqid.num,residue.seqid.icode.strip())]=atom.pos
    return {m['position_uniprot']+offset:atoms[(m['auth_seq_id'],m.get('insertion_code',''))] for m in ma['residue_mapping'].get(chain,[]) if (m['auth_seq_id'],m.get('insertion_code','')) in atoms}
   fixed=points(wt_model,wm);moving=points(structure,mapping,offset=n_term_offset);common=sorted(set(fixed)&set(moving))
   if len(common)>=20:
    fit=gemmi.superpose_positions([fixed[p] for p in common],[moving[p] for p in common])
    def transformed(position):
     vector=fit.transform.apply(position)
     return gemmi.Position(vector.x,vector.y,vector.z)
    differences=[{'position':p,'aligned_ca_distance_A':round(fixed[p].dist(transformed(moving[p])),4)} for p in common]
    for model in structure:
     for chain in model:
      for residue in chain:
       for atom in residue:atom.pos=transformed(atom.pos)
    # Derivatives live in this task's directory even when the source is a cached
    # result from a different Study. Never overwrite the source task's file.
    derivative_root=settings.DATA_ROOT/'boltz'/owner/row['id'];derivative_root.mkdir(parents=True,exist_ok=True)
    coordinates=derivative_root/'aligned-to-WT.cif';structure.make_mmcif_document().write_file(str(coordinates))
    metadata.update(reference_wt_structure_id=wt['id'],aligned_ca_rmsd_A=fit.rmsd,common_ca_count=len(common),per_residue_differences=differences,transform={'matrix':fit.transform.mat.tolist(),'translation':[fit.transform.vec.x,fit.transform.vec.y,fit.transform.vec.z]})
    scope='docking_eligible'
 if mapping['chains']:scope='docking_eligible'
 saved=structures.save_structure(owner,row['enzyme_id'],coordinates.read_bytes(),'boltz',actual_id,source_url='https://api.boltz.bio/',model_version=row['model'],scope=scope,variant_id=row['variant_id'],format='cif')
 metadata['original_cif_sha256']=hashlib.sha256(original.read_bytes()).hexdigest()
 with closing(get_db()) as db:
  db.execute('INSERT OR IGNORE INTO study_structures VALUES(?,?,?)',(row['study_id'],saved['id'],now()));db.commit()
 _status(row['id'],'succeeded',structure_id=saved['id'],metrics_json=encode(metrics),result_json=encode(metadata))

def tick():
 # The existing scheduler owns the cross-process flock. This guard additionally
 # prevents its polling callback from overlapping itself inside one process.
 if not _tick_lock.acquire(blocking=False):return
 try:_tick()
 finally:_tick_lock.release()

def _boltz_disk_floor_bytes():
 floor_gb=float(os.environ['DISK_HARD_FLOOR_GB']) if 'DISK_HARD_FLOOR_GB' in os.environ else 3.0
 return int(floor_gb*1024**3)+100_000_000

def _tick():
 ensure_schema()
 row=one("SELECT * FROM boltz_predictions WHERE status IN ('submitting','submitted','running','downloading','reconciling') ORDER BY created_at LIMIT 1")
 if row and row['status'] in ('submitting','reconciling') and not row['prediction_id']:
  if row['status']=='submitting':_status(row['id'],'reconciling',error_code='SUBMISSION_UNCONFIRMED')
  return
 if not row:
  with closing(get_db()) as db:
   db.execute('BEGIN IMMEDIATE')
   # Recheck under the write lock: another scheduler may have claimed a task
   # after the first SELECT. Uncertain paid submissions reserve the work slot.
   if db.execute("SELECT 1 FROM boltz_predictions WHERE status IN ('submitting','submitted','running','downloading','reconciling') LIMIT 1").fetchone():return
   queued=db.execute("SELECT * FROM boltz_predictions WHERE status='queued' ORDER BY confirmed_at LIMIT 1").fetchone()
   if not queued:return
   if shutil.disk_usage(settings.DATA_ROOT).free<_boltz_disk_floor_bytes():
    db.execute('UPDATE boltz_predictions SET error_code=?,updated_at=? WHERE id=?',('PREDICTION_DISK_LOW',now(),queued['id']));db.commit();return
   row=dict(queued);db.execute('UPDATE boltz_predictions SET status=?,updated_at=? WHERE id=?',('submitting',now(),row['id']));db.commit()
  try:
   with client() as api:prediction=api.predictions.structure_and_binding.start(model=row['model'],input=json.loads(row['input_json']),idempotency_key=row['idempotency_key'])
   if not isinstance(prediction.id,str) or not prediction.id:raise ValueError('Missing prediction ID')
   _status(row['id'],'submitted',prediction_id=prediction.id,error_code=None);return
  except AppError as error:
   # Local validation/configuration errors happened before an HTTP start call.
   _status(row['id'],'failed',error_code=error.code);return
  except Exception as error:
   # A rejected 4xx is definite, but timeout/connection failures are ambiguous.
   definite=getattr(error,'status_code',0) in (400,401,403,404,422,429)
   code='BOLTZ_SUBMIT_REJECTED' if definite else 'SUBMISSION_UNCONFIRMED'
   _log.warning('Boltz submit task=%s code=%s exception=%s',row['id'],code,type(error).__name__)
   _status(row['id'],'failed' if definite else 'reconciling',error_code=code);return
 try:
  with client() as api:
   prediction=api.predictions.structure_and_binding.retrieve(row['prediction_id'])
   if prediction.id!=row['prediction_id']:raise AppError('PREDICTION_ID_MISMATCH','官方预测记录编号不匹配',502)
   if prediction.status=='failed':_status(row['id'],'failed',error_code=prediction.error.code if prediction.error else 'BOLTZ_FAILED');return
   if prediction.status in ('pending','running'):_status(row['id'],'running' if prediction.status=='running' else 'submitted',error_code=None);return
   if prediction.status!='succeeded':raise AppError('PREDICTION_STATUS_INVALID','官方预测状态无效',502)
   _status(row['id'],'downloading')
   if shutil.disk_usage(settings.DATA_ROOT).free<_boltz_disk_floor_bytes():
    _status(row['id'],'downloading',error_code='PREDICTION_DISK_LOW');return
   output=api.experiments.download_results(id=row['prediction_id'],root_dir=str(settings.DATA_ROOT/'boltz'/row['owner_id']),name=row['id'],quiet=True)
   save_result(row,output,prediction)
 except AppError as error:_status(row['id'],'failed',error_code=error.code)
 except MemoryError:_status(row['id'],'failed',error_code='PREDICTION_MEMORY_LIMIT')
 except Exception as error:
  # Keep known prediction ID and the download state; retry retrieval/download,
  # never start. Source data retention is handled by immediate local archiving.
  if row.get('error_code')!='BOLTZ_RETRIEVE_RETRY':_log.warning('Boltz retrieve task=%s code=BOLTZ_RETRIEVE_RETRY exception=%s',row['id'],type(error).__name__)
  write('UPDATE boltz_predictions SET error_code=?,updated_at=? WHERE id=?',('BOLTZ_RETRIEVE_RETRY',now(),row['id']))
