"""Owner-scoped, CSRF-protected workbench enzyme-design routes."""
from fastapi import APIRouter, Request
from .auth import require_user, require_write
from . import context as study_context, design, structure_analysis, structures

router = APIRouter(prefix='/api/v1/studies')

@router.get('/{study_id}/design-context')
async def context(request: Request, study_id: str):
    return {'data': await design.get_design_context(require_user(request)['id'], study_id), 'meta': {}}

@router.post('/{study_id}/design-candidates')
async def propose(request: Request, study_id: str):
    user = require_write(request)
    body = await request.json()
    if not isinstance(body, dict):
        from .errors import AppError
        raise AppError('INPUT_INVALID', '设计输入格式无效', 422)
    result = await design.propose_candidates(user['id'], study_id, body.get('goal', 'catalytic_performance'),
        body.get('custom_goal', ''), body.get('selected_positions'),
        'en' if request.headers.get('accept-language', '').startswith('en') else 'zh')
    return {'data': result, 'meta': {}}

@router.post('/{study_id}/design-candidates/{candidate_id}:accept')
async def accept(request: Request, study_id: str, candidate_id: str):
    user = require_write(request)
    body = await request.json()
    return {'data': design.accept_candidate(user['id'], study_id, candidate_id, body.get('expected_revision')), 'meta': {}}

@router.post('/{study_id}/variants:validate')
async def validate_variant(request: Request, study_id: str):
    user = require_write(request)
    body = await request.json()
    ctx = study_context.get_context(user['id'], study_id)
    if not ctx.get('enzyme_id'):
        from .errors import AppError
        raise AppError('ENZYME_NOT_FOUND', '请先选择研究蛋白', 422)
    protein = structures.enzyme(ctx['enzyme_id'])
    data = design.validate_variant_design(
        protein,
        mutations=body.get('mutations'),
        truncation=body.get('truncation'),
        structure=ctx.get('structure'),
        chain_id=body.get('chain_id'),
    )
    return {'data': data, 'meta': {}}

@router.post('/{study_id}/structure-analysis/terminal-disorder')
async def terminal_disorder(request: Request, study_id: str):
    user = require_write(request)
    body = await request.json()
    data = structure_analysis.detect_terminal_disorder(
        user['id'],
        study_id,
        structure_id=body.get('structure_id'),
        chain_id=body.get('chain_id'),
        plddt_threshold=float(body.get('plddt_threshold', 50.0)),
        min_rigid_run=int(body.get('min_rigid_run', 5)),
    )
    return {'data': data, 'meta': {}}

@router.post('/{study_id}/structure-analysis/homolog-active-sites')
async def homolog_active_sites(request: Request, study_id: str):
    user = require_write(request)
    body = await request.json()
    data = structure_analysis.map_homolog_active_sites(
        user['id'],
        study_id,
        homolog_pdb_id=body.get('homolog_pdb_id'),
        homolog_sequence=body.get('homolog_sequence'),
        homolog_annotations=body.get('homolog_annotations'),
        homolog_name=body.get('homolog_name'),
        homolog_structure_id=body.get('homolog_structure_id'),
        min_identity_pct=float(body.get('min_identity_pct', 25.0)),
    )
    return {'data': data, 'meta': {}}
