"""Serially expand verified current PMN archives, verify, remove, then index.

Only the 583 selected PMN17 archives are eligible. Historical releases, user
data, backups and existing site code are outside the writable target set.
Each archive is retained until every expanded regular file is byte/hash checked
and a durable extraction receipt has been committed. No recursive delete.
"""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
import hashlib,json,os
from pathlib import Path,PurePosixPath
import re,shutil,subprocess,sys,tarfile,time
from import_pmn_release import namespace,imported

RELEASE='PMN17_December2025';FLOOR=3*1024**3;CHUNK=1024**2
def stamp():return datetime.now(timezone.utc).isoformat()
def read(path):return json.loads(path.read_text(encoding='utf-8'))
def atomic(path,data):
 path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_name(path.name+'.next')
 with tmp.open('w',encoding='utf-8') as output:
  json.dump(data,output,ensure_ascii=False,indent=2);output.flush();os.fsync(output.fileno())
 tmp.chmod(0o600);os.replace(tmp,path)
def digest(path):
 h=hashlib.sha256()
 with path.open('rb') as source:
  for chunk in iter(lambda:source.read(CHUNK),b''):h.update(chunk)
 return h.hexdigest()
def bounded(root,relative):
 if '\\' in relative or ':' in relative or '\x00' in relative:raise ValueError('UNSAFE_MEMBER_PATH')
 part=PurePosixPath(relative)
 if part.is_absolute() or '..' in part.parts:raise ValueError('UNSAFE_MEMBER_PATH')
 path=root.joinpath(*part.parts)
 if not path.resolve().is_relative_to(root.resolve()):raise ValueError('MEMBER_ESCAPES_ROOT')
 for parent in (path,*path.parents):
  if parent==root.parent:break
  if parent.is_symlink():raise ValueError('SYMLINK_IN_MEMBER_PATH')
 return path
def check_member(member):
 if not member.isdir() and not member.isfile():raise ValueError('NON_REGULAR_TAR_MEMBER')
 if member.name.endswith('.pmn-writing'):raise ValueError('RESERVED_STAGING_SUFFIX')
 if member.size<0 or member.size>2*1024**3:raise ValueError('TAR_MEMBER_SIZE_BOUND')
def inspect(path):
 files={};directories=[];total=0;members=0
 with tarfile.open(path,'r|*') as source:
  for member in source:
   members+=1
   if members>100000:raise ValueError('TAR_MEMBER_COUNT_BOUND')
   check_member(member);bounded(Path('/validated-pmn-member-root'),member.name)
   if member.isdir():directories.append(member.name);continue
   if member.name in files:raise ValueError('DUPLICATE_TAR_FILE')
   files[member.name]=member.size;total+=member.size
   if total>40*1024**3:raise ValueError('TAR_EXPANSION_SIZE_BOUND')
 return {'member_count':members,'regular_file_count':len(files),'expanded_bytes':total,'files':files,'directories':directories}
def verify_tree(directory,manifest):
 if directory.is_symlink() or not directory.is_dir():raise ValueError('EXTRACTION_ROOT_INVALID')
 expected={str(PurePosixPath(item['path'])) for item in manifest['files']}
 observed=set()
 for root,dirs,files in os.walk(directory,followlinks=False):
  for name in dirs:
   if (Path(root)/name).is_symlink():raise ValueError('EXTRACTED_SYMLINK')
  for name in files:
   item=Path(root)/name
   if item.is_symlink() or not item.is_file():raise ValueError('EXTRACTED_NON_REGULAR_FILE')
   observed.add(item.relative_to(directory).as_posix())
 if observed!=expected:raise ValueError('EXTRACTED_FILE_COUNT_OR_PATH_MISMATCH')
 for name in manifest.get('directories',[]):
  if not bounded(directory,name).is_dir():raise ValueError('EXTRACTED_DIRECTORY_MISSING')
 for item in manifest['files']:
  file=bounded(directory,item['path'])
  if not file.is_file() or file.stat().st_size!=item['bytes'] or digest(file)!=item['sha256']:
   raise ValueError('EXTRACTED_FILE_VERIFY_FAILED')
