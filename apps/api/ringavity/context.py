"""Versioned, owner-scoped scientific selections shared by all workbench pages.

Only IDs already verified by the source services can enter a selection. Every
change appends a snapshot; invalidating downstream selections never deletes
structures, variants, jobs, artifacts or prior versions.
"""
from contextlib import closing
import hashlib
import json
import math
from .db import get_db, one, all_rows, encode, now, uid, write
from .errors import AppError
from . import science, structures, queue

FIELDS={'plant_organism','selected_route_id','terminal_reaction_id','enzyme_id','structure_id',
        'variant_ids','evidence_ids','selected_residues','docking_config'}

def create_study(owner_id,compound_id=None,plant='Viridiplantae',title=None):
    """Shared real Study creation, including explicitly user-defined protein work."""
    target=one('SELECT * FROM compounds WHERE id=?',(compound_id,)) if compound_id else None
    if compound_id and not target:raise AppError('COMPOUND_NOT_FOUND','请先检索并选择目标分子',422)
    if not isinstance(plant,str) or not 1<=len(plant.strip())<=200:raise AppError('INPUT_INVALID','研究物种范围无效',422)
    if title is not None and (not isinstance(title,str) or not 1<=len(title.strip())<=150):raise AppError('INPUT_INVALID','请输入1至150字的研究名称',422)
    identifier=uid();stamp=now();label=title.strip() if title else target['name'] if target else '新研究'
    write('INSERT INTO studies VALUES(?,?,?,?,?,?,?)',(identifier,owner_id,label,compound_id,encode({'scope':plant.strip(),'study_kind':'target_compound' if target else 'user_defined'}),stamp,stamp))
    return {**require_study(owner_id,identifier),'compound':science.compound(target)}

def require_study(owner_id,study_id,db=None):
    row=db.execute('SELECT * FROM studies WHERE id=? AND owner_id=?',(study_id,owner_id)).fetchone() if db else one('SELECT * FROM studies WHERE id=? AND owner_id=?',(study_id,owner_id))
    if not row:raise AppError('STUDY_NOT_FOUND','未找到研究记录',404)
    return dict(row)

def initial(study):
    plant=json.loads(study['plant_context_json']).get('scope','Viridiplantae')
    return {'plant_organism':plant,'selected_route_id':None,'terminal_reaction_id':None,'substrate_ids':[],
            'enzyme_id':None,'structure_id':None,'variant_ids':[],'evidence_ids':[],
            'selected_residues':[],'docking_config':{},'invalidated':[]}

def load(db,study):
    row=db.execute('SELECT * FROM study_contexts WHERE study_id=?',(study['id'],)).fetchone()
    if row:return row['revision'],json.loads(row['payload_json'])
    value=initial(study);stamp=now()
    db.execute('INSERT INTO study_contexts VALUES(?,?,?,?)',(study['id'],0,encode(value),stamp))
    db.execute('INSERT INTO study_context_versions VALUES(?,?,?,?,?)',(study['id'],0,encode(value),'created',stamp))
    return 0,value

def variant_public(row):
    value=dict(row);value.pop('owner_id',None)
    mutations,truncation=structures.parse_variant_spec(value.pop('mutations_json'))
    value['mutations']=mutations
    value['truncation']=truncation
    value['name']=structures.format_variant_name(mutations,truncation)
    return value

def variants(owner_id,study_id):
    require_study(owner_id,study_id)
    return [variant_public(r) for r in all_rows('SELECT v.* FROM study_variants sv JOIN variants v ON v.id=sv.variant_id WHERE sv.study_id=? AND v.owner_id=? ORDER BY sv.created_at',(study_id,owner_id))]

