"""Study-bound SDK FunctionTools, shared services, validated input and audit.

No tool can execute a shell, choose an owner, or submit GPU work. Research
selections are versioned actions; paid compute remains a human confirmation.
"""
from __future__ import annotations
import asyncio
from contextlib import closing
from dataclasses import dataclass
import json
import re
from typing import Any, Awaitable, Callable
from agents import FunctionTool, RunContextWrapper
from agents.strict_schema import ensure_strict_json_schema
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from .. import context, design, science, structures, queue, reports, boltz_prediction, alphafold3_adapter, structure_analysis, md_nac
from ..db import one, all_rows, get_db, now, uid, encode, write
from ..errors import AppError
from . import actions

class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')
class NoInput(Input):
    pass
class SearchInput(Input):
    query: str = Field(min_length=1, max_length=500)
class LiteratureInput(SearchInput):
    kind: str = Field(default='evidence',pattern='^(evidence|figure_references)$')
class RouteInput(Input):
    route_id: str | None = Field(default=None, max_length=300)
class ReactionInput(Input):
    reaction_id: str | None = Field(default=None, max_length=300)
class ProteinInput(Input):
    enzyme_id: str | None = Field(default=None, max_length=300)
class StructureInput(Input):
    structure_id: str | None = Field(default=None, max_length=300)
class DesignInput(Input):
    goal: str = Field(default='catalytic_performance', max_length=80)
    custom_goal: str = Field(default='', max_length=2000)
    selected_positions: list[int] | None = Field(default=None, max_length=30)
class SingleMutationInput(Input):
    position: int = Field(ge=1, le=30000)
    wt: str = Field(min_length=1, max_length=1)
    mutant: str = Field(min_length=1, max_length=1)
    chain: str | None = Field(default=None, min_length=1, max_length=10)
class TruncationInput(Input):
    n_term_del: int = Field(default=0, ge=0, le=5000)
    c_term_del: int = Field(default=0, ge=0, le=5000)
class MutationInput(Input):
    position: int | None = Field(default=None, ge=1, le=30000)
    wt: str | None = Field(default=None, min_length=1, max_length=1)
    mutant: str | None = Field(default=None, min_length=1, max_length=1)
    chain: str | None = Field(default=None, min_length=1, max_length=10)
    mutations: list[SingleMutationInput] | None = Field(default=None, max_length=20)
    truncation: TruncationInput | None = None
class CandidateInput(Input):
    candidate_id: str = Field(min_length=1, max_length=100)
class BoltzLigandInput(Input):
    smiles: str | None = Field(default=None, min_length=1, max_length=2000)
    ccd: str | None = Field(default=None, min_length=1, max_length=5)
    count: int = Field(default=1, ge=1, le=8)
    name: str | None = Field(default=None, max_length=120)
class PredictionInput(Input):
    variant_id: str | None = Field(default=None, min_length=1, max_length=128)
    oligomer_count: int = Field(default=1, ge=1, le=8)
    ligands: list[BoltzLigandInput] | None = Field(default=None, max_length=8)
class CounterLigandInput(Input):
    compound_id: str | None = Field(default=None, min_length=1, max_length=300)
    smiles: str | None = Field(default=None, min_length=1, max_length=2000)
    name: str | None = Field(default=None, max_length=120)
    inchi_key: str | None = Field(default=None, max_length=64)
    role: str = Field(default='counter_substrate', pattern='^(counter_substrate|comparison_ligand|decoy)$')
class PlanInput(Input):
    center: list[float] = Field(min_length=3, max_length=3)
    size: list[float] = Field(min_length=3, max_length=3)
    ligand_id: str = Field(min_length=1, max_length=300)
    receptor_ids: list[str] = Field(min_length=1, max_length=4)
    selected_chains: list[str] = Field(min_length=1, max_length=12)
    exhaustiveness: int = Field(default=8, ge=1, le=32)
    num_modes: int = Field(default=9, ge=1, le=9)
    seed: int = Field(default=42, ge=1, le=2147483647)
    ligand_resolution_id: str | None = Field(default=None, max_length=128)
    counter_ligands: list[CounterLigandInput] | None = Field(default=None, max_length=5)
class TerminalDisorderInput(Input):
    structure_id: str | None = Field(default=None, max_length=128)
    chain_id: str | None = Field(default=None, max_length=10)
    plddt_threshold: float = Field(default=50.0, gt=0.0, le=100.0)
    min_rigid_run: int = Field(default=5, ge=1, le=30)
class HomologAnnotationInput(Input):
    position: int = Field(ge=1, le=30000)
    aa: str | None = Field(default=None, min_length=1, max_length=1)
    role: str = Field(default='pocket_hotspot', pattern='^(catalytic_core_freeze|pocket_hotspot|loop4_tunnel_hotspot|rigid_boundary)$')
    freeze_recommended: bool | None = None
    note: str = Field(default='', max_length=400)