def materialize(archive,destination,item,status_item,progress):
 meta_path=archive.with_name(archive.name+'.metadata.json')
 previous=read(meta_path) if meta_path.exists() else {}
 extraction=previous.get('extraction',{})
 if extraction.get('state')=='verified':
  receipt=Path(extraction['manifest'])
  if receipt.is_symlink() or not receipt.resolve().is_relative_to(destination.parent.resolve()):raise ValueError('RECEIPT_PATH_INVALID')
  if digest(receipt)!=extraction['manifest_sha256']:raise ValueError('RECEIPT_HASH_CHANGED')
  saved=read(receipt);verify_tree(destination,saved)
  if archive.exists():
   if archive.is_symlink() or digest(archive)!=saved['archive_sha256']:raise ValueError('ARCHIVE_CHANGED_BEFORE_REMOVAL')
   archive.unlink()
  return saved
 if archive.is_symlink() or not archive.is_file():raise ValueError('VERIFIED_ARCHIVE_NOT_FOUND')
 if not re.fullmatch(r'[0-9a-f]{64}',status_item.get('sha256','')):raise ValueError('DOWNLOADED_SHA256_MISSING')
 if archive.stat().st_size!=status_item['bytes'] or digest(archive)!=status_item['sha256']:raise ValueError('ARCHIVE_SHA256_MISMATCH')
 layout=inspect(archive)
 progress.update(expansion_member_count=layout['member_count'],expanded_bytes=layout['expanded_bytes'],archive_bytes=archive.stat().st_size)
 if shutil.disk_usage(archive.parent).free-layout['expanded_bytes']<FLOOR+16*CHUNK:
  raise RuntimeError('PAUSED_DISK_ARCHIVE_CANNOT_FIT')
 stage=destination.with_name(destination.name+'.staging')
 if stage.is_symlink() or destination.exists():raise ValueError('EXTRACTION_TARGET_CONFLICT')
 stage.mkdir(mode=0o700,parents=True,exist_ok=True)
 hashes=[]
 with tarfile.open(archive,'r|*') as source:
  for member in source:
   check_member(member);target=bounded(stage,member.name)
   if member.isdir():target.mkdir(mode=0o700,parents=True,exist_ok=True);continue
   target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
   stream=source.extractfile(member)
   if stream is None:raise ValueError('TAR_PAYLOAD_MISSING')
   incoming=hashlib.sha256();size=0
   if target.exists():
    if target.is_symlink() or not target.is_file():raise ValueError('STAGED_FILE_CONFLICT')
    for block in iter(lambda:stream.read(CHUNK),b''):incoming.update(block);size+=len(block)
    if target.stat().st_size!=size or digest(target)!=incoming.hexdigest():raise ValueError('STAGED_FILE_HASH_CONFLICT')
   else:
    temporary=target.with_name(target.name+'.pmn-writing')
    if temporary.exists():
     if temporary.is_symlink() or not temporary.is_file():raise ValueError('STAGED_PARTIAL_CONFLICT')
     temporary.unlink() # only this workflow's exact interrupted temporary file
    with temporary.open('xb') as output:
     for block in iter(lambda:stream.read(CHUNK),b''):
      if shutil.disk_usage(stage).free-len(block)<FLOOR:raise RuntimeError('PAUSED_DISK_FLOOR')
      output.write(block);incoming.update(block);size+=len(block)
     output.flush();os.fsync(output.fileno())
    temporary.chmod(0o600);os.replace(temporary,target)
   if size!=member.size:raise ValueError('TAR_PAYLOAD_LENGTH_MISMATCH')
   hashes.append({'path':member.name,'bytes':size,'sha256':incoming.hexdigest()})
 if len(hashes)!=layout['regular_file_count'] or sum(x['bytes'] for x in hashes)!=layout['expanded_bytes']:raise ValueError('EXPANSION_TOTAL_MISMATCH')
 receipt_data={'state':'verified','release':RELEASE,'archive_id':item['id'],'archive_path':item['path'],'archive_sha256':status_item['sha256'],'archive_bytes':status_item['bytes'],'expanded_bytes':layout['expanded_bytes'],'member_count':layout['member_count'],'regular_file_count':len(hashes),'directories':layout['directories'],'files':hashes,'verified_at':stamp(),'source':'PMN official user-authorized distribution'}
 verify_tree(stage,receipt_data)
 receipt=destination.parent/(destination.name+'.manifest.json')
 os.replace(stage,destination);atomic(receipt,receipt_data)
 previous.update(extraction={'state':'verified','directory':str(destination),'manifest':str(receipt),'manifest_sha256':digest(receipt),'archive_sha256':status_item['sha256'],'expanded_bytes':layout['expanded_bytes'],'archive_removed_after_verification':True})
 atomic(meta_path,previous)
 # The durable, fully verified receipt exists before the sole destructive action.
 if archive.is_symlink() or digest(archive)!=status_item['sha256']:raise ValueError('ARCHIVE_CHANGED_BEFORE_REMOVAL')
 archive.unlink()
 return receipt_data
