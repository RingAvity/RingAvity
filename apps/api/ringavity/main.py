"""FastAPI entry: owner-isolated scientific workbench and REST API."""
from contextlib import asynccontextmanager, closing
from collections import defaultdict, deque
import asyncio
import hashlib
import json
import logging
from pathlib import Path
import shutil
import tempfile
import time
import zipfile
import re
from urllib.parse import quote
from fastapi import FastAPI, Request, UploadFile, File, Form
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, FileResponse, Response, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from . import settings, science, structures, queue, context, reports, design, alphafold3_adapter, md_nac
from .design_router import router as design_router
from .reference_router import router as reference_router
from .agent.router import router as agent_router
from .agent import store as agent_store
from .structure_prediction import router as prediction_router
from .support_router import router as support_router
from .docking_readiness import router as readiness_router
from . import docking_readiness
from .agent import actions as agent_actions
from .agent.action_router import router as agent_actions_router
from . import boltz_prediction
from .auth import router as auth_router, current_user, require_user, require_write, client_ip
from .db import init_db, one, all_rows, write, get_db, now, uid, encode
from .errors import AppError
from .net import fetch
from .ai import suggest_variants
from .tasks import build_draft

logger=logging.getLogger('ringavity')

@asynccontextmanager
async def lifespan(app):
    init_db()
    design.ensure_schema()
    agent_store.ensure_schema(recover=True)
    boltz_prediction.ensure_schema()
    docking_readiness.ensure_schema()
    agent_actions.ensure_schema()
    md_nac.ensure_schema()
    yield