class HomologMappingInput(Input):
    homolog_pdb_id: str | None = Field(default=None, max_length=16)
    homolog_sequence: str | None = Field(default=None, min_length=10, max_length=10000)
    homolog_annotations: list[HomologAnnotationInput] | None = Field(default=None, max_length=100)
    homolog_name: str | None = Field(default=None, max_length=160)
    homolog_structure_id: str | None = Field(default=None, max_length=128)
    min_identity_pct: float = Field(default=25.0, ge=10.0, le=100.0)
class AF3ExportToolInput(Input):
    variant_id: str | None = Field(default=None, min_length=1, max_length=128)
    oligomer_count: int = Field(default=1, ge=1, le=8)
    ligands: list[BoltzLigandInput] | None = Field(default=None, max_length=8)
    include_study_substrate: bool = Field(default=True)
    model_seeds: list[int] = Field(default_factory=lambda: [1], min_length=1, max_length=5)
    dialect: str = Field(default='alphafold3', pattern='^(alphafold3|alphafoldserver)$')
class MdNacAtomSelectorInput(Input):
    source: str = Field(default='protein', pattern='^(protein|ligand)$')
    chain: str | None = Field(default=None, min_length=1, max_length=10)
    resseq: int | None = Field(default=None, ge=1, le=30000)
    atom_name: str | None = Field(default=None, min_length=1, max_length=8)
    ligand_atom_index: int | None = Field(default=None, ge=0, le=500)
class MdNacDefInput(Input):
    nucleophile_atom: MdNacAtomSelectorInput
    electrophile_atom: MdNacAtomSelectorInput
    angle_third_atom: MdNacAtomSelectorInput
    d_max_A: float = Field(default=3.8, gt=1.5, le=8.0)
    theta_min_deg: float = Field(default=95.0, ge=0.0, le=180.0)
    theta_max_deg: float = Field(default=135.0, ge=0.0, le=180.0)
class MdNacPrepareToolInput(Input):
    structure_id: str | None = Field(default=None, min_length=1, max_length=128)
    docking_job_id: str | None = Field(default=None, min_length=1, max_length=128)
    ligand_smiles: str | None = Field(default=None, min_length=1, max_length=2000)
    active_site_center_A: list[float] = Field(min_length=3, max_length=3)
    restraint_radius_A: float = Field(default=10.0, ge=6.0, le=20.0)
    equilibration_ps: float = Field(default=20.0, ge=1.0, le=200.0)
    production_ps: float = Field(default=100.0, ge=5.0, le=1000.0)
    nac_definition: MdNacDefInput
class PlanId(Input):
    plan_id: str = Field(min_length=1, max_length=100)
class JobInput(Input):
    job_id: str = Field(min_length=1, max_length=100)
class NoteInput(Input):
    content: str = Field(min_length=1, max_length=20000)
class CreateStudyInput(Input):
    compound_id: str | None = Field(default=None,min_length=1, max_length=300)
    title: str | None = Field(default=None,min_length=1,max_length=150)
    plant_organism: str = Field(default='Viridiplantae',min_length=1,max_length=200)
    idempotency_key: str = Field(min_length=1,max_length=100)
class SelectionInput(Input):
    expected_revision: int = Field(ge=0)
    selected_route_id: str | None = Field(default=None,max_length=300)
    terminal_reaction_id: str | None = Field(default=None,max_length=300)
    enzyme_id: str | None = Field(default=None,max_length=300)
    structure_id: str | None = Field(default=None,max_length=300)
    plant_organism: str | None = Field(default=None,min_length=1,max_length=200)
class ImportProteinInput(Input):
    attachment_id: str | None = Field(default=None,max_length=128)
    enzyme_id: str | None = Field(default=None,max_length=300)
    ligand_id: str = Field(min_length=1,max_length=300)
    chain: str | None = Field(default=None,max_length=10)
    protein_name: str | None = Field(default=None,max_length=200)
    expected_revision: int = Field(ge=0)
class FetchStructureInput(Input):
    provider: str = Field(pattern='^(pdb|alphafold_db)$')
    accession: str = Field(min_length=1,max_length=100)
    expected_revision: int = Field(ge=0)
class BoxInput(Input):
    chain: str = Field(min_length=1,max_length=10)
    positions: list[int] = Field(min_length=1,max_length=30)
class Link(BaseModel):
    label: str
    path: str
class Card(BaseModel):
    kind: str
    data: dict[str, Any]
    links: list[Link] = Field(default_factory=list)
    requires_confirmation: bool = False