def run(base):
 control=base/'downloads/private/pmn';raw=base/'data/raw/pmn-official';expanded=base/'data/pmn-expanded'/RELEASE
 expanded.mkdir(mode=0o700,parents=True,exist_ok=True)
 report=base/'reports/PMN_MATERIALIZE_STATUS.json'
 state=read(report) if report.exists() else {'release':RELEASE,'started_at':stamp(),'items':{}}
 manifest=read(control/'manifest.private.json');items=[x for x in manifest['items'] if x.get('enabled') and x['path'].startswith(RELEASE+'/')]
 if len(items)!=583:raise ValueError('EXPECTED_583_APPROVED_ARCHIVES')
 state.update(minimum_free_bytes=FLOOR,phase='waiting_core_import',total_archives=583)
 def save():
  counts={}
  for entry in state['items'].values():counts[entry['state']]=counts.get(entry['state'],0)+1
  state.update(updated_at=stamp(),counts=counts,free_bytes=shutil.disk_usage(base).free)
  state['archives_removed']=sum(bool(x.get('archive_removed')) for x in state['items'].values())
  state['expanded_bytes_verified']=sum(x.get('expanded_bytes',0) for x in state['items'].values() if x.get('archive_removed'))
  atomic(report,state)
 save()
 while subprocess.run(['systemctl','is-active','ringavity-data-import'],capture_output=True,text=True).stdout.strip() in ('active','activating'):time.sleep(30)
 downloaded=read(control/'status.json');known=downloaded['items']
 state['phase']='materializing';save()
 items.sort(key=lambda x:(namespace(x['path']) not in ('PLANT','ARA'),x['path']))
 database=base/'data/db/main.sqlite';tool=base/'importers/import_biocyc.py';reports=base/'reports/pmn-materialized';reports.mkdir(mode=0o700,exist_ok=True)
 for item in items:
  relative=item['path'];parts=PurePosixPath(relative).parts
  if not re.fullmatch(r'[0-9a-f]{16}',item['id']):raise ValueError('ARCHIVE_ID_INVALID')
  if len(parts)!=2 or parts[0]!=RELEASE or not relative.endswith(('.tar.gz','.tar.bz2')):raise ValueError('NOT_AN_APPROVED_ARCHIVE_PATH')
  archive=bounded(raw,relative);destination=expanded/item['id']
  saved=known.get(item['id'],{})
  if saved.get('state') not in ('complete','expanded'):raise ValueError('DOWNLOAD_NOT_VERIFIED')
  entry=state['items'].setdefault(relative,{});entry.update(state='checking',database_id=namespace(relative));state['current_archive']=relative;save()
  try:
   facts=materialize(archive,destination,item,saved,entry)
   entry.update(state='expanded',archive_sha256=facts['archive_sha256'],archive_bytes=facts['archive_bytes'],expanded_bytes=facts['expanded_bytes'],archive_removed=True)
   saved.update(state='expanded',archive_removed=True,extracted_directory=str(destination),extraction_manifest=str(expanded/(item['id']+'.manifest.json')))
   download_counts={}
   for record in known.values():download_counts[record['state']]=download_counts.get(record['state'],0)+1
   downloaded.update(updated_at=stamp(),counts=download_counts,materialization='verified_expanded_archives_retained');atomic(control/'status.json',downloaded);save()
   dbid=namespace(relative)
   if imported(database,dbid,facts['archive_sha256']):entry.update(state='imported',reused_import=True);save();continue
   common=[sys.executable,str(tool),str(destination),str(database),'--database-id',dbid,'--version',RELEASE,'--encoding','latin-1','--archive-sha256',facts['archive_sha256']]
   sample=reports/(item['id']+'-sample.json');result=reports/(item['id']+'-import.json')
   commands=[common+['--mode','sample','--sample-records','5','--report',str(sample)],common+['--mode','import','--sample-report',str(sample),'--report',str(result)]]
   with (reports/(item['id']+'.log')).open('ab') as log:
    for command in commands:
     entry['state']='importing';save()
     code=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,env={**os.environ,'PMN_MIN_FREE_BYTES':str(FLOOR)},timeout=3600).returncode
     if code:raise RuntimeError('IMPORT_PROCESS_EXIT_'+str(code))
   entry.update(state='imported',counts=read(result)['counts']);save()
  except Exception as exc:
   entry.update(state='paused' if str(exc).startswith('PAUSED_') else 'failed',error=str(exc)[:180],error_type=type(exc).__name__)
   state['phase']='paused_disk' if entry['state']=='paused' else 'continuing_after_source_failure';save()
   if entry['state']=='paused':return 3
 state.pop('current_archive',None);state['phase']='completed' if state['counts'].get('imported')==583 else 'completed_with_failures';save()
 return 0 if state['phase']=='completed' else 2
if __name__=='__main__':
 import fcntl
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--base',type=Path,default=Path('.'));args=parser.parse_args()
 with (args.base/'downloads/private/pmn/worker.lock').open('a+') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  try:code=run(args.base)
  except Exception as exc:
   report=args.base/'reports/PMN_MATERIALIZE_STATUS.json'
   state=read(report) if report.exists() else {'release':RELEASE}
   state.update(phase='failed',error_type=type(exc).__name__,updated_at=stamp())
   atomic(report,state)
   raise
  raise SystemExit(code)
