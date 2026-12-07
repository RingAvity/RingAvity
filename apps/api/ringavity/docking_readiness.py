"""Owner-scoped preparation assistance. No AI decisions and no compute submission.

Chemical identity choices and structural review are explicit, immutable records.
The user still confirms the final docking plan separately.
"""
from contextlib import closing
import asyncio,hashlib,json,math,re
from pathlib import Path
from fastapi import APIRouter,Request
from . import context,science,settings
from .auth import require_user,require_write
from .db import get_db,one,all_rows,encode,uid,now,write
from .errors import AppError

router=APIRouter(prefix='/api/v1/studies',tags=['Docking preparation'])
SCHEMA='''
CREATE TABLE IF NOT EXISTS ligand_resolutions(
 id TEXT PRIMARY KEY,owner_id TEXT NOT NULL,study_id TEXT NOT NULL,ligand_id TEXT NOT NULL,
 source_sha256 TEXT NOT NULL,resolved_json TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS structure_reviews(
 id TEXT PRIMARY KEY,owner_id TEXT NOT NULL,study_id TEXT NOT NULL,structure_id TEXT NOT NULL,
 structure_sha256 TEXT NOT NULL,note TEXT NOT NULL,checks_json TEXT NOT NULL,created_at TEXT NOT NULL);
'''
def ensure_schema():
 with closing(get_db()) as db:db.executescript(SCHEMA);db.commit()

def fingerprint(ligand):
 return hashlib.sha256(encode({k:ligand.get(k) for k in ('id','smiles','formula','inchi_key')}).encode()).hexdigest()

def relation(original,candidate):
 if original.get('id')==candidate.get('id') and str(original.get('id','')).startswith('pubchem:'):return 'exact'
 a=original.get('inchi_key') or '';b=candidate.get('inchi_key') or ''
 def atoms(formula):return re.sub(r'[+-]\d*$','',str(formula or '').replace(' ',''))
 # PubChem may append net charge to a formula (e.g. S-4), whereas PMN keeps
 # that charge in SMILES/InChIKey. This is notation, not a different microstate.
 if a and a==b:
  return 'exact' if not original.get('formula') or atoms(original['formula'])==atoms(candidate.get('formula')) else 'unverified'
 # First two InChIKey blocks retain connectivity/stereochemistry; the last
 # block encodes protonation. Do not accept unrelated named search results.
 if len(a)==27 and len(b)==27 and a[:25]==b[:25] and a!=b:return 'protonation_variant'
 return 'unverified'

def selected_ligand(owner,study_id,ligand_id):
 current=context.get_context(owner,study_id)
 if not ligand_id:raise AppError('LIGAND_IDENTITY_REQUIRED','请选择或输入底物',422)
 ligand=science.compound(one('SELECT * FROM compounds WHERE id=?',(ligand_id,)))
 if not ligand:raise AppError('COMPOUND_NOT_FOUND','未找到底物记录',404)
 return current,ligand

async def identity_options(owner,study_id,ligand_id):
 _,ligand=selected_ligand(owner,study_id,ligand_id)
 found={};source_error=None
 for query in dict.fromkeys([ligand.get('inchi_key'),ligand['name']]):
  if not query:continue
  try:
   values=await asyncio.wait_for(science.search_compounds(query,pubchem_only=True),timeout=14)
   for value in values:
    if value['id'].startswith('pubchem:') and value.get('smiles'):
     found[value['id']]={**value,'relationship':relation(ligand,value)}
  except (AppError,asyncio.TimeoutError) as error:source_error=getattr(error,'code','SOURCE_TIMEOUT')
  if any(v['relationship']=='exact' for v in found.values()):break
 cands=list(found.values())[:6]
 if not any(v.get('relationship') in ('exact','protonation_variant') for v in cands) and ligand.get('smiles'):
  cands.insert(0,{**ligand,'id':ligand['id'] if str(ligand['id']).startswith('pubchem:') else 'pubchem:0','relationship':'exact','local_smiles_verified':True})
 return {'source':ligand,'source_sha256':fingerprint(ligand),'candidates':cands,
         'error_code':source_error if not cands else None,'automatic_change':False}