@dataclass
class ResearchRun:
    owner_id: str
    study_id: str
    run_id: str
    language: str
    events: asyncio.Queue
    cancelled: asyncio.Event
    active_study_id: str | None = None

def compact(value, depth=0):
    """Keep model/UI payloads bounded and never expose local paths or capability tokens."""
    if depth > 12:
        return None
    if isinstance(value, dict):
        return {str(key): compact(item, depth+1) for key, item in value.items()
                if key not in {'payload_json','local_path','relative_path','owner_id','csrf_token','cancel_capability_digest','object_key','storage','fc_task_id','input_sha256'}}
    if isinstance(value, list):
        return [compact(item, depth+1) for item in value[:50]]
    if isinstance(value, str):
        return value[:12000]
    return value

def study_link(run, stage, label):
    return Link(label=label, path='/research/' + study_id(run) + '/' + stage)

def study_id(run):
    return actions.target_study(run)

def card(run, kind, data, stage='pathways', label='打开研究页面', confirm=False):
    return Card(kind=kind, data=compact(data), links=[study_link(run, stage, label)], requires_confirmation=confirm)

def current(run):
    return context.get_context(run.owner_id, study_id(run))

def routes_for(run):
    context.require_study(run.owner_id, study_id(run))
    return [json.loads(row['payload_json']) for row in all_rows('SELECT payload_json FROM study_routes WHERE study_id=?', (study_id(run),))]

def route_for(run, identifier=None):
    ctx = current(run)
    selected = identifier or ctx['selected_route_id']
    route = next((value for value in routes_for(run) if value['id'] == selected), None)
    if not route:
        raise AppError('ROUTE_NOT_FOUND', '请从当前研究的路线中选择', 422)
    return route

def reaction_for(run, identifier=None):
    ctx = current(run)
    selected = identifier or ctx.get('terminal_reaction_id')
    if not selected or not any(step['reaction_id'] == selected for route in routes_for(run) for step in route['steps']):
        raise AppError('REACTION_NOT_FOUND', '请从当前研究路线选择反应', 422)
    value = one('SELECT * FROM reactions WHERE id=?', (selected,))
    if not value:
        raise AppError('REACTION_NOT_FOUND', '反应来源记录不存在', 404)
    return value

def protein_for(run, identifier=None):
    ctx = current(run)
    selected = identifier or ctx.get('enzyme_id')
    if not selected:
        raise AppError('ENZYME_NOT_FOUND', '请先选择末端酶', 422)
    if selected != ctx.get('enzyme_id'):
        reactions={step['reaction_id'] for route in routes_for(run) for step in route['steps']}
        independent=one('SELECT 1 ok FROM ringagent_protein_candidates WHERE owner_id=? AND study_id IN (?,?) AND enzyme_id=?',(run.owner_id,study_id(run),run.study_id,selected))
        if not independent and not any(one('SELECT 1 ok FROM reaction_enzyme_candidates WHERE reaction_id=? AND enzyme_id=?',(reaction,selected)) for reaction in reactions):
            raise AppError('ENZYME_REACTION_MISMATCH', '请先检索本研究路线反应对应的蛋白；读取候选不会自动改变研究选择', 422)
    return structures.enzyme(selected)

async def search_compounds(run, args):
    return card(run, 'compounds', {'compounds': await science.search_compounds(args.query)})

async def get_biosynthesis_routes(run, args):
    study = context.require_study(run.owner_id, study_id(run))
    result = await science.find_pathways(study)
    return card(run, 'routes', result)

async def get_route_detail(run, args):
    return card(run, 'routes', {'routes': [route_for(run, args.route_id)]})

async def get_terminal_reaction(run, args):
    row = reaction_for(run, args.reaction_id)
    return card(run, 'reaction', science.reaction_step(row))

async def search_reaction_enzymes(run, args):
    row = reaction_for(run, args.reaction_id)
    values = await science.enzymes_for(row['id'])
    with closing(get_db()) as db:
        for value in values:
            db.execute('INSERT OR REPLACE INTO reaction_enzyme_candidates VALUES(?,?,?,?)',
                       (row['id'], value['id'], value.get('selection_basis','source query'), now()))
        db.commit()
    return card(run, 'enzymes', {'reaction_id': row['id'], 'enzymes': values}, 'enzyme')

async def get_protein_sequence(run, args):
    value = protein_for(run, args.enzyme_id)
    return card(run, 'enzymes', {'enzymes': [{key: value[key] for key in ('id','accession','name','organism','sequence','source_url')}]}, 'enzyme')

