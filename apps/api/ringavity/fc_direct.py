"""Pluggable HTTP compute transport (local worker container or remote GPU node); persistent receipts prevent duplicate billing.

Only the dedicated existing scheduler blocks on this request. The FastAPI worker
continues serving task states. No model, GPU library or OSS is installed locally.
"""
from contextlib import closing
import hashlib,json,os,re,secrets,shutil,urllib.request,urllib.error,zipfile
from pathlib import Path
from . import settings
from .db import get_db,encode,now
from .queue import QueueError,SubmissionRejected,output_prefix,valid_task,RESULT_VALIDATOR

MAX_WIRE=30_000_000

def digest(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
 return h.hexdigest()

def atomic(path,value):
 temp=path.with_suffix('.next');temp.write_text(encode(value));os.replace(temp,path)

def verify(archive,task,expected):
 """Check identities, version, bounded member list and every hash before success."""
 if archive.stat().st_size>MAX_WIRE:raise ValueError('wire_limit')
 with zipfile.ZipFile(archive) as z:
  names=z.namelist();infos=z.infolist()
  if len(names)!=len(set(names)) or len(names)>1000 or sum(i.file_size for i in infos)>500_000_000:raise ValueError('member_limit')
  for i in infos:
   if '\\' in i.filename or ':' in i.filename or i.filename.startswith('/') or any(p in ('','.','..') for p in i.filename.split('/')):raise ValueError('unsafe_path')
   if (i.external_attr>>16)&0o170000==0o120000:raise ValueError('symlink')
  def metadata(name):
   if z.getinfo(name).file_size>2_000_000:raise ValueError('manifest_limit')
   return json.loads(z.read(name))
  transfer=metadata('transfer.json');prefix=output_prefix(task)
  if transfer.get('schema_version')!='direct-1.0' or not transfer.get('manifest_path','').startswith(prefix):raise ValueError('transfer_invalid')
  manifest=metadata(transfer['manifest_path'])
  for value in (transfer,manifest):
   if any(value.get(k)!=task[k] for k in ('job_id','attempt_id','input_sha256')):raise ValueError('identity_mismatch')
  if transfer.get('status')!='succeeded' or manifest.get('status')!='succeeded':
   return {'status':'failed','error_code':str(manifest.get('code','FC_WORKER_FAILED'))[:100]}
  if transfer['manifest_path']!=prefix+'result.sealed.json' or not RESULT_VALIDATOR.is_valid(manifest):raise ValueError('seal_invalid')
  if expected and manifest.get('image_digest')!=expected:raise ValueError('image_digest_mismatch')
  allowed={'transfer.json',transfer['manifest_path']};ids=set()
  for item in manifest['artifacts']:
   key=item['object_key']
   if not key.startswith(prefix+'artifacts/') or key in allowed or item['artifact_id'] in ids:raise ValueError('artifact_identity')
   if z.getinfo(key).file_size!=item['bytes'] or item['bytes']>100_000_000:raise ValueError('artifact_size')
   ids.add(item['artifact_id']);allowed.add(key);h=hashlib.sha256()
   with z.open(key) as f:
    for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
   if h.hexdigest()!=item['sha256']:raise ValueError('artifact_hash')
  if set(names)!=allowed or any(p['artifact_id'] not in ids for p in manifest['pose_summaries']):raise ValueError('member_reference')
  return {'status':'succeeded','seal':manifest}

class DirectProvider:
 def __init__(self):
  self.url=(os.environ.get('RINGAVITY_WORKER_URL') or os.environ.get('RINGAVITY_FC_HTTP_URL') or '').rstrip('/')
  self.token=(os.environ.get('RINGAVITY_WORKER_TOKEN') or os.environ.get('RINGAVITY_FC_HTTP_TOKEN') or '')
  self.expected=(os.environ.get('RINGAVITY_WORKER_IMAGE_DIGEST') or os.environ.get('RINGAVITY_FC_IMAGE_DIGEST') or '').strip()
  self.ready=bool(self.token and re.fullmatch(r'https?://[A-Za-z0-9._:-]+(?:/.*)?',self.url))

 def folder(self,task):
  # IDs validated before any path is used, including after a service restart.
  if not valid_task(task) or task['schema_version']!='direct-1.0':raise SubmissionRejected('direct_task_required')
  path=settings.DATA_ROOT/'fc-transfers'/task['job_id']/task['attempt_id'];path.mkdir(parents=True,exist_ok=True)
  return path

 def submit(self,task):
  if not self.ready:raise SubmissionRejected('FC_NOT_CONFIGURED')
  folder=self.folder(task);receipt=folder/'receipt.json'
  if receipt.exists():raise TimeoutError('existing_attempt_requires_reconciliation')
  # Bound collection headroom above the user's configured 3 GiB floor.
  if shutil.disk_usage(settings.DATA_ROOT).free<int(settings.DISK_HARD_FLOOR_GB*1024**3)+100_000_000:raise SubmissionRejected('storage_floor')
  with closing(get_db()) as db:
   owner=db.execute('SELECT owner_id FROM jobs WHERE id=?',(task['job_id'],)).fetchone()
   if not owner:raise SubmissionRejected('job_missing')
   sources=[]
   for entity in [*task['receptors'],task['ligand']]:
    item=entity['file'];row=db.execute('SELECT * FROM files WHERE id=? AND owner_id=?',(item['artifact_id'],owner['owner_id'])).fetchone()
    if not row:raise SubmissionRejected('input_not_owned')
    path=(settings.DATA_ROOT/row['relative_path']).resolve()
    if not path.is_relative_to(settings.DATA_ROOT.resolve()) or path.is_symlink() or not path.is_file() or path.stat().st_size!=item['bytes'] or digest(path)!=item['sha256']:raise SubmissionRejected('input_integrity')
    sources.append((item['path'],path))
  request_path=folder/'request.zip'
  with zipfile.ZipFile(request_path,'x',zipfile.ZIP_DEFLATED) as z:
   z.writestr('job.json',json.dumps(task,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False))
   for name,path in sources:z.write(path,name)
  if request_path.stat().st_size>MAX_WIRE:raise SubmissionRejected('request_limit')
  # Write before network I/O; a crash/disconnect must never silently pay twice.
  atomic(receipt,{'status':'submitted','started_at':now(),'automatic_retries':0,'expected_image_digest':self.expected})
  progress_key=secrets.token_hex(32)
  progress_url=os.environ.get('RINGAVITY_PROGRESS_CALLBACK_URL', settings.PUBLIC_BASE_URL + '/api/v1/internal/job-progress').strip()
  with closing(get_db()) as db:
   db.execute('UPDATE jobs SET progress_key=?,progress_json=?,updated_at=? WHERE id=?',(
    progress_key,
    encode({'stage':'submitted','stage_label':'已提交至云端计算节点','percent':2.0,'detail':'等待计算环境就绪','metrics':{},'updated_at':now()}),
    now(),task['job_id']))
   db.commit()
  req_headers={'Authorization':'Bearer '+self.token,'Content-Type':'application/zip','X-Fc-Invocation-Type':'Sync'}
  if progress_url:
   req_headers['X-Ringavity-Progress-Url']=progress_url
   req_headers['X-Ringavity-Progress-Key']=progress_key
  request=urllib.request.Request(self.url+'/v1/dock',method='POST',data=request_path.read_bytes(),headers=req_headers)
  response_path=folder/'response.zip'
  try:
   try:response=urllib.request.urlopen(request,timeout=3700)
   except urllib.error.HTTPError as error:response=error
   request_id=response.headers.get('x-fc-request-id');code=response.code
   with response,response_path.open('xb') as out:
    size=0
    while chunk:=response.read(1024*1024):
     size+=len(chunk)
     if size>MAX_WIRE:raise ValueError('response_limit')
     out.write(chunk)
    out.flush();os.fsync(out.fileno())
   if not zipfile.is_zipfile(response_path):
    if code in (400,401,403,413,422):
     atomic(receipt,{'status':'failed','error_code':'FC_REQUEST_REJECTED','http':code,'request_id':request_id});return
    raise ValueError('response_not_zip')
   result=verify(response_path,task,self.expected)
   if result['status']=='succeeded':atomic(folder/'result.sealed.json',result['seal'])
   atomic(receipt,{'status':result['status'],'error_code':result.get('error_code'),'request_id':request_id,'finished_at':now(),'expected_image_digest':self.expected})
  except Exception as error:
   atomic(receipt,{'status':'unknown','error_type':type(error).__name__,'finished_at':now(),'expected_image_digest':self.expected})
   raise

 def inspect(self,task,fc_task_id):
  folder=self.folder(task);receipt=folder/'receipt.json'
  if not receipt.exists():return 'unknown'
  recorded=json.loads(receipt.read_text());status=recorded['status']
  expected=recorded.get('expected_image_digest',self.expected)
  if status=='succeeded':
   # Recheck saved wire evidence after restart; never make another paid request.
   result=verify(folder/'response.zip',task,expected)
   return result['status']
  if status=='unknown' and (folder/'response.zip').is_file():
   # A complete response can outlive a process/receipt interruption. Recover
   # only after all identities, pinned version, member sizes and hashes pass.
   # This branch performs no network request and never resubmits a task.
   try:result=verify(folder/'response.zip',task,expected)
   except (ValueError,KeyError,OSError,zipfile.BadZipFile):return 'unknown'
   if result['status']=='succeeded':atomic(folder/'result.sealed.json',result['seal'])
   atomic(receipt,{**recorded,'status':result['status'],'error_code':result.get('error_code'),'recovered_at':now(),'recovery_source':'verified_existing_response'})
   return result['status']
  return 'failed' if status=='failed' else 'unknown'

 def sealed_result(self,task):
  path=self.folder(task)/'result.sealed.json'
  return json.loads(path.read_text()) if path.is_file() else None

 def download(self,task,object_key,destination,max_bytes):
  if not object_key.startswith(output_prefix(task)+'artifacts/'):raise ValueError('artifact_scope')
  with zipfile.ZipFile(self.folder(task)/'response.zip') as z,z.open(object_key) as source,destination.open('wb') as out:
   count=0
   while chunk:=source.read(1024*1024):
    count+=len(chunk)
    if count>max_bytes:raise ValueError('artifact_limit')
    out.write(chunk)

 def cancel(self,task,fc_task_id):
  # HTTP disconnect is not proof of cancellation. Keep global slot until sealed.
  return None

def create():return DirectProvider()