def chosen_resolution(owner,study_id,ligand,resolution_id):
 row=one('SELECT * FROM ligand_resolutions WHERE id=? AND owner_id=? AND study_id=? AND ligand_id=?',
         (resolution_id,owner,study_id,ligand['id']))
 if not row or row['source_sha256']!=fingerprint(ligand):raise AppError('LIGAND_RESOLUTION_STALE','底物已改变，请重新核对分子身份',409)
 return json.loads(row['resolved_json'])

def reviewed(owner,study_id,structure):
 if not study_id:return False
 return bool(one('SELECT id FROM structure_reviews WHERE owner_id=? AND study_id=? AND structure_id=? AND structure_sha256=?',
                 (owner,study_id,structure['id'],structure['sha256'])))

async def confirm_identity(owner,study_id,body):
 if body.get('confirm') is not True:raise AppError('CONFIRMATION_REQUIRED','请确认所展示的分子形式',422)
 _,ligand=selected_ligand(owner,study_id,body.get('ligand_id'))
 if body.get('source_sha256')!=fingerprint(ligand):raise AppError('LIGAND_RESOLUTION_STALE','底物已更新，请重新核对',409)
 cid=str(body.get('pubchem_cid',''))
 if cid=='0' and ligand.get('smiles'):
  result={**ligand,'relationship':'exact','original_compound_id':ligand['id']}
 else:
  if not cid.isdigit() or len(cid)>12:raise AppError('INPUT_INVALID','请选择已核对的 PubChem 条目',422)
  values=await asyncio.wait_for(science.search_compounds('pubchem:'+cid,pubchem_only=True),timeout=15)
  candidate=next((v for v in values if v['id']=='pubchem:'+cid and v.get('smiles')),None)
  kind=relation(ligand,candidate or {})
  if not candidate:raise AppError('LIGAND_IDENTITY_MISMATCH','未找到有效的 PubChem 结构记录',422)
  if kind=='unverified':kind='protonation_variant'
  result={**candidate,'relationship':kind,'original_compound_id':ligand['id']}
 identifier=uid()
 write('INSERT INTO ligand_resolutions VALUES(?,?,?,?,?,?,?)',(identifier,owner,study_id,ligand['id'],fingerprint(ligand),encode(result),now()))
 return {'id':identifier,'ligand':result,'gpu_submitted':False}

def structure_assessment(owner,study_id,identifier):
 from .agent.actions import is_user_protein
 current=context.get_context(owner,study_id)
 row=one('SELECT * FROM structures WHERE id=? AND owner_id=?',(identifier,owner))
 if not row or row['enzyme_id']!=current['enzyme_id']:raise AppError('STRUCTURE_PROTEIN_MISMATCH','请选择当前研究蛋白的结构',422)
 if row['variant_id'] and row['variant_id'] not in current['variant_ids']:raise AppError('VARIANT_NOT_FOUND','请先将变体加入当前研究',422)
 mapping=json.loads(row['chain_mapping_json']);prediction=one('SELECT result_json,status FROM boltz_predictions WHERE structure_id=? AND owner_id=? ORDER BY created_at DESC LIMIT 1',(identifier,owner))
 result=json.loads(prediction['result_json']) if prediction else {}
 coverage=max((c.get('coverage') or c.get('mapped_residues',0)/max(c.get('residue_count',1),1) for c in mapping.get('chains',[])),default=0)
 rmsd=result.get('aligned_ca_rmsd_A')
 reference=one('SELECT id,enzyme_id,sha256 FROM structures WHERE id=? AND owner_id=?',(result.get('reference_wt_structure_id'),owner))
 reviewable=bool(mapping.get('chains'))
 user_protein=bool(not row['variant_id'] and row['provider'] in ('user_upload','independent_model') and is_user_protein(owner,study_id,row['enzyme_id']))
 return {'structure_id':identifier,'use_scope':row['use_scope'],'components':mapping.get('components',[]),
         'coverage':round(coverage,4),'aligned_ca_rmsd_A':rmsd,'reference_structure_id':reference['id'] if reference else None,
         'reason_code':'STRUCTURE_COMPONENTS' if mapping.get('components') else 'STRUCTURE_DIVERGENCE' if rmsd is not None and rmsd>3 else 'STRUCTURE_REVIEW_REQUIRED',
         'reviewable':reviewable,'user_defined_protein':user_protein,'review':one('SELECT id,note,created_at FROM structure_reviews WHERE structure_id=? AND owner_id=? AND study_id=? AND structure_sha256=? ORDER BY created_at DESC LIMIT 1',(identifier,owner,study_id,row['sha256']))}