async def get_protein_structure(run, args):
    ctx = current(run)
    identifier = args.structure_id or ctx.get('structure_id')
    if identifier:
        row = one('SELECT 1 ok FROM study_structures WHERE study_id=? AND structure_id=?', (study_id(run), identifier))
        if not row:
            raise AppError('STRUCTURE_NOT_FOUND', '结构不属于当前研究', 404)
        return card(run, 'structure', {'structure': structures.public_structure(run.owner_id, identifier)}, 'enzyme')
    protein = protein_for(run)
    return card(run, 'structure', {'structures': await structures.candidates(run.owner_id, protein['id'])}, 'enzyme')

async def get_active_site_evidence(run, args):
    value = await design.get_design_context(run.owner_id, study_id(run))
    return card(run, 'evidence', {key: value.get(key) for key in ('status','catalytic_residues','binding_sites','evidence','source_status','bound_components')}, 'design')

async def analyze_mutation_sites(run, args):
    value = await design.get_design_context(run.owner_id, study_id(run))
    return card(run, 'mutation_candidates', {'hotspots': design.analyze_mutation_sites(value, args.selected_positions),
               'evidence': value.get('evidence',[]), 'candidates': value.get('candidates',[])}, 'design')

async def propose_mutation_candidates(run, args):
    result = await design.propose_candidates(run.owner_id, study_id(run), args.goal, args.custom_goal, args.selected_positions, run.language)
    return card(run, 'mutation_candidates', {'candidates': result['candidates'], 'usage': result.get('usage'), 'request_id': result['request_id']}, 'design')

async def validate_mutation(run, args):
    ctx = current(run)
    protein = protein_for(run)
    if args.mutations is not None or args.truncation is not None:
        muts = [m.model_dump(exclude_none=True) for m in (args.mutations or [])]
        trunc = args.truncation.model_dump() if args.truncation else None
        chain_hint = args.chain or (muts[0].get('chain') if muts else None)
        report = design.validate_variant_design(protein, mutations=muts, truncation=trunc, structure=ctx.get('structure'), chain_id=chain_hint)
        return card(run, 'mutation_candidates', report, 'design')
    if args.position is None or not args.wt or not args.mutant or not args.chain:
        raise AppError('INPUT_INVALID', '请提供单点突变参数 (position/wt/mutant/chain) 或多点/截短参数 (mutations/truncation)', 422)
    valid = args.position <= len(protein['sequence']) and protein['sequence'][args.position-1] == args.wt and args.mutant in design.AMINO_ACIDS and args.wt != args.mutant
    mapping = (ctx.get('structure') or {}).get('residue_mapping',{}).get(args.chain,[])
    mapped = next((item for item in mapping if item['position_uniprot'] == args.position), None)
    return card(run, 'mutation_candidates', {'valid': bool(valid and mapped), 'sequence_valid': valid,
               'structure_residue_id': mapped, 'mutation': args.model_dump(exclude_none=True)}, 'design')

async def create_variant(run, args):
    row = one('SELECT * FROM design_candidates WHERE id=? AND study_id=? AND owner_id=?', (args.candidate_id, study_id(run), run.owner_id))
    if not row:
        raise AppError('CANDIDATE_NOT_FOUND', '未找到当前研究的候选', 404)
    value = json.loads(row['payload_json'])
    return card(run, 'confirmation', {'action': 'accept_variant', 'candidate': value,
        'request': {'method':'POST','path':'/studies/'+study_id(run)+'/design-candidates/'+args.candidate_id+':accept',
                    'body': {'expected_revision': current(run)['revision']}}, 'executed':False}, 'design', confirm=True)

async def prepare_docking_plan(run, args):
    config = context.validate_config(args.model_dump(exclude_none=True))
    ctx = current(run)
    if args.ligand_id not in ctx['substrate_ids']:
        raise AppError('LIGAND_IDENTITY_REQUIRED', '请选择当前反应的实际底物', 422)
    async def prepare():
        return context.prepare_plan(run.owner_id,study_id(run),config)
    plan=await actions.once(run,'prepare_docking_plan',args.model_dump(),prepare)
    return card(run, 'confirmation', {'action':'confirm_docking_plan','study_id':study_id(run),
        'plan':plan,'configuration':plan['configuration'],'gpu_submitted':False,'executed':True}, 'docking', confirm=True)

async def submit_docking_job(run, args):
    ctx = current(run)
    plan = next((value for value in ctx['docking_plans'] if value['id'] == args.plan_id), None)
    if not plan:
        raise AppError('PLAN_NOT_FOUND', '请先准备当前研究的计算计划', 404)
    return card(run, 'confirmation', {'action':'confirm_docking_plan','study_id':study_id(run),'plan':plan,
        'request': {'method':'POST','path':'/studies/'+study_id(run)+'/docking-plans/'+args.plan_id+':confirm',
                    'body': {'sha256':plan['sha256'],'confirm':True,'expected_revision':ctx['revision']}}, 'gpu_submitted':False,'executed':False}, 'docking', confirm=True)