def get_context(owner_id,study_id):
    from .agent.actions import user_lineage
    study=require_study(owner_id,study_id)
    with closing(get_db()) as db:
        db.execute('BEGIN IMMEDIATE');revision,value=load(db,study);db.commit()
    protein=one('SELECT * FROM enzymes WHERE id=?',(value['enzyme_id'],)) if value['enzyme_id'] else None
    result={**value,'study_id':study_id,'revision':revision,'target_compound':science.compound(one('SELECT * FROM compounds WHERE id=?',(study['target_compound_id'],))),
            'protein_sequence':({'sequence':protein['sequence'],'accession':protein['accession'],'sha256':hashlib.sha256(protein['sequence'].encode()).hexdigest()} if protein else None),
            'enzyme':{k:protein[k] for k in ('id','name','sequence','accession','organism','source_url')} if protein else None,
            'structure':structures.public_structure(owner_id,value['structure_id']) if value['structure_id'] else None,
            'variants':variants(owner_id,study_id),'jobs':queue.list_jobs(owner_id,100)}
    result['jobs']=[j for j in result['jobs'] if j['study_id']==study_id]
    result['docking_job_ids']=[j['id'] for j in result['jobs']]
    result['history']=all_rows('SELECT revision,reason,created_at FROM study_context_versions WHERE study_id=? ORDER BY revision DESC LIMIT 30',(study_id,))
    result['docking_plans']=[{**{k:r[k] for k in ('id','context_revision','status','job_id','sha256','created_at')},'configuration':json.loads(r['payload_json'])} for r in all_rows('SELECT * FROM docking_plans WHERE study_id=? AND owner_id=? ORDER BY created_at DESC LIMIT 20',(study_id,owner_id))]
    lineage=value.get('lineage')
    if lineage and lineage['enzyme_id']==value['enzyme_id'] and not value['selected_route_id'] and not value['terminal_reaction_id']:
        result['lineage']={**lineage,'ligand':science.compound(one('SELECT * FROM compounds WHERE id=?',(lineage['ligand_id'],)))}
        result['substrate_ids']=[lineage['ligand_id']]
    return result