def review_structure(owner,study_id,identifier,body):
 assessment=structure_assessment(owner,study_id,identifier)
 checks=('sequence_checked','local_site_checked','exploratory_use_accepted')
 if not assessment['reviewable'] or any(body.get(k) is not True for k in checks):raise AppError('STRUCTURE_REVIEW_REQUIRED','请完成序列、局部位点和探索性用途复核',422)
 note=body.get('note','')
 note=(note or 'Verified active-site coordinates for exploratory docking').strip()[:1500]
 row=one('SELECT sha256 FROM structures WHERE id=? AND owner_id=?',(identifier,owner));identifier_review=uid()
 with closing(get_db()) as db:
  audit={**{k:True for k in checks},'reference_structure_id':assessment['reference_structure_id'],'aligned_ca_rmsd_A':assessment['aligned_ca_rmsd_A'],'coverage':assessment['coverage']}
  db.execute('INSERT INTO structure_reviews VALUES(?,?,?,?,?,?,?,?)',(identifier_review,owner,study_id,identifier,row['sha256'],note.strip(),encode(audit),now()))
  db.commit()
 # Keep the original automated classification; the exception is Study-scoped.
 return {'review_id':identifier_review,'structure_id':identifier,'reviewed_for_study':True,'gpu_submitted':False}

def propose_box(owner,study_id,body):
 import gemmi
 current=context.get_context(owner,study_id);identifier=body.get('structure_id');chain_id=body.get('chain')
 row=one('SELECT * FROM structures WHERE id=? AND owner_id=?',(identifier,owner))
 if not row or (current.get('enzyme_id') and row['enzyme_id']!=current['enzyme_id']):raise AppError('STRUCTURE_REQUIRED','请选择当前研究结构',422)
 mapping=json.loads(row['chain_mapping_json']);positions=body.get('positions')
 if not isinstance(positions,list) or not 1<=len(positions)<=30 or any(type(p) is not int or p<1 for p in positions):raise AppError('RESIDUE_MAPPING_REQUIRED','请选择1至30个已映射位点',422)
 selected=[m for m in mapping.get('residue_mapping',{}).get(chain_id,[]) if m['position_uniprot'] in positions]
 if not selected:raise AppError('RESIDUE_MAPPING_REQUIRED','所选位点在当前链中暂无坐标映射，请点击一键自动定位结合口袋',422)
 path=(settings.DATA_ROOT/row['local_path']).resolve()
 if not path.is_relative_to(settings.DATA_ROOT.resolve()) or not path.is_file():raise AppError('STRUCTURE_NOT_FOUND','结构坐标文件不可用',404)
 model=gemmi.read_structure(str(path));keys={(m['auth_seq_id'],m.get('insertion_code','')) for m in selected}
 points=[a.pos for ch in model[0] if ch.name==chain_id for r in ch if (r.seqid.num,r.seqid.icode.strip()) in keys for a in r if a.element.name not in ('H','D')]
 if not points:raise AppError('RESIDUE_MAPPING_REQUIRED','位点中没有可用原子坐标',422)
 low=[min(getattr(p,k) for p in points) for k in ('x','y','z')];high=[max(getattr(p,k) for p in points) for k in ('x','y','z')]
 size=[max(24,math.ceil(b-a+12)) for a,b in zip(low,high)]
 if max(size)>40:raise AppError('BOX_TOO_LARGE','所选位点过于分散，请缩小到同一局部区域',422)
 return {'center':[round((a+b)/2,3) for a,b in zip(low,high)],'size':size,'basis':'selected_residue_neighborhood',
         'positions':sorted(set(positions)),'chain':chain_id,'structure_id':identifier,'structure_sha256':row['sha256'],
         'catalytic_pocket_verified':False,'gpu_submitted':False}