def owned_job(run, identifier):
    value = queue.get_job(run.owner_id, identifier)
    if value['study_id'] != study_id(run):
        raise AppError('JOB_NOT_FOUND', '任务不属于当前研究', 404)
    return value

async def get_docking_status(run, args):
    value = owned_job(run, args.job_id)
    value['events'] = queue.get_events(run.owner_id, args.job_id)
    return card(run, 'docking', {'job':value}, 'docking')

async def get_docking_results(run, args):
    value = owned_job(run, args.job_id)
    return card(run, 'docking', {'job':value,'poses':queue.get_poses(run.owner_id,args.job_id) if value['status']=='succeeded' else [],
                               'status':'ready' if value['status']=='succeeded' else value['status']}, 'docking')

async def compare_docking_results(run, args):
    return card(run, 'comparison', reports.compare_results(run.owner_id, study_id(run)), 'docking')

async def get_study_context(run, args):
    value=current(run)
    value['attachments']=actions.attachments(run.owner_id,run.study_id)
    value['origin_study_id']=run.study_id
    return card(run, 'context', value)

async def search_literature(run, args):
    query = args.query.strip()
    context.require_study(run.owner_id, study_id(run))
    try:
        from ..literature_search import lookup
        found = await lookup(query,args.kind)
    except ImportError:
        found = {'retrieval':'unavailable','evidence':[]}
    if found.get('evidence') or args.kind=='figure_references':
        return card(run,'evidence',found,'design')
    # FTS MATCH is parameterized and token-quoted, never raw query syntax.
    terms = re.findall(r'[\w\-]+', query, flags=re.UNICODE)[:12]
    expression = ' OR '.join('"' + term.replace('"','""') + '"' for term in terms)
    values = all_rows('SELECT e.* FROM evidence_fts f JOIN evidence e ON e.id=f.id WHERE evidence_fts MATCH ? ORDER BY rank LIMIT 8', (expression,)) if expression else []
    retrieval = 'local_fts'
    if not values:
        values = await science.evidence_search(query)
        retrieval = 'Europe_PMC'
    return card(run, 'evidence', {'evidence':values,'retrieval':retrieval,'query':query}, 'design')

async def get_research_records(run, args):
    return card(run, 'report', reports.study_report(run.owner_id,study_id(run)), 'records')

async def save_research_note(run, args):
    return card(run, 'confirmation', {'action':'save_note','content':args.content,
        'study_id':study_id(run),'request': {'method':'POST','path':'/studies/'+study_id(run)+'/notes','body':{'content':args.content}},'executed':False}, 'records', confirm=True)

async def generate_study_report(run, args):
    return card(run, 'report', reports.study_report(run.owner_id,study_id(run)), 'records')

async def get_structure_predictions(run, args):
    return card(run, 'predictions', {'predictions':boltz_prediction.listing(run.owner_id,study_id(run))}, 'design', '打开结构预测与比较')

async def prepare_structure_prediction(run, args):
    # Reuse the prediction service's sequence validation. The Agent never estimates
    # or launches a paid prediction itself: the workbench shows the live quote.
    ctx, sequence = boltz_prediction.validated_sequence(run.owner_id,study_id(run),args.variant_id)
    ligands = [item.model_dump(exclude_none=True) for item in args.ligands] if args.ligands else None
    async def estimate():
        return await asyncio.to_thread(boltz_prediction.estimate,run.owner_id,study_id(run),args.variant_id,oligomer_count=args.oligomer_count,ligands=ligands)
    quote=await actions.once(run,'prepare_structure_prediction',args.model_dump(),estimate)
    return card(run,'confirmation',{'action':'confirm_structure_prediction','study_id':study_id(run),
        'quote':quote,'variant_id':args.variant_id,'enzyme_id':ctx['enzyme_id'],
        'oligomer_count':args.oligomer_count,'ligands':ligands or [],
        'sequence_length':len(sequence),'sequence':sequence,'gpu_submitted':False},'design',confirm=quote['requires_confirmation'])

async def detect_terminal_disorder(run, args):
    result = await asyncio.to_thread(
        structure_analysis.detect_terminal_disorder,
        run.owner_id, study_id(run),
        structure_id=args.structure_id, chain_id=args.chain_id,
        plddt_threshold=args.plddt_threshold, min_rigid_run=args.min_rigid_run,
    )
    return card(run, 'structure_analysis', result, 'design')

async def map_homolog_active_sites(run, args):
    anns = [a.model_dump(exclude_none=True) for a in args.homolog_annotations] if args.homolog_annotations else None
    result = await asyncio.to_thread(
        structure_analysis.map_homolog_active_sites,
        run.owner_id, study_id(run),
        homolog_pdb_id=args.homolog_pdb_id, homolog_sequence=args.homolog_sequence,
        homolog_annotations=anns, homolog_name=args.homolog_name,
        homolog_structure_id=args.homolog_structure_id, min_identity_pct=args.min_identity_pct,
    )
    return card(run, 'homolog_mapping', result, 'design')