def update_context(owner_id,study_id,patch,expected_revision=None,reason='selection_updated',user_lineage=None):
    from .agent.actions import is_user_protein,user_lineage as read_lineage
    if not isinstance(patch,dict) or set(patch)-FIELDS:raise AppError('INPUT_INVALID','研究上下文字段无效',422)
    with closing(get_db()) as db:
        db.execute('BEGIN IMMEDIATE');study=require_study(owner_id,study_id,db);revision,old=load(db,study)
        if expected_revision is not None and (type(expected_revision) is not int or expected_revision!=revision):raise AppError('CONTEXT_CONFLICT','研究已更新，请载入最新选择',409)
        if user_lineage is not None:
            # Only internal verified attachment import can supply this argument;
            # the public context PATCH still rejects lineage fields in FIELDS.
            if not isinstance(user_lineage,dict) or set(user_lineage)!={'enzyme_id','attachment_id','ligand_id','provenance'}:raise AppError('INPUT_INVALID','蛋白研究来源信息无效',422)
            if not db.execute('SELECT 1 FROM enzymes WHERE id=?',(user_lineage['enzyme_id'],)).fetchone() or not db.execute('SELECT 1 FROM compounds WHERE id=?',(user_lineage['ligand_id'],)).fetchone():raise AppError('INPUT_INVALID','蛋白或配体记录不存在',422)
            if user_lineage['attachment_id'] and not db.execute('SELECT 1 FROM ringagent_attachments WHERE id=? AND owner_id=?',(user_lineage['attachment_id'],owner_id)).fetchone():raise AppError('ATTACHMENT_NOT_FOUND','蛋白附件不属于当前用户',404)
            db.execute('''INSERT INTO agent_study_lineages VALUES(?,?,?,?,?,?,?) ON CONFLICT(study_id) DO UPDATE SET enzyme_id=excluded.enzyme_id,attachment_id=excluded.attachment_id,ligand_id=excluded.ligand_id,provenance_json=excluded.provenance_json,created_at=excluded.created_at''',
                       (study_id,owner_id,user_lineage['enzyme_id'],user_lineage['attachment_id'],user_lineage['ligand_id'],encode(user_lineage['provenance']),now()))
        value={**old};invalid=[]
        def clear(*keys):
            for key in keys:
                if value.get(key):invalid.append(key)
                value[key]=[] if key in ('variant_ids','selected_residues','substrate_ids') else {} if key=='docking_config' else None
        if 'plant_organism' in patch:
            plant=patch['plant_organism']
            if not isinstance(plant,str) or not 1<=len(plant)<=200:raise AppError('INPUT_INVALID','请选择植物物种',422)
            if plant!=old['plant_organism']:clear('selected_route_id','terminal_reaction_id','substrate_ids','enzyme_id','structure_id','variant_ids','selected_residues','docking_config')
            value['plant_organism']=plant
        if 'selected_route_id' in patch:
            rid=patch['selected_route_id']
            if rid is not None and not db.execute('SELECT 1 FROM study_routes WHERE study_id=? AND route_id=?',(study_id,rid)).fetchone():raise AppError('ROUTE_NOT_FOUND','请选择本研究中的路线',422)
            if rid!=value['selected_route_id']:clear('terminal_reaction_id','substrate_ids','enzyme_id','structure_id','variant_ids','selected_residues','docking_config')
            value['selected_route_id']=rid
        if 'terminal_reaction_id' in patch:
            identifier=patch['terminal_reaction_id'];route=db.execute('SELECT payload_json FROM study_routes WHERE study_id=? AND route_id=?',(study_id,value['selected_route_id'])).fetchone()
            selected=next((s for s in json.loads(route[0])['steps'] if s['reaction_id']==identifier),None) if route else None
            if identifier is not None and not selected:raise AppError('REACTION_NOT_FOUND','请选择当前路线中的反应',422)
            if identifier!=value['terminal_reaction_id']:clear('enzyme_id','structure_id','variant_ids','selected_residues','docking_config')
            value['terminal_reaction_id']=identifier;value['substrate_ids']=[c['id'] for c in selected['substrates']] if selected else []
        if 'enzyme_id' in patch:
            identifier=patch['enzyme_id']
            allowed_upload=identifier is not None and not value['terminal_reaction_id'] and not value['selected_route_id'] and is_user_protein(owner_id,study_id,identifier,db)
            if identifier is not None and not allowed_upload and not db.execute('SELECT 1 FROM reaction_enzyme_candidates WHERE reaction_id=? AND enzyme_id=?',(value['terminal_reaction_id'],identifier)).fetchone():raise AppError('ENZYME_REACTION_MISMATCH','请先检索当前反应对应的酶',422)
            if identifier!=value['enzyme_id']:clear('structure_id','variant_ids','selected_residues','docking_config')
            value['enzyme_id']=identifier
        if 'structure_id' in patch:
            identifier=patch['structure_id'];row=db.execute('SELECT * FROM structures WHERE id=? AND owner_id=?',(identifier,owner_id)).fetchone() if identifier else None
            if identifier and (not row or row['enzyme_id']!=value['enzyme_id'] or row['variant_id']):raise AppError('STRUCTURE_PROTEIN_MISMATCH','请选择当前WT蛋白的结构',422)
            if identifier!=value['structure_id']:clear('selected_residues','docking_config')
            value['structure_id']=identifier
            if identifier:db.execute('INSERT OR IGNORE INTO study_structures VALUES(?,?,?)',(study_id,identifier,now()))
        if 'variant_ids' in patch:
            ids=patch['variant_ids']
            if not isinstance(ids,list) or len(ids)>5 or any(not isinstance(x,str) for x in ids):raise AppError('INPUT_INVALID','请选择最多五个候选变体',422)
            for identifier in ids:
                row=db.execute('SELECT v.enzyme_id FROM variants v JOIN study_variants sv ON sv.variant_id=v.id WHERE sv.study_id=? AND v.id=? AND v.owner_id=?',(study_id,identifier,owner_id)).fetchone()
                if not row or row[0]!=value['enzyme_id']:raise AppError('VARIANT_NOT_FOUND','变体与当前研究蛋白不匹配',422)
            value['variant_ids']=list(dict.fromkeys(ids))
        if 'evidence_ids' in patch:
            ids=patch['evidence_ids']
            if not isinstance(ids,list) or len(ids)>50 or any(not isinstance(x,str) for x in ids):raise AppError('INPUT_INVALID','证据列表无效',422)
            for identifier in ids:
                if not db.execute('SELECT 1 FROM evidence WHERE id=?',(identifier,)).fetchone():raise AppError('EVIDENCE_NOT_FOUND','证据记录不存在',422)
            value['evidence_ids']=list(dict.fromkeys(ids))
        if 'selected_residues' in patch:
            positions=patch['selected_residues']
            row=db.execute('SELECT chain_mapping_json FROM structures WHERE id=? AND owner_id=?',(value['structure_id'],owner_id)).fetchone()
            mapping=json.loads(row[0])['residue_mapping'] if row else {}
            if not isinstance(positions,list) or len(positions)>30:raise AppError('INPUT_INVALID','残基选择无效',422)
            checked=[]
            for item in positions:
                if not isinstance(item,dict) or set(item)!={'chain','position'} or type(item['position']) is not int or not any(m['position_uniprot']==item['position'] for m in mapping.get(item['chain'],[])):raise AppError('RESIDUE_MAPPING_REQUIRED','请选择已映射的真实结构残基',422)
                if item not in checked:checked.append(item)
            value['selected_residues']=checked
        if 'docking_config' in patch:value['docking_config']=validate_config(patch['docking_config']) if patch['docking_config'] else {}
        lineage=read_lineage(owner_id,study_id,db)
        if lineage and lineage['enzyme_id']==value['enzyme_id'] and not value['selected_route_id'] and not value['terminal_reaction_id']:
            snapshot={k:lineage[k] for k in ('enzyme_id','attachment_id','ligand_id','provenance')}
            if snapshot!=old.get('lineage'):clear('docking_config')
            value['lineage']=snapshot;value['substrate_ids']=[lineage['ligand_id']]
        else:value.pop('lineage',None)
        value['invalidated']=invalid
        if encode(value)!=encode(old):
            revision+=1;stamp=now()
            db.execute('UPDATE study_contexts SET revision=?,payload_json=?,updated_at=? WHERE study_id=?',(revision,encode(value),stamp,study_id))
            db.execute('INSERT INTO study_context_versions VALUES(?,?,?,?,?)',(study_id,revision,encode(value),reason,stamp))
            db.execute('UPDATE studies SET updated_at=? WHERE id=?',(stamp,study_id))
        db.commit()
    return get_context(owner_id,study_id)