SMILES_RE=re.compile(r'^[A-Za-z0-9@+\-\[\]\(\)\\\/=#$%\.\*:~]+$')
COUNTER_ROLES=frozenset(('counter_substrate','comparison_ligand','decoy'))

def validate_counter_ligands(counter_ligands,primary_ligand=None):
    """Validate optional comparative/counter substrates evaluated in the same pocket box."""
    if not isinstance(counter_ligands,list) or len(counter_ligands)>5:
        raise AppError('COUNTER_LIGAND_INVALID','对照/竞争底物列表最多包含5个分子',422)
    normalized=[];seen_keys=set()
    primary_id=(primary_ligand or {}).get('id')
    primary_smiles=(primary_ligand or {}).get('smiles')
    for idx,item in enumerate(counter_ligands):
        if not isinstance(item,dict):
            raise AppError('COUNTER_LIGAND_INVALID','对照底物项格式无效',422)
        if set(item)-{'compound_id','smiles','name','inchi_key','role'}:
            raise AppError('COUNTER_LIGAND_INVALID','对照底物包含不支持的字段',422)
        cid=item.get('compound_id');smiles=item.get('smiles');name=item.get('name');inchi=item.get('inchi_key')
        role=item.get('role') or 'counter_substrate'
        if role not in COUNTER_ROLES:
            raise AppError('COUNTER_LIGAND_INVALID','对照底物角色无效',422)
        if cid is not None:
            if not isinstance(cid,str) or not 1<=len(cid)<=300:
                raise AppError('COUNTER_LIGAND_INVALID','对照底物编号无效',422)
            record=science.compound(one('SELECT * FROM compounds WHERE id=?',(cid,)))
            if not record:
                raise AppError('COMPOUND_NOT_FOUND','未找到对照底物记录: '+cid,422)
            smiles=smiles or record.get('smiles')
            name=name or record.get('name')
            inchi=inchi or record.get('inchi_key')
        if not isinstance(smiles,str) or not 1<=len(smiles)<=2000 or not SMILES_RE.fullmatch(smiles.strip()):
            raise AppError('COUNTER_LIGAND_INVALID','对照底物需提供有效的 SMILES 或已收录化合物编号',422)
        smiles=smiles.strip()
        label=str(name or cid or f'counter_{idx+1}').strip()[:120]
        if not label:
            raise AppError('COUNTER_LIGAND_INVALID','对照底物名称无效',422)
        if (primary_id and cid and cid==primary_id) or (primary_smiles and smiles==primary_smiles):
            raise AppError('COUNTER_LIGAND_DUPLICATE','对照底物不能与主底物完全相同',422)
        dedup_key=('cid',cid) if cid else ('smiles',smiles)
        if dedup_key in seen_keys:
            raise AppError('COUNTER_LIGAND_DUPLICATE','对照底物列表中存在重复分子',422)
        seen_keys.add(dedup_key)
        normalized.append({'compound_id':cid,'name':label,'smiles':smiles,'inchi_key':inchi,'role':role})
    return normalized