async def export_alphafold3_input(run, args):
    ligands = [item.model_dump(exclude_none=True) for item in args.ligands] if args.ligands else None
    result = await asyncio.to_thread(
        alphafold3_adapter.export_study_af3_json,
        run.owner_id, study_id(run),
        variant_id=args.variant_id, oligomer_count=args.oligomer_count,
        ligands=ligands, include_study_substrate=args.include_study_substrate,
        model_seeds=args.model_seeds, dialect=args.dialect,
    )
    return card(run, 'alphafold3_input', result, 'design')

async def prepare_md_nac_job(run, args):
    async def prepare():
        return md_nac.prepare_md_nac_job(run.owner_id, study_id(run), args.model_dump(exclude_none=True))
    job = await actions.once(run, 'prepare_md_nac_job', args.model_dump(), prepare)
    return card(run, 'confirmation', {'action': 'confirm_md_nac_job', 'study_id': study_id(run),
        'job': job, 'gpu_submitted': False, 'executed': True}, 'docking', confirm=job.get('requires_confirmation', True))

async def get_md_nac_results(run, args):
    job = md_nac.get_md_nac_results(run.owner_id, study_id(run), args.job_id)
    return card(run, 'md_nac', {'job': job, 'status': job['status']}, 'docking')

async def create_research_study(run,args):
    async def create():
        study=context.create_study(run.owner_id,args.compound_id,args.plant_organism,args.title)
        identifier=study['id']
        value=context.get_context(run.owner_id,identifier)
        return {'study_id':identifier,'context':value,'executed':True,'origin_study_id':run.study_id}
    # A create operation is scoped to origin, not the previously created target.
    previous=run.active_study_id;run.active_study_id=run.study_id
    try:result=await actions.once(run,'create_research_study',args.model_dump(),create)
    finally:run.active_study_id=previous
    actions.set_target(run,result['study_id'])
    return card(run,'study_action',result,'agent','打开新研究')

async def update_research_selection(run,args):
    patch={k:v for k,v in args.model_dump().items() if k!='expected_revision' and v is not None}
    if not patch:raise AppError('INPUT_INVALID','请提供要更新的研究选择',422)
    async def update():
        value=context.update_context(run.owner_id,study_id(run),patch,args.expected_revision,'agent_selection_updated')
        return {'context':value,'study_id':study_id(run),'executed':True,'gpu_submitted':False}
    return card(run,'study_action',await actions.once(run,'update_research_selection',args.model_dump(),update),'agent')

async def search_proteins(run,args):
    return card(run,'enzymes',await actions.search_proteins(run.owner_id,study_id(run),args.query),'enzyme')

async def import_protein_attachment(run,args):
    async def attach():return actions.attach_protein(run,args)
    return card(run,'study_action',await actions.once(run,'import_protein_attachment',args.model_dump(),attach),'enzyme')

async def fetch_protein_structure(run,args):
    async def fetch_selected():
        ctx=current(run)
        if ctx['revision']!=args.expected_revision:raise AppError('CONTEXT_CONFLICT','研究已更新，请重新读取上下文',409)
        protein=protein_for(run)
        result=await structures.fetch_structure(run.owner_id,protein['id'],args.provider,args.accession)
        value=context.update_context(run.owner_id,study_id(run),{'structure_id':result['id']},args.expected_revision,'agent_structure_retrieved')
        return {'structure':result,'context':value,'executed':True,'gpu_submitted':False}
    return card(run,'structure',await actions.once(run,'fetch_protein_structure',args.model_dump(),fetch_selected),'enzyme')

async def get_docking_readiness(run,args):
    from .. import docking_readiness
    ctx=current(run);result={'study_id':study_id(run),'revision':ctx['revision'],'ligand_ids':ctx['substrate_ids'],
        'structure_id':ctx['structure_id'],'lineage':actions.user_lineage(run.owner_id,study_id(run)),'gpu_submitted':False}
    if ctx['structure_id']:result['assessment']=docking_readiness.structure_assessment(run.owner_id,study_id(run),ctx['structure_id'])
    return card(run,'readiness',result,'docking')

async def propose_docking_box(run,args):
    from .. import docking_readiness
    result=docking_readiness.propose_box(run.owner_id,study_id(run),{'structure_id':current(run)['structure_id'],**args.model_dump()})
    return card(run,'docking_box',result,'docking')