def attach_variant(owner_id,study_id,variant_id,expected_revision=None):
    current=get_context(owner_id,study_id);variant=one('SELECT * FROM variants WHERE id=? AND owner_id=?',(variant_id,owner_id))
    if expected_revision is not None and expected_revision!=current['revision']:raise AppError('CONTEXT_CONFLICT','研究已更新，请载入最新选择',409)
    if not variant or variant['enzyme_id']!=current['enzyme_id']:raise AppError('VARIANT_NOT_FOUND','变体与当前研究不匹配',422)
    with closing(get_db()) as db:
        db.execute('INSERT OR IGNORE INTO study_variants VALUES(?,?,?,?)',(study_id,variant_id,current['revision'],now()));db.commit()
    return update_context(owner_id,study_id,{'variant_ids':list(dict.fromkeys(current['variant_ids']+[variant_id]))[-5:]},current['revision'],'variant_added')

def restore_context(owner_id,study_id,revision,expected_revision):
    require_study(owner_id,study_id)
    row=one('SELECT payload_json FROM study_context_versions WHERE study_id=? AND revision=?',(study_id,revision))
    if not row:raise AppError('CONTEXT_NOT_FOUND','未找到研究版本',404)
    payload=json.loads(row['payload_json'])
    return update_context(owner_id,study_id,{k:v for k,v in payload.items() if k in FIELDS},expected_revision,'restored_revision_'+str(revision))