app=FastAPI(title='Ringavity',version='0.1.0',docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
app.include_router(auth_router)
app.include_router(reference_router)
app.include_router(design_router)
app.include_router(agent_router)
app.include_router(prediction_router)
app.include_router(support_router)
app.include_router(readiness_router)
app.include_router(agent_actions_router)
app.include_router(alphafold3_adapter.router)
app.include_router(md_nac.router)
_rate=defaultdict(deque)
_pathway_slots=asyncio.Semaphore(1)

def reply(value):return {'data':value,'meta':{}}

def owned_study(owner_id,identifier):
    study=one('SELECT * FROM studies WHERE id=? AND owner_id=?',(identifier,owner_id))
    if not study:raise AppError('STUDY_NOT_FOUND','未找到研究记录',404)
    study.pop('owner_id',None)
    study['compound']=science.compound(one('SELECT * FROM compounds WHERE id=?',(study['target_compound_id'],)))
    study['target']=study['compound'];study['status']='draft'
    current=one('SELECT revision,payload_json FROM study_contexts WHERE study_id=?',(identifier,))
    if current:
        value=json.loads(current['payload_json']);study['context_revision']=current['revision']
        study['last_stage']='design' if value.get('variant_ids') else 'enzyme' if value.get('enzyme_id') else 'pathways'
        study['status']='designing' if value.get('variant_ids') else 'structure_selected' if value.get('structure_id') else 'researching'
    else:study['last_stage']='pathways'
    study['plant_organism']=json.loads(study.pop('plant_context_json')).get('scope','Viridiplantae')
    return study

EN_ERRORS={'AUTH_REQUIRED':'Sign in to open your workspace.','AUTH_UNAVAILABLE':'Sign-in service is temporarily unavailable.','AUTH_EXPIRED':'Refresh the QR code.','AUTH_IDENTITY_MISSING':'The identity response is missing a name or university ID.','AUTH_FORMAT_ERROR':'The sign-in response format was not recognized.','ORIGIN_REJECTED':'Request origin is invalid.','CSRF_REJECTED':'Refresh the workspace and try again.','STUDY_NOT_FOUND':'Research record not found.','QUERY_INVALID':'Enter a valid molecule name or identifier.','SOURCE_UNAVAILABLE':'The data source is unavailable.','SOURCE_TIMEOUT':'The data source connection timed out.','SOURCE_NOT_FOUND':'No matching source record.','COMPOUND_NOT_FOUND':'Compound record not found.','STRUCTURE_REQUIRED':'Retrieve a structure and select a chain first.','STRUCTURE_INVALID':'The protein coordinates could not be parsed.','STRUCTURE_NO_PROTEIN':'No protein chain was found.','STRUCTURE_NOT_FOUND':'Structure file not found.','STRUCTURE_PROVIDER_INVALID':'Select a supported structure source.','STRUCTURE_PROTEIN_MISMATCH':'The structure does not match the selected protein.','STRUCTURE_FORMAT_INVALID':'Choose a PDB, mmCIF or structure ZIP file.','STRUCTURE_EMPTY':'No coordinates were found.','MUTATION_WT_MISMATCH':'The position or original residue does not match the WT sequence.','MUTATIONS_INVALID':'Enter 1 to 20 single-site substitutions.','VARIANT_NOT_FOUND':'Variant record not found.','AI_NOT_CONFIGURED':'Design service is not configured.','AI_UPSTREAM_ERROR':'The design request did not complete.','AI_DAILY_LIMIT':'Daily design request limit reached.','RATE_LIMITED':'Request limit reached. Try again shortly.','UPLOAD_TOO_LARGE':'The upload exceeds the file size limit.','DISK_LOW':'Storage capacity is below the upload threshold.','INPUT_INVALID':'Check the request fields.','ENZYME_NOT_FOUND':'Select a reaction enzyme first.','FC_NOT_CONFIGURED':'Compute connection is not configured.','PREPARATION_REQUIRED':'Select a validated structure preparation profile.','INTERNAL_ERROR':'The request could not be completed.'}

EN_ERRORS.update({'TARGET_REQUIRED':'Choose a target compound before searching pathways. Independent protein docking can continue in RingAgent or Docking.',
                  'ATTACHMENT_NOT_FOUND':'Protein attachment not found in this account or study.',
                  'ATTACHMENT_CHANGED':'The protein attachment integrity check failed.',
                  'ACTION_RECONCILIATION_REQUIRED':'This action was already attempted. Check saved study records before retrying.',
                  'TOOL_LOOP_DETECTED':'Repeated work without new progress was stopped; review saved results and missing inputs.'})

@app.exception_handler(AppError)
@app.exception_handler(queue.QueueError)
async def known_error(request,exc):
    message=EN_ERRORS.get(exc.code,exc.message) if request.headers.get('accept-language','').startswith('en') else exc.message
    return JSONResponse({'code':exc.code,'message':message,'request_id':getattr(request.state,'request_id',uid())},status_code=exc.status)

@app.exception_handler(RequestValidationError)
async def validation(request,exc):
    return await known_error(request,AppError('INPUT_INVALID','请检查输入字段',422))

@app.middleware('http')
async def guard(request,call_next):
    request.state.request_id=uid()
    try:
        if request.url.path.startswith('/api/'):
            # A workbench page loads metadata, context and several coordinate
            # files. Shared campus NAT must not pool every signed-in reader.
            is_progress_cb = request.url.path == '/api/v1/internal/job-progress' and request.method == 'POST'
            user=current_user(request) if request.cookies.get('ringavity_session') else None
            principal=('user',user['id']) if user else ('ip',client_ip(request))
            limit=240 if is_progress_cb else ((600 if user else 120) if request.method in ('GET','HEAD') else 120)
            stamp=time.monotonic();key=(principal,'progress_cb' if is_progress_cb else ('read' if request.method in ('GET','HEAD') else 'write'))
            bucket=_rate[key]
            while bucket and stamp-bucket[0]>60:bucket.popleft()
            if len(bucket)>=limit:
                request.state.retry_after=max(1,int(61-(stamp-bucket[0])))
                raise AppError('RATE_LIMITED','请求较频繁，请稍后再试',429)
            bucket.append(stamp)
            if len(_rate)>10000:_rate.clear()
        length=request.headers.get('content-length','0')
        if length.isdigit() and int(length)>settings.MAX_UPLOAD_BYTES+1_000_000:raise AppError('UPLOAD_TOO_LARGE','文件超过上传上限',413)
        response=await call_next(request)
    except (AppError,queue.QueueError) as exc:response=await known_error(request,exc)
    except Exception:
        logger.exception('request_failed id=%s path=%s',request.state.request_id,request.url.path)
        response=await known_error(request,AppError('INTERNAL_ERROR','请求未完成',500))
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='same-origin'
    response.headers['X-Frame-Options']='DENY'
    response.headers['X-Request-ID']=request.state.request_id
    if response.status_code==429:response.headers['Retry-After']=str(getattr(request.state,'retry_after',30))
    if request.url.path.startswith('/api/') or not request.url.path.startswith('/assets/'):
        response.headers['Cache-Control']='no-store'
    return response

@app.get('/api/v1/health')
def health():
    assert one('SELECT 1 ok')['ok']==1
    return reply({'status':'ok'})

@app.get('/api/v1/config')
def config():
    return reply({'fc_ready':queue.provider_ready(),'openai_ready':bool(settings.OPENAI_API_KEY),'boltz_ready':boltz_prediction.configured(),'model':settings.OPENAI_MODEL,'auth_ready':True,'organization':settings.ORGANIZATION_NAME,'contact':settings.CONTACT_EMAIL,'record_scope':'owner'})

@app.get('/api/v1/compounds/search')
async def search_compounds(request:Request,q:str):
    require_user(request)
    return reply(await science.search_compounds(q))

@app.get('/api/v1/search/unified')
async def search_unified(request:Request,q:str):
    require_user(request)
    from . import unified_search
    return reply(await unified_search.unified_search(q, include_pubchem=True))

@app.post('/api/v1/studies/from-enzyme')
async def create_study_from_enzyme(request:Request):
    user=require_write(request);body=await request.json()
    from . import unified_search
    return reply(await unified_search.create_study_from_enzyme(user['id'], accession=body.get('accession'), enzyme_id=body.get('enzyme_id'), plant_context=body.get('plant_context','Viridiplantae')))

@app.get('/api/v1/showcase')
def get_horticultural_showcase(request:Request):
    from . import unified_search
    return reply(unified_search.CURATED_HORTICULTURAL_SHOWCASE)

@app.post('/api/v1/studies/from-custom-protein')
async def create_study_from_custom_protein(request:Request):
    user=require_write(request)
    from . import unified_search
    ctype=(request.headers.get('content-type') or '').lower()
    if 'multipart/form-data' in ctype:
        form=await request.form()
        pdb_file=form.get('file')
        pdb_bytes=await pdb_file.read() if hasattr(pdb_file,'read') else None
        pdb_name=getattr(pdb_file,'filename','custom.pdb') or 'custom.pdb'
        return reply(await unified_search.create_study_from_custom_protein(
            user['id'],
            name=str(form.get('name') or 'Custom Plant Enzyme'),
            sequence=str(form.get('sequence') or ''),
            organism=str(form.get('organism') or 'Horticultural plant'),
            substrate_name=str(form.get('substrate_name') or 'benzyl alcohol'),
            substrate_smiles=str(form.get('substrate_smiles') or ''),
            pdb_bytes=pdb_bytes,
            pdb_filename=pdb_name,
        ))
    body=await request.json()
    pdb_text=body.get('pdb_text') or ''
    return reply(await unified_search.create_study_from_custom_protein(
        user['id'],
        name=str(body.get('name') or 'Custom Plant Enzyme'),
        sequence=str(body.get('sequence') or ''),
        organism=str(body.get('organism') or 'Horticultural plant'),
        substrate_name=str(body.get('substrate_name') or 'benzyl alcohol'),
        substrate_smiles=str(body.get('substrate_smiles') or ''),
        pdb_bytes=pdb_text.encode('utf-8') if pdb_text.strip() else None,
        pdb_filename=str(body.get('pdb_filename') or 'custom.pdb'),
    ))

@app.post('/api/v1/studies/{identifier}/custom-ligand')
async def add_custom_ligand(request:Request,identifier:str):
    user=require_write(request);context.require_study(user['id'],identifier)
    body=await request.json()
    from . import unified_search
    comp=await unified_search.ensure_custom_compound(name=body.get('name'),smiles=body.get('smiles'))
    return reply(comp)

@app.get('/api/v1/compounds/{identifier:path}')
def get_compound(request:Request,identifier:str):
    require_user(request);value=science.compound(one('SELECT * FROM compounds WHERE id=?',(identifier,)))
    if not value:raise AppError('COMPOUND_NOT_FOUND','未找到化合物',404)
    return reply(value)

@app.post('/api/v1/studies')
async def create_study(request:Request):
    user=require_write(request);body=await request.json()
    return reply(context.create_study(user['id'],body.get('compound_id'),body.get('plant_context','Viridiplantae'),body.get('title')))

@app.get('/api/v1/studies/{identifier}')
def get_study(request:Request,identifier:str):
    return reply(owned_study(require_user(request)['id'],identifier))

@app.get('/api/v1/studies/{identifier}/context')
def get_context(request:Request,identifier:str):
    return reply(context.get_context(require_user(request)['id'],identifier))

@app.patch('/api/v1/studies/{identifier}/context')
async def patch_context(request:Request,identifier:str):
    user=require_write(request);body=await request.json()
    if not isinstance(body,dict):raise AppError('INPUT_INVALID','研究上下文格式无效',422)
    revision=body.pop('expected_revision',None)
    if revision is None:raise AppError('CONTEXT_REVISION_REQUIRED','请提交当前研究版本号',422)
    return reply(context.update_context(user['id'],identifier,body,revision))

@app.get('/api/v1/studies/{identifier}/history')
def history_context(request:Request,identifier:str):
    context.require_study(require_user(request)['id'],identifier)
    return reply([{**r,'context':json.loads(r['payload_json'])} for r in all_rows('SELECT revision,reason,created_at,payload_json FROM study_context_versions WHERE study_id=? ORDER BY revision DESC LIMIT 100',(identifier,))])

@app.post('/api/v1/studies/{identifier}/context:restore')
async def restore_context(request:Request,identifier:str):
    user=require_write(request);body=await request.json()
    if type(body.get('revision')) is not int or type(body.get('expected_revision')) is not int:raise AppError('INPUT_INVALID','请选择研究版本',422)
    return reply(context.restore_context(user['id'],identifier,body['revision'],body['expected_revision']))

@app.get('/api/v1/studies/{identifier}/variants')
def study_variants(request:Request,identifier:str):
    return reply(context.variants(require_user(request)['id'],identifier))

@app.post('/api/v1/studies/{identifier}/variants')
async def create_study_variant(request:Request,identifier:str):
    user=require_write(request);body=await request.json();current=context.get_context(user['id'],identifier)
    if body.get('enzyme_id')!=current['enzyme_id']:raise AppError('ENZYME_REACTION_MISMATCH','请选择当前研究蛋白',422)
    variant=structures.make_variant(user['id'],current['enzyme_id'],body.get('mutations',[]),truncation=body.get('truncation'))
    updated=context.attach_variant(user['id'],identifier,variant['id'])
    return reply({'variant':variant,'context':updated})

@app.post('/api/v1/studies/{identifier}/docking-plans')
async def prepare_docking(request:Request,identifier:str):
    user=require_write(request);body=await request.json()
    return reply(context.prepare_plan(user['id'],identifier,body.get('configuration',body)))

@app.post('/api/v1/studies/{identifier}/docking-plans/{plan_id}:confirm')
async def confirm_docking(request:Request,identifier:str,plan_id:str):
    user=require_write(request);body=await request.json();current=context.get_context(user['id'],identifier)
    plan=one('SELECT * FROM docking_plans WHERE id=? AND study_id=? AND owner_id=?',(plan_id,identifier,user['id']))
    if not plan:raise AppError('PLAN_NOT_FOUND','未找到计算计划',404)
    if body.get('confirm') is not True or body.get('sha256')!=plan['sha256']:raise AppError('CONFIRMATION_REQUIRED','请确认所展示的实际计算配置',422)
    if plan['job_id']:return reply(queue.get_job(user['id'],plan['job_id']))
    if current['revision']!=plan['context_revision']:raise AppError('CONTEXT_CONFLICT','研究选择已改变，请重新准备计算计划',409)
    if not queue.provider_ready():raise AppError('FC_NOT_CONFIGURED','请先接通云端计算服务',503)
    config=json.loads(plan['payload_json']);protocol={**queue.DEFAULT_PROTOCOL,'box_center_A':config['center'],'box_size_A':config['size'],'exhaustiveness':config['exhaustiveness'],'max_poses':config['num_modes'],'seed':config['seed'],'preparation_version':'soluble_protein_explicit_microstate_v1'}
    draft=await build_draft(user['id'],{**config,'study_id':identifier,'protocol':protocol})
    job=queue.create_job(user['id'],identifier,draft,'plan:'+plan_id)
    write('UPDATE docking_plans SET status=?,job_id=?,confirmed_at=? WHERE id=?',('confirmed',job['id'],now(),plan_id))
    return reply(job)

@app.get('/api/v1/studies/{identifier}/notes')
def study_notes(request:Request,identifier:str):
    owner=require_user(request)['id'];context.require_study(owner,identifier)
    return reply(all_rows('SELECT id,content,created_at FROM study_notes WHERE study_id=? AND owner_id=? ORDER BY created_at',(identifier,owner)))

@app.get('/api/v1/studies/{identifier}/comparison')
def compare_study(request:Request,identifier:str):
    return reply(reports.compare_results(require_user(request)['id'],identifier))

@app.get('/api/v1/studies/{identifier}/report')
def export_study_report(request:Request,identifier:str):
    data=reports.study_report(require_user(request)['id'],identifier)
    return Response(encode(data),media_type='application/json',headers={'Content-Disposition':'attachment; filename="Ringavity-study-'+identifier+'.json"'})

@app.post('/api/v1/studies/{identifier}/notes')
async def save_note(request:Request,identifier:str):
    owner=require_write(request)['id'];context.require_study(owner,identifier);body=await request.json();content=body.get('content')
    if not isinstance(content,str) or not 1<=len(content)<=20000:raise AppError('INPUT_INVALID','请输入研究备注',422)
    note={'id':uid(),'content':content,'created_at':now()}
    write('INSERT INTO study_notes VALUES(?,?,?,?,?)',(note['id'],identifier,owner,content,note['created_at']))
    return reply(note)

@app.get('/api/v1/studies/{identifier}/pathways')
def get_pathways(request:Request,identifier:str):
    user=require_user(request);owned_study(user['id'],identifier)
    routes=[json.loads(r['payload_json']) for r in all_rows('SELECT payload_json FROM study_routes WHERE study_id=?',(identifier,))]
    for route in routes:
        for index,step in enumerate(route.get('steps',[])):
            record=one('SELECT * FROM reactions WHERE id=?',(step['reaction_id'],))
            if record and record['equation']:
                reverse=route.get('reversed_reversible_reaction',False) and index==len(route['steps'])-1
                route['steps'][index]={**step,**science.reaction_step(record,reverse=reverse)} if 'reverse' in science.reaction_step.__code__.co_varnames else science.reaction_step(record)
        if route.get('route_type')=='terminal_reaction' and route.get('steps'):route['title']=route['steps'][-1]['equation']
    return reply({'routes':routes,'status':'ready' if routes else 'awaiting_search'})

@app.post('/api/v1/studies/{identifier}/pathways:search')
async def search_pathways(request:Request,identifier:str):
    user=require_write(request);study=owned_study(user['id'],identifier)
    async with _pathway_slots:
        result=await science.find_pathways(study)
    write('UPDATE studies SET updated_at=? WHERE id=? AND owner_id=?',(now(),identifier,user['id']))
    return reply(result)

@app.get('/api/v1/reactions/{identifier}/enzymes')
async def get_enzymes(request:Request,identifier:str):
    require_user(request)
    result=await science.enzymes_for(identifier)
    with closing(get_db()) as db:
        for enzyme in result:db.execute('INSERT OR REPLACE INTO reaction_enzyme_candidates VALUES(?,?,?,?)',(identifier,enzyme['id'],enzyme.get('selection_basis','reaction enzyme candidate'),now()))
        db.commit()
    return reply(result)

@app.get('/api/v1/enzymes/{identifier}/structures')
async def get_structures(request:Request,identifier:str):
    user=require_user(request)
    return reply(await structures.candidates(user['id'],identifier))

@app.post('/api/v1/structures:fetch')
async def fetch_structure(request:Request):
    user=require_write(request);body=await request.json()
    return reply(await structures.fetch_structure(user['id'],body.get('enzyme_id'),body.get('provider'),body.get('accession','')))

@app.post('/api/v1/structures:import')
async def import_structure(request:Request,file:UploadFile=File(...),provider:str=Form(...),enzyme_id:str=Form(...),variant_id:str|None=Form(None)):
    user=require_write(request)
    if shutil.disk_usage(settings.DATA_ROOT).free<settings.DISK_HARD_FLOOR_GB*1024**3:raise AppError('DISK_LOW','存储空间低于上传水位',507)
    suffix=Path(file.filename or '').suffix.lower()
    if suffix not in ('.zip','.pdb','.cif','.mmcif'):raise AppError('STRUCTURE_FORMAT_INVALID','请选择PDB、mmCIF或结构ZIP',422)
    path=settings.DATA_ROOT/'tmp'/(uid()+suffix);total=0
    try:
        with path.open('wb') as stream:
            while chunk:=await file.read(1_000_000):
                total+=len(chunk)
                if total>settings.MAX_UPLOAD_BYTES:raise AppError('UPLOAD_TOO_LARGE','文件超过上传上限',413)
                stream.write(chunk)
        result=await asyncio.to_thread(structures.import_coordinates,user['id'],enzyme_id,path,provider,variant_id)
        return reply(result[0]|{'imported_count':len(result)})
    finally:
        path.unlink(missing_ok=True);await file.close()

@app.get('/api/v1/files/{identifier}/content')
def file_content(request:Request,identifier:str):
    user=require_user(request);file=one('SELECT * FROM files WHERE id=? AND owner_id=?',(identifier,user['id']))
    if not file:raise AppError('FILE_NOT_FOUND','未找到文件',404)
    path=(settings.DATA_ROOT/file['relative_path']).resolve()
    if not path.is_relative_to(settings.DATA_ROOT.resolve()) or not path.is_file() or path.is_symlink():raise AppError('FILE_NOT_FOUND','未找到文件',404)
    return FileResponse(path,media_type='chemical/x-'+('mmcif' if file['format']=='cif' else file['format']),headers={'Content-Disposition':'inline; filename="structure.'+file['format']+'"'})

@app.post('/api/v1/variants')
async def make_variant(request:Request):
    user=require_write(request);body=await request.json()
    return reply(structures.make_variant(user['id'],body.get('enzyme_id'),body.get('mutations',[]),truncation=body.get('truncation')))

@app.get('/api/v1/variants/{identifier}/alphafold-input')
def variant_input(request:Request,identifier:str,format:str='fasta',oligomer_count:int=1,ligand_smiles:str|None=None):
    user=require_user(request);variant=one('SELECT * FROM variants WHERE id=? AND owner_id=?',(identifier,user['id']))
    if not variant:raise AppError('VARIANT_NOT_FOUND','未找到变体',404)
    if format=='af3':
        ligands=[{'smiles':ligand_smiles,'count':oligomer_count}] if ligand_smiles else None
        data=alphafold3_adapter.build_af3_job('Ringavity_'+identifier,variant['sequence'],oligomer_count=oligomer_count,ligands=ligands,dialect='alphafold3')
        return Response(encode(data),media_type='application/json',headers={'Content-Disposition':'attachment; filename="alphafold3-input.json"'})
    if format=='json':
        data=[{'name':'Ringavity_'+identifier,'modelSeeds':[],'sequences':[{'proteinChain':{'sequence':variant['sequence'],'count':oligomer_count}}]}]
        return Response(encode(data),media_type='application/json',headers={'Content-Disposition':'attachment; filename="alphafold-input.json"'})
    seq=variant['sequence'];text='>Ringavity_'+identifier+'\n'+'\n'.join(seq[i:i+80] for i in range(0,len(seq),80))+'\n'
    return Response(text,media_type='text/plain',headers={'Content-Disposition':'attachment; filename="variant.fasta"'})

@app.post('/api/v1/variants:suggest')
async def suggest(request:Request):
    user=require_write(request);body=await request.json()
    return reply(await suggest_variants(user['id'],body.get('enzyme_id'),'en' if request.headers.get('accept-language','').startswith('en') else 'zh'))

@app.get('/api/v1/records')
def records(request:Request,limit:int=50):
    user=require_user(request);limit=max(1,min(limit,100))
    studies=[owned_study(user['id'],r['id']) for r in all_rows('SELECT id FROM studies WHERE owner_id=? ORDER BY updated_at DESC LIMIT ?',(user['id'],limit))]
    predictions=all_rows("SELECT p.id,p.study_id,p.enzyme_id,e.accession AS enzyme_accession,p.variant_id,p.status,p.error_code,p.created_at,p.updated_at,f.id AS file_id FROM boltz_predictions p LEFT JOIN enzymes e ON e.id=p.enzyme_id LEFT JOIN files f ON f.structure_id=p.structure_id AND f.owner_id=p.owner_id WHERE p.owner_id=? AND p.status!='estimated' ORDER BY p.created_at DESC LIMIT ?",(user['id'],limit))
    plans=all_rows('SELECT id,study_id,status,created_at FROM docking_plans WHERE owner_id=? AND job_id IS NULL ORDER BY created_at DESC LIMIT ?',(user['id'],limit))
    return reply({'studies':studies,'jobs':queue.list_jobs(user['id'],limit),'predictions':predictions,'pending_plans':plans})

@app.post('/api/v1/jobs')
async def create_job(request:Request):
    user=require_write(request);body=await request.json();study=owned_study(user['id'],body.get('study_id'))
    # All file references must be server-resolved and owned. Client-supplied paths/URLs are never accepted.
    receptor_ids=body.get('receptor_ids',[])
    if not isinstance(receptor_ids,list) or len(receptor_ids)>4:raise AppError('INPUT_INVALID','一次最多选择WT和三个变体',422)
    for identifier in receptor_ids:
        record=one('SELECT id,use_scope FROM structures WHERE id=? AND owner_id=?',(identifier,user['id']))
        if not record:raise AppError('STRUCTURE_NOT_FOUND','未找到受体结构',404)
        pass  # All validly parsed structures are docking-eligible via auto receptor prep
    # Keep a validated draft until the independent FC worker's preparation profile is live-tested.
    draft={'protocol':body.get('protocol',queue.DEFAULT_PROTOCOL),'receptor_ids':receptor_ids,'ligand_id':body.get('ligand_id')}
    if queue.provider_ready():draft=await build_draft(user['id'],{**body,'protocol':draft['protocol']})
    key=request.headers.get('idempotency-key','')
    return reply(queue.create_job(user['id'],study['id'],draft,key))

@app.post('/api/v1/internal/job-progress')
async def internal_job_progress(request:Request):
    raw=await request.body()
    sig=request.headers.get('x-ringavity-progress-signature','')
    return queue.record_job_progress(raw,sig)

@app.get('/api/v1/jobs/{identifier}')
def get_job(request:Request,identifier:str):
    user=require_user(request);job=queue.get_job(user['id'],identifier)
    job['events']=queue.get_events(user['id'],identifier)
    return reply(job)

@app.get('/api/v1/jobs/{identifier}/progress-stream')
async def job_progress_stream(request:Request,identifier:str):
    user=require_user(request)
    queue.get_job(user['id'],identifier)
    async def gen():
        last_sent=''
        for _ in range(1800):
            if await request.is_disconnected():break
            job=queue.get_job(user['id'],identifier)
            snap=encode({'status':job['status'],'phase':job.get('phase'),'elapsed_seconds':job.get('elapsed_seconds'),'progress':job.get('progress')})
            if snap!=last_sent:
                last_sent=snap
                yield f'event: progress\ndata: {snap}\n\n'
            if job['status'] in queue.TERMINAL:
                yield f'event: done\ndata: {snap}\n\n'
                break
            await asyncio.sleep(1.5)
    return StreamingResponse(gen(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})

@app.get('/api/v1/jobs/{identifier}/events')
def events(request:Request,identifier:str,after:int=0):
    return reply(queue.get_events(require_user(request)['id'],identifier,after))

@app.post('/api/v1/jobs/{identifier}:cancel')
def cancel(request:Request,identifier:str):return reply(queue.cancel_job(require_write(request)['id'],identifier))

@app.post('/api/v1/jobs/{identifier}:retry')
def retry(request:Request,identifier:str):return reply(queue.retry_job(require_write(request)['id'],identifier))

@app.get('/api/v1/runs/{identifier}/poses')
def poses(request:Request,identifier:str):return reply(queue.get_poses(require_user(request)['id'],identifier))

@app.get('/api/v1/runs/{identifier}/artifacts')
def result_artifacts(request:Request,identifier:str):
    owner=require_user(request)['id'];queue.get_job(owner,identifier)
    job=one('SELECT current_attempt_id,payload_json FROM jobs WHERE id=? AND owner_id=?',(identifier,owner))
    metadata={}
    if job['current_attempt_id']:
        seal=queue._sealed_path(identifier,job['current_attempt_id'])
        if seal.is_file():
            for a in json.loads(seal.read_text())['artifacts']:
                metadata[a['artifact_id']]=a
                metadata[queue.scoped_artifact_id(identifier,job['current_attempt_id'],a['artifact_id'])]=a
    payload=json.loads(job['payload_json']);scientific_input=payload.get('task') or payload.get('request') or payload
    receptors=[x['id'] for x in scientific_input.get('receptors',[])]
    rows=all_rows('SELECT id,role,relative_path,media_type,byte_count FROM artifacts WHERE job_id=?',(identifier,))
    result=[]
    for row in rows:
        source=metadata.get(row['id'],{}).get('object_key','').split('/artifacts/')[-1]
        result.append({'id':row['id'],'role':row['role'],'name':Path(source or row['relative_path']).name,'format':Path(row['relative_path']).suffix.lstrip('.'),'media_type':row['media_type'],'bytes':row['byte_count'],'receptor_id':next((r for r in receptors if r in source.split('/')),None)})
    return reply(result)

@app.get('/api/v1/artifacts/{identifier}/content')
def artifact(request:Request,identifier:str):
    file=queue.get_artifact(require_user(request)['id'],identifier)
    return FileResponse(file['path'],media_type=file['media_type'],filename=file['path'].name)

@app.get('/api/v1/runs/{identifier}/export')
def export_run(request:Request,identifier:str):
    owner=require_user(request)['id'];job=queue.get_job(owner,identifier)
    if job['status']!='succeeded':raise AppError('RUN_NOT_COMPLETE','任务尚未完成归档',409)
    files=all_rows('SELECT a.id FROM artifacts a JOIN jobs j ON j.id=a.job_id WHERE a.job_id=? AND j.owner_id=?',(identifier,owner))
    target=settings.DATA_ROOT/'tmp'/('export-'+identifier+'.zip')
    with zipfile.ZipFile(target,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('README.txt',f'RingAvity research archive\n{settings.ORGANIZATION_NAME}\n{settings.CONTACT_EMAIL}\n')
        for r in files:
            file=queue.get_artifact(owner,r['id']);archive.write(file['path'],arcname=r['id']+'-'+file['path'].name)
    return FileResponse(target,media_type='application/zip',filename='Ringavity-'+identifier+'.zip')

@app.get('/api/v1/data-sources')
def sources(request:Request):
    require_user(request)
    return reply(all_rows('SELECT id,name,version,source_url,license,state,counts_json FROM dataset_releases'))

@app.api_route('/api/{path:path}',methods=['GET','POST','PUT','PATCH','DELETE','OPTIONS'])
def missing_api(path:str):
    return JSONResponse({'code':'NOT_FOUND','message':'Endpoint not found'},status_code=404)

if (settings.WEB_ROOT/'assets').is_dir():app.mount('/assets',StaticFiles(directory=settings.WEB_ROOT/'assets'),name='assets')

@app.get('/{path:path}')
def spa(request:Request,path:str):
    if path.startswith(('api/','data/','.','reports/','docs/','downloads/')):return Response(status_code=404)
    if not (settings.WEB_ROOT/'index.html').is_file():return JSONResponse({'code':'WEB_BUILD_REQUIRED','message':'Web build required'},status_code=503)
    # Only the sign-in shell and static UI assets are public. All workspace data remains protected.
    return FileResponse(settings.WEB_ROOT/'index.html',media_type='text/html')