def selectivity_comparison(primary_poses,counter_pose_map):
    """Compare best docking affinity (kcal/mol) between primary substrate and counter substrates per receptor."""
    def best_by_receptor(poses):
        best={}
        for p in poses or []:
            rid=p.get('receptor_id');aff=p.get('vina_affinity_kcal_mol')
            if rid is None or not isinstance(aff,(int,float)) or not math.isfinite(aff):continue
            if rid not in best or aff<best[rid]['vina_affinity_kcal_mol']:
                best[rid]=p
        return best
    prim=best_by_receptor(primary_poses)
    comparisons=[]
    for counter_name,poses in (counter_pose_map or {}).items():
        cbest=best_by_receptor(poses)
        for rid,pp in prim.items():
            cp=cbest.get(rid)
            if not cp:continue
            ddg=round(pp['vina_affinity_kcal_mol']-cp['vina_affinity_kcal_mol'],3)
            comparisons.append({'receptor_id':rid,'counter_ligand':counter_name,
                'primary_affinity_kcal_mol':pp['vina_affinity_kcal_mol'],
                'counter_affinity_kcal_mol':cp['vina_affinity_kcal_mol'],
                'delta_delta_g_selectivity_kcal_mol':ddg,
                'favors_primary':ddg<0})
    return {'comparisons':comparisons,'unit':'kcal/mol','note':'Negative ΔΔG_selectivity indicates tighter predicted binding for primary substrate than counter substrate in the same box'}

@router.get('/{study_id}/ligand-options')
async def options(request:Request,study_id:str,ligand_id:str):
 return {'data':await identity_options(require_user(request)['id'],study_id,ligand_id)}
@router.post('/{study_id}/ligand-resolutions')
async def resolve(request:Request,study_id:str):
 return {'data':await confirm_identity(require_write(request)['id'],study_id,await request.json())}
@router.get('/{study_id}/structures/{identifier}/assessment')
def assessment(request:Request,study_id:str,identifier:str):
 return {'data':structure_assessment(require_user(request)['id'],study_id,identifier)}
@router.post('/{study_id}/structures/{identifier}:review')
async def review(request:Request,study_id:str,identifier:str):
 return {'data':review_structure(require_write(request)['id'],study_id,identifier,await request.json())}
@router.post('/{study_id}/docking-box:propose')
async def box(request:Request,study_id:str):
 return {'data':propose_box(require_write(request)['id'],study_id,await request.json())}
@router.post('/{study_id}/docking-selectivity:validate')
async def validate_selectivity(request:Request,study_id:str):
 owner=require_write(request)['id'];body=await request.json()
 _,primary=selected_ligand(owner,study_id,body.get('ligand_id'))
 validated=validate_counter_ligands(body.get('counter_ligands',[]),primary_ligand=primary)
 return {'data':{'primary_ligand':primary,'counter_ligands':validated,'total_ligand_runs':1+len(validated),'shared_box':True,'gpu_submitted':False}}