def validate_config(config):
    allowed_fields={'center','size','exhaustiveness','num_modes','seed','selected_chains','ligand_id','receptor_ids','ligand_resolution_id','box_basis','box_confirmed','counter_ligands','cofactor_protocol'}
    if not isinstance(config,dict) or set(config)-allowed_fields:raise AppError('INPUT_INVALID','对接配置无效',422)
    resolution=config.get('ligand_resolution_id')
    if resolution is not None and (not isinstance(resolution,str) or not 1<=len(resolution)<=128):raise AppError('INPUT_INVALID','分子核对记录无效',422)
    if 'box_basis' in config and config['box_basis'] not in ('manual','selected_residue_neighborhood'):raise AppError('INPUT_INVALID','请确认搜索区域依据',422)
    result=dict(config)
    if 'counter_ligands' in config and config['counter_ligands'] is not None:
        from . import docking_readiness
        result['counter_ligands']=docking_readiness.validate_counter_ligands(config['counter_ligands'])
    for key in ('center','size'):
        values=config.get(key)
        if not isinstance(values,list) or len(values)!=3 or any(type(v) not in (int,float) or not math.isfinite(v) or abs(v)>10000 for v in values):raise AppError('INPUT_INVALID','请输入三个有效搜索盒坐标',422)
        if key=='size' and any(v<8 or v>40 for v in values):raise AppError('INPUT_INVALID','搜索盒边长需在8至40埃之间',422)
    for key,default,minimum,maximum in [('exhaustiveness',8,1,32),('num_modes',9,1,9),('seed',42,1,2147483647)]:
        v=config.get(key,default)
        if type(v) is not int or not minimum<=v<=maximum:raise AppError('INPUT_INVALID','计算参数超出范围',422)
        result[key]=v
    return result

def prepare_plan(owner_id,study_id,config):
    from . import docking_readiness
    current=get_context(owner_id,study_id);config=validate_config(config)
    if 'box_basis' in config and config.get('box_confirmed') is not True:raise AppError('BOX_UNCONFIRMED','请先核对并确认搜索区域',422)
    if not current['enzyme_id'] or not current['structure_id']:raise AppError('STRUCTURE_REQUIRED','请选择当前研究的WT结构',422)
    if not config.get('ligand_id') or not one('SELECT 1 FROM compounds WHERE id=?',(config.get('ligand_id'),)):raise AppError('LIGAND_IDENTITY_REQUIRED','请选择或输入有效底物',422)
    primary_ligand=science.compound(one('SELECT * FROM compounds WHERE id=?',(config['ligand_id'],)))
    if config.get('ligand_resolution_id'):
        docking_readiness.chosen_resolution(owner_id,study_id,primary_ligand,config['ligand_resolution_id'])
    if config.get('counter_ligands'):
        config['counter_ligands']=docking_readiness.validate_counter_ligands(config['counter_ligands'],primary_ligand=primary_ligand)
        config['selectivity_panel']={'primary_ligand_id':config['ligand_id'],'counter_count':len(config['counter_ligands']),'shared_box':True,'total_ligand_runs':1+len(config['counter_ligands'])}
    receptors=config.get('receptor_ids') or [current['structure_id']]
    if not isinstance(receptors,list) or not 1<=len(receptors)<=4:raise AppError('INPUT_INVALID','一次最多选择4个受体结构',422)
    for identifier in receptors:
        row=one('SELECT * FROM structures WHERE id=? AND owner_id=?',(identifier,owner_id))
        if not row or row['enzyme_id']!=current['enzyme_id']:raise AppError('PREPARATION_REQUIRED','请选择当前研究蛋白的结构',422)
        if row['variant_id'] and row['variant_id'] not in current['variant_ids']:raise AppError('VARIANT_NOT_FOUND','请先选定比较变体',422)
        chains=config.get('selected_chains',[])
        valid={c['id'] for c in json.loads(row['chain_mapping_json'])['chains']}
        comps = json.loads(row['chain_mapping_json']).get('components') or []
        if comps:
            classified = structures.classify_components(comps)
            config.setdefault('cofactor_protocol', 'cofactor_retained_v1' if classified['cofactors'] else 'auto_clean')
        if not isinstance(chains,list) or not chains or any(c not in valid for c in chains):raise AppError('CHAIN_REQUIRED','请选择对应的受体链',422)
    config['receptor_ids']=receptors
    identifier=uid();content=encode(config);sha=hashlib.sha256(content.encode()).hexdigest()
    with closing(get_db()) as db:
        db.execute('INSERT INTO docking_plans VALUES(?,?,?,?,?,?,?,?,?,?)',(identifier,study_id,owner_id,current['revision'],content,sha,'awaiting_confirmation',None,now(),None));db.commit()
    return {'id':identifier,'study_id':study_id,'context_revision':current['revision'],'sha256':sha,'status':'awaiting_confirmation','configuration':config,'gpu_submitted':False}