TOOL_REGISTRY = {
 'create_research_study':(CreateStudyInput,create_research_study,'实际创建研究并将后续工具指向新Study；不迁移原会话审计，返回真实链接'),
 'update_research_selection':(SelectionInput,update_research_selection,'实际保存路线/反应/酶/结构选择到研究版本；只接受真实已检索对象及最新revision'),
 'search_proteins':(SearchInput,search_proteins,'检索UniProt蛋白，保留来源；不推断反应成员关系'),
 'import_protein_attachment':(ImportProteinInput,import_protein_attachment,'实际导入当前研究附件或已检索蛋白；必须给实际ligand和revision，多链必须选链；独立user-defined lineage不造反应'),
 'fetch_protein_structure':(FetchStructureInput,fetch_protein_structure,'检索并保存当前蛋白的PDB/AFDB真实坐标和研究版本'),
 'get_docking_readiness':(NoInput,get_docking_readiness,'读取真实配体、结构准备/复核状态；不伪造复核'),
 'propose_docking_box':(BoxInput,propose_docking_box,'按用户指定已映射残基计算局部搜索盒，不代表已验证催化口袋'),
 'search_compounds':(SearchInput,search_compounds,'解析化合物身份，返回真实化学标识与结构'),
 'get_biosynthesis_routes':(NoInput,get_biosynthesis_routes,'检索当前Study目标的真实植物合成路线'),
 'get_route_detail':(RouteInput,get_route_detail,'读取本Study已检索路线的反应和底物'),
 'get_terminal_reaction':(ReactionInput,get_terminal_reaction,'读取当前研究的末端反应与实际底物'),
 'search_reaction_enzymes':(ReactionInput,search_reaction_enzymes,'查询反应明确来源的酶及EC候选，保留依据'),
 'get_protein_sequence':(ProteinInput,get_protein_sequence,'读取当前反应候选或选中蛋白的真实序列'),
 'get_protein_structure':(StructureInput,get_protein_structure,'读取已选结构或列出AFDB/PDB真实结构候选'),
 'get_structure_predictions':(NoInput,get_structure_predictions,'读取当前Study的真实Boltz预测状态、结构和指标'),
 'prepare_structure_prediction':(PredictionInput,prepare_structure_prediction,'校验当前WT或变体序列（支持多点突变、端基截短及Holo配体/寡聚体）并打开Boltz-2.1预测确认，不提交付费计算'),
 'export_alphafold3_input':(AF3ExportToolInput,export_alphafold3_input,'从当前研究酶/变体与底物导出标准开源 AlphaFold 3 JSON 配置文件，不提交云端计算'),
 'detect_terminal_disorder':(TerminalDisorderInput,detect_terminal_disorder,'基于AFDB/Boltz结构pLDDT自动识别N/C端无序柔性区（pLDDT<50）并定位首个刚性保守边界'),
 'map_homolog_active_sites':(HomologMappingInput,map_homolog_active_sites,'通过BLOSUM62序列/结构比对将同源晶体活性核心（需冻结）与口袋/Loop4通道热点映射到当前酶，并标注homolog_mapped来源'),
 'get_active_site_evidence':(NoInput,get_active_site_evidence,'读取同蛋白的催化/结合位点及来源证据'),
 'analyze_mutation_sites':(DesignInput,analyze_mutation_sites,'确定性分析当前结构中可映射的候选热点'),
 'propose_mutation_candidates':(DesignInput,propose_mutation_candidates,'基于实际Study证据生成AI单点替换候选，不正式创建变体'),
 'validate_mutation':(MutationInput,validate_mutation,'校验单点或多点组合替换及N/C端截短与WT序列和结构映射'),
 'create_variant':(CandidateInput,create_variant,'生成接受候选的用户确认卡，不执行写入'),
 'prepare_docking_plan':(PlanInput,prepare_docking_plan,'校验并持久化实际对接计划（支持counter_ligands多底物同盒选择性评估），显示精确配置供用户确认；不提交云端计算，不猜配体/口袋'),
 'submit_docking_job':(PlanId,submit_docking_job,'生成现有计划的用户确认卡，绝不直接执行云端提交'),
 'get_docking_status':(JobInput,get_docking_status,'读取当前Study任务状态与阶段'),
 'get_docking_results':(JobInput,get_docking_results,'读取实际已归档计算结果，未完成返回真实状态'),
 'compare_docking_results':(NoInput,compare_docking_results,'按相同配置比较已归档的WT/变体真实结果'),
 'prepare_md_nac_job':(MdNacPrepareToolInput,prepare_md_nac_job,'校验并保存OpenMM局部约束MD与NAC催化几何（距离d与攻角theta）计算计划，等待用户确认，不直接提交云端计算'),
 'get_md_nac_results':(JobInput,get_md_nac_results,'读取当前Study的OpenMM局部约束MD/NAC催化几何计算状态与占有率结果'),
 'get_study_context':(NoInput,get_study_context,'读取持久化研究上下文和对象ID'),
 'search_literature':(LiteratureInput,search_literature,'按需检索真实文献和抽取证据；用户问图时用 figure_references，只供图号及原文链接。文献标题命中不是实验确认，不得编造图号或结论'),
 'get_research_records':(NoInput,get_research_records,'读取当前Study历史与研究记录'),
 'save_research_note':(NoteInput,save_research_note,'生成保存研究笔记的用户确认卡，不直接写入笔记'),
 'generate_study_report':(NoInput,generate_study_report,'由实际Study对象、来源和结果生成结构化研究报告'),
}