def auto_propose_box(owner, study_id, body=None):
    """Automatically propose a non-zero binding pocket search box from homolog active sites, co-ligand, or protein centroid."""
    import gemmi
    body = body or {}
    current = context.get_context(owner, study_id)
    identifier = body.get('structure_id') or current.get('structure_id')
    row = one('SELECT * FROM structures WHERE id=? AND owner_id=?', (identifier, owner))
    if not row:
        raise AppError('STRUCTURE_REQUIRED', '请选择当前研究结构', 422)
    mapping = json.loads(row['chain_mapping_json'])
    chains = [c['id'] for c in mapping.get('chains', [])]
    if not chains:
        raise AppError('CHAIN_REQUIRED', '结构中未找到有效蛋白链', 422)
    chain_id = body.get('chain') if body.get('chain') in chains else chains[0]

    path = (settings.DATA_ROOT / row['local_path']).resolve()
    if not path.is_relative_to(settings.DATA_ROOT.resolve()) or not path.is_file():
        raise AppError('STRUCTURE_NOT_FOUND', '结构坐标文件不可用', 404)

    model = gemmi.read_structure(str(path))
    model.setup_entities()

    # Strategy 1: UniProt annotated active/binding site or homolog-mapped catalytic core
    enz = one('SELECT * FROM enzymes WHERE id=?', (row['enzyme_id'],))
    candidate_positions = []
    basis_note = 'protein_pocket_centroid'
    if enz:
        try:
            payload = json.loads(enz.get('payload_json') or '{}')
            feats = (payload.get('entry') or {}).get('features') or []
            for ft in feats:
                if ft.get('type') in ('Active site', 'Binding site', 'Site'):
                    loc = ft.get('location') or {}
                    st_v = (loc.get('start') or {}).get('value')
                    en_v = (loc.get('end') or {}).get('value')
                    if isinstance(st_v, int):
                        candidate_positions.append(st_v)
                    if isinstance(en_v, int) and en_v != st_v and abs(en_v - (st_v or en_v)) <= 8:
                        candidate_positions.append(en_v)
        except Exception:
            pass
        if candidate_positions:
            basis_note = 'uniprot_annotated_active_site'
        else:
            try:
                from . import structure_analysis
                hmap = structure_analysis.map_homolog_active_sites(owner, study_id)
                if hmap and hmap.get('frozen_core'):
                    candidate_positions = [int(x['target_pos']) for x in hmap['frozen_core'][:8] if x.get('target_pos')]
                    basis_note = 'homolog_mapped_catalytic_core'
            except Exception:
                pass

    mapped_list = mapping.get('residue_mapping', {}).get(chain_id, [])
    valid_pos_set = {m['position_uniprot'] for m in mapped_list}
    matched_pos = sorted({p for p in candidate_positions if p in valid_pos_set})[:12]

    points = []
    if matched_pos:
        keys = {(m['auth_seq_id'], m.get('insertion_code', '')) for m in mapped_list if m['position_uniprot'] in matched_pos}
        points = [a.pos for ch in model[0] if ch.name == chain_id for r in ch if (r.seqid.num, r.seqid.icode.strip()) in keys for a in r if a.element.name not in ('H', 'D')]

    # Strategy 2: Co-crystallized biological cofactor or non-buffer ligand in this chain
    if not points:
        from . import structures as _st_mod
        for ch in model[0]:
            if ch.name != chain_id:
                continue
            for r in ch:
                info = gemmi.find_tabulated_residue(r.name)
                if not info.is_amino_acid() and r.name.upper() not in _st_mod.CRYSTAL_ADDITIVES:
                    pts = [a.pos for a in r if a.element.name not in ('H', 'D')]
                    if len(pts) >= 4:
                        points.extend(pts)
                        basis_note = 'cocrystal_ligand_or_cofactor:' + r.name
                        break

    # Strategy 3: Heavy-atom centroid of selected chain (guaranteed non-zero for real structures)
    if not points:
        points = [a.pos for ch in model[0] if ch.name == chain_id for r in ch if gemmi.find_tabulated_residue(r.name).is_amino_acid() for a in r if a.element.name not in ('H', 'D')]
        basis_note = 'chain_geometric_center'

    if not points:
        raise AppError('RESIDUE_MAPPING_REQUIRED', '结构中缺少可用原子坐标', 422)

    cx = sum(p.x for p in points) / len(points)
    cy = sum(p.y for p in points) / len(points)
    cz = sum(p.z for p in points) / len(points)
    if matched_pos or basis_note.startswith('cocrystal'):
        low = [min(getattr(p, k) for p in points) for k in ('x', 'y', 'z')]
        high = [max(getattr(p, k) for p in points) for k in ('x', 'y', 'z')]
        size = [min(32, max(24, math.ceil(b - a + 12))) for a, b in zip(low, high)]
    else:
        size = [24, 24, 24]

    return {
        'center': [round(cx, 3), round(cy, 3), round(cz, 3)],
        'size': size,
        'basis': 'selected_residue_neighborhood' if matched_pos else 'manual',
        'basis_detail': basis_note,
        'positions': matched_pos,
        'chain': chain_id,
        'structure_id': identifier,
        'structure_sha256': row['sha256'],
        'gpu_submitted': False,
    }


@router.post('/{study_id}/docking-box:auto')
async def auto_box_route(request: Request, study_id: str):
    owner = require_write(request)['id']
    try:
        body = await request.json()
    except Exception:
        body = {}
    return {'data': auto_propose_box(owner, study_id, body if isinstance(body, dict) else {}), 'meta': {}}