def registered_tools():
    return {name: {'description':spec[2],'input_schema':ensure_strict_json_schema(spec[0].model_json_schema()),
                   'output_schema':Card.model_json_schema()} for name,spec in TOOL_REGISTRY.items()}

async def execute_tool(run, name, raw):
    if run.cancelled.is_set():
        raise asyncio.CancelledError()
    context.require_study(run.owner_id,run.study_id)
    if name not in TOOL_REGISTRY:
        raise AppError('TOOL_NOT_REGISTERED','工具未注册',422)
    actions.ensure_schema()
    model, action, label = TOOL_REGISTRY[name]
    call_id = uid()
    write('INSERT INTO ringagent_tool_logs(id,run_id,study_id,owner_id,tool_name,input_json,status,created_at) VALUES(?,?,?,?,?,?,?,?)',
          (call_id,run.run_id,run.study_id,run.owner_id,name,encode({'unvalidated_input':str(raw)[:12000]}),'running',now()))
    await run.events.put(('tool_start',{'call_id':call_id,'name':name,'label':label}))
    try:
        args = model.model_validate_json(raw)
        # A repeat only counts as a loop when the target Study/version did not
        # change. Normal read-after-write verification remains possible.
        version=current(run)['revision']
        signature=encode({'tool':name,'input':args.model_dump(),'study':study_id(run),'revision':version})
        seen=getattr(run,'seen_steps',{});seen[signature]=seen.get(signature,0)+1;run.seen_steps=seen
        if seen[signature]>2:
            run.loop_detected=True
            raise AppError('TOOL_LOOP_DETECTED','相同研究版本中的同一步骤已重复执行且没有新进展，停止重试并汇总已有结果',409)
        write('UPDATE ringagent_tool_logs SET input_json=? WHERE id=?',(encode(args.model_dump()),call_id))
        result = Card.model_validate((await asyncio.wait_for(action(run,args),timeout=45)).model_dump())
        output = result.model_dump()
        run.consecutive_tool_failures=0
        write('UPDATE ringagent_tool_logs SET status=?,output_json=?,finished_at=? WHERE id=?',('completed',encode(output),now(),call_id))
        await run.events.put(('tool_result',{'call_id':call_id,'name':name,'status':'completed','card':output}))
        return encode(output)
    except asyncio.CancelledError:
        write('UPDATE ringagent_tool_logs SET status=?,error_code=?,finished_at=? WHERE id=?',('interrupted','RUN_INTERRUPTED',now(),call_id))
        raise
    except Exception as exc:
        run.consecutive_tool_failures=getattr(run,'consecutive_tool_failures',0)+1
        if run.consecutive_tool_failures>=3:run.loop_detected=True
        code = exc.code if isinstance(exc,AppError) else 'INPUT_INVALID' if isinstance(exc,ValidationError) else 'TOOL_TIMEOUT' if isinstance(exc,TimeoutError) else 'TOOL_EXECUTION_FAILED'
        message = exc.message if isinstance(exc,AppError) else '工具输入不符合已注册格式，请检查必要字段' if isinstance(exc,ValidationError) else '该科研步骤超时，已有结果已保留；请说明缺失输入或稍后重试，不要反复调用' if isinstance(exc,TimeoutError) else '科研工具未完成，请检查当前研究输入'
        output = {'kind':'error','data':{'code':code,'message':message},'links':[],'requires_confirmation':False}
        write('UPDATE ringagent_tool_logs SET status=?,output_json=?,error_code=?,finished_at=? WHERE id=?',('failed',encode(output),code,now(),call_id))
        await run.events.put(('tool_result',{'call_id':call_id,'name':name,'status':'failed','card':output}))
        return encode(output)

def build_tools(names=None):
    tools=[]
    for name,(model,_,description) in TOOL_REGISTRY.items():
        if names is not None and name not in names:continue
        async def invoke(wrapper,raw,tool_name=name):
            return await execute_tool(wrapper.context,tool_name,raw)
        tools.append(FunctionTool(name=name,description=description,
            params_json_schema=ensure_strict_json_schema(model.model_json_schema()),on_invoke_tool=invoke))
    return tools
