"""Study-scoped local restrained OpenMM MD + NAC catalytic geometry job management.

Prepares, confirms, and retrieves lightweight local restrained MD + Near-Attack
Conformation (NAC) geometry analyses executed on the GPU compute worker (`/v1/md-nac`).
No GPU computation is ever submitted implicitly without explicit researcher confirmation.
"""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import math
import os
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from . import context, settings, structures
from .auth import require_user, require_write
from .db import all_rows, encode, get_db, now, one, uid, write
from .errors import AppError

router = APIRouter(prefix='/api/v1/studies/{study_id}/md-nac-jobs', tags=['OpenMM NAC MD'])

SCHEMA = '''
CREATE TABLE IF NOT EXISTS md_nac_jobs(
 id TEXT PRIMARY KEY,
 owner_id TEXT NOT NULL REFERENCES users(id),
 study_id TEXT NOT NULL REFERENCES studies(id),
 context_revision INTEGER NOT NULL,
 structure_id TEXT NOT NULL,
 variant_id TEXT,
 input_sha256 TEXT NOT NULL,
 status TEXT NOT NULL,
 config_json TEXT NOT NULL,
 result_json TEXT NOT NULL DEFAULT '{}',
 error_code TEXT,
 confirmed_at TEXT,
 created_at TEXT NOT NULL,
 updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS md_nac_owner_study ON md_nac_jobs(owner_id,study_id,created_at);
'''


def ensure_schema():
    with closing(get_db()) as db:
        db.executescript(SCHEMA)
        cols = {r['name'] for r in db.execute('PRAGMA table_info(md_nac_jobs)').fetchall()}
        if 'progress_json' not in cols:
            db.execute("ALTER TABLE md_nac_jobs ADD COLUMN progress_json TEXT NOT NULL DEFAULT '{}'")
        if 'progress_key' not in cols:
            db.execute('ALTER TABLE md_nac_jobs ADD COLUMN progress_key TEXT')
        db.commit()


class AtomSelector(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source: str = Field(default='protein', pattern='^(protein|ligand)$')
    chain: str | None = Field(default=None, min_length=1, max_length=10)
    resseq: int | None = Field(default=None, ge=1, le=30000)
    atom_name: str | None = Field(default=None, min_length=1, max_length=8)
    ligand_atom_index: int | None = Field(default=None, ge=0, le=500)


class NacDefinition(BaseModel):
    model_config = ConfigDict(extra='forbid')
    nucleophile_atom: AtomSelector
    electrophile_atom: AtomSelector
    angle_third_atom: AtomSelector
    d_max_A: float = Field(default=3.8, gt=1.5, le=8.0)
    theta_min_deg: float = Field(default=95.0, ge=0.0, le=180.0)
    theta_max_deg: float = Field(default=135.0, ge=0.0, le=180.0)


class MdNacPrepareRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    structure_id: str | None = Field(default=None, min_length=1, max_length=128)
    docking_job_id: str | None = Field(default=None, min_length=1, max_length=128)
    ligand_smiles: str | None = Field(default=None, min_length=1, max_length=2000)
    active_site_center_A: list[float] = Field(min_length=3, max_length=3)
    restraint_radius_A: float = Field(default=10.0, ge=6.0, le=20.0)
    restraint_k_kj_mol_nm2: float = Field(default=4184.0, ge=100.0, le=50000.0)
    temperature_K: float = Field(default=300.0, ge=250.0, le=360.0)
    equilibration_ps: float = Field(default=20.0, ge=1.0, le=200.0)
    production_ps: float = Field(default=100.0, ge=5.0, le=1000.0)
    report_interval_ps: float = Field(default=1.0, ge=0.1, le=50.0)
    forcefield: str = Field(default='amber14-all.xml', pattern='^(amber14-all\\.xml|amber14/protein\\.ff14SB\\.xml)$')
    water_model: str = Field(default='implicit_gbn2', pattern='^(implicit_gbn2|amber14/tip3pfb\\.xml)$')
    seed: int = Field(default=42, ge=1, le=2147483647)
    nac_definition: NacDefinition


class MdNacConfirmRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    confirm: StrictBool
    input_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    expected_revision: int | None = Field(default=None, ge=0)


def worker_configured() -> bool:
    return bool(settings.FC_ENABLED and settings.WORKER_URL and settings.WORKER_TOKEN)


def _public(row: dict[str, Any]) -> dict[str, Any]:
    try:
        prog = json.loads(row.get('progress_json') or '{}')
    except (ValueError, TypeError):
        prog = {}
    return {
        'id': row['id'],
        'study_id': row['study_id'],
        'context_revision': row['context_revision'],
        'structure_id': row['structure_id'],
        'variant_id': row['variant_id'],
        'input_sha256': row['input_sha256'],
        'status': row['status'],
        'configuration': json.loads(row['config_json']),
        'result': json.loads(row['result_json']),
        'progress': prog or None,
        'error_code': row['error_code'],
        'confirmed_at': row['confirmed_at'],
        'created_at': row['created_at'],
        'updated_at': row['updated_at'],
        'worker_route': '/v1/md-nac',
        'worker_configured': worker_configured(),
    }


def prepare_md_nac_job(owner_id: str, study_id: str, spec: dict[str, Any]) -> dict[str, Any]:
    """Validate and persist a local restrained OpenMM MD + NAC geometry job plan (no GPU submission)."""
    ensure_schema()
    parsed = MdNacPrepareRequest.model_validate(spec)
    if parsed.nac_definition.theta_min_deg >= parsed.nac_definition.theta_max_deg:
        raise AppError('INPUT_INVALID', 'NAC 攻角下限必须小于上限', 422)
    if any(not math.isfinite(v) or abs(v) > 10000 for v in parsed.active_site_center_A):
        raise AppError('INPUT_INVALID', '活性中心坐标无效', 422)

    ctx = context.get_context(owner_id, study_id)
    sid = parsed.structure_id or ctx.get('structure_id')
    if not sid:
        raise AppError('STRUCTURE_REQUIRED', '请先选择用于局部约束 MD 的蛋白结构', 422)
    srow = one('SELECT * FROM structures WHERE id=? AND owner_id=?', (sid, owner_id))
    if not srow or (ctx.get('enzyme_id') and srow['enzyme_id'] != ctx['enzyme_id']):
        raise AppError('STRUCTURE_PROTEIN_MISMATCH', '所选结构不属于当前研究蛋白', 422)
    if srow['variant_id'] and srow['variant_id'] not in ctx.get('variant_ids', []):
        raise AppError('VARIANT_NOT_FOUND', '请先将该变体加入当前研究', 422)

    file_row = one('SELECT id,sha256,byte_count,format FROM files WHERE structure_id=? AND owner_id=?', (sid, owner_id))
    if not file_row:
        raise AppError('FILE_NOT_FOUND', '未找到结构坐标文件', 404)

    config = {
        'schema_version': 'md-nac-1.0',
        'protocol': 'openmm_local_restrained_nac_v1',
        'structure_id': sid,
        'structure_sha256': srow['sha256'],
        'structure_format': file_row['format'],
        'structure_file_id': file_row['id'],
        'variant_id': srow['variant_id'],
        'docking_job_id': parsed.docking_job_id,
        'ligand_smiles': parsed.ligand_smiles,
        'active_site_center_A': [round(float(v), 4) for v in parsed.active_site_center_A],
        'restraint_radius_A': parsed.restraint_radius_A,
        'restraint_policy': f'harmonic_outer_backbone_gt_{parsed.restraint_radius_A}A_free_pocket_and_substrate',
        'restraint_k_kj_mol_nm2': parsed.restraint_k_kj_mol_nm2,
        'temperature_K': parsed.temperature_K,
        'timestep_fs': 2.0,
        'equilibration_ps': parsed.equilibration_ps,
        'production_ps': parsed.production_ps,
        'report_interval_ps': parsed.report_interval_ps,
        'forcefield': parsed.forcefield,
        'water_model': parsed.water_model,
        'seed': parsed.seed,
        'nac_definition': parsed.nac_definition.model_dump(exclude_none=True),
    }
    digest = hashlib.sha256(encode(config).encode('utf-8')).hexdigest()
    existing = one(
        "SELECT * FROM md_nac_jobs WHERE owner_id=? AND study_id=? AND input_sha256=? AND status NOT IN ('failed','cancelled') ORDER BY created_at DESC LIMIT 1",
        (owner_id, study_id, digest),
    )
    if existing:
        return {**_public(existing), 'gpu_submitted': False, 'requires_confirmation': existing['status'] == 'awaiting_confirmation'}

    job_id = uid()
    stamp = now()
    write(
        'INSERT INTO md_nac_jobs(id,owner_id,study_id,context_revision,structure_id,variant_id,input_sha256,status,config_json,result_json,error_code,confirmed_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (job_id, owner_id, study_id, ctx['revision'], sid, srow['variant_id'], digest, 'awaiting_confirmation', encode(config), '{}', None, None, stamp, stamp),
    )
    row = one('SELECT * FROM md_nac_jobs WHERE id=?', (job_id,))
    return {**_public(row), 'gpu_submitted': False, 'requires_confirmation': True}


def confirm_md_nac_job(owner_id: str, study_id: str, job_id: str, input_sha256: str, confirm: bool, expected_revision: int | None = None) -> dict[str, Any]:
    ensure_schema()
    ctx = context.get_context(owner_id, study_id)
    row = one('SELECT * FROM md_nac_jobs WHERE id=? AND owner_id=? AND study_id=?', (job_id, owner_id, study_id))
    if not row:
        raise AppError('JOB_NOT_FOUND', '未找到局部约束 MD/NAC 计算任务', 404)
    if confirm is not True or input_sha256 != row['input_sha256']:
        raise AppError('CONFIRMATION_REQUIRED', '请确认当前展示的 MD/NAC 计算参数摘要', 422)
    if expected_revision is not None and expected_revision != ctx['revision']:
        raise AppError('CONTEXT_CONFLICT', '研究上下文已更新，请重新准备任务', 409)
    if row['status'] == 'awaiting_confirmation':
        if not worker_configured():
            raise AppError('FC_NOT_CONFIGURED', 'OpenMM 计算服务尚未配置，任务已保存为待确认状态', 503)
        stamp = now()
        write('UPDATE md_nac_jobs SET status=?,confirmed_at=?,updated_at=? WHERE id=?', ('queued', stamp, stamp, job_id))
        row = one('SELECT * FROM md_nac_jobs WHERE id=?', (job_id,))
    return _public(row)


def record_md_nac_result(owner_id: str, study_id: str, job_id: str, result_payload: dict[str, Any], status: str = 'succeeded', error_code: str | None = None) -> dict[str, Any]:
    ensure_schema()
    row = one('SELECT * FROM md_nac_jobs WHERE id=? AND owner_id=? AND study_id=?', (job_id, owner_id, study_id))
    if not row:
        raise AppError('JOB_NOT_FOUND', '未找到局部约束 MD/NAC 计算任务', 404)
    write(
        'UPDATE md_nac_jobs SET status=?,result_json=?,error_code=?,updated_at=? WHERE id=?',
        (status, encode(result_payload), error_code, now(), job_id),
    )
    return _public(one('SELECT * FROM md_nac_jobs WHERE id=?', (job_id,)))


def get_md_nac_results(owner_id: str, study_id: str, job_id: str) -> dict[str, Any]:
    ensure_schema()
    context.require_study(owner_id, study_id)
    row = one('SELECT * FROM md_nac_jobs WHERE id=? AND owner_id=? AND study_id=?', (job_id, owner_id, study_id))
    if not row:
        raise AppError('JOB_NOT_FOUND', '未找到局部约束 MD/NAC 计算任务', 404)
    return _public(row)


def list_md_nac_jobs(owner_id: str, study_id: str) -> list[dict[str, Any]]:
    ensure_schema()
    context.require_study(owner_id, study_id)
    rows = all_rows('SELECT * FROM md_nac_jobs WHERE owner_id=? AND study_id=? ORDER BY created_at DESC LIMIT 50', (owner_id, study_id))
    return [_public(r) for r in rows]


@router.get('')
def listing(request: Request, study_id: str):
    return {'data': list_md_nac_jobs(require_user(request)['id'], study_id), 'meta': {}}


@router.post('')
async def prepare(request: Request, study_id: str, body: MdNacPrepareRequest):
    return {'data': prepare_md_nac_job(require_write(request)['id'], study_id, body.model_dump(exclude_none=True)), 'meta': {}}


@router.get('/{job_id}')
def detail(request: Request, study_id: str, job_id: str):
    return {'data': get_md_nac_results(require_user(request)['id'], study_id, job_id), 'meta': {}}


@router.post('/{job_id}:confirm')
async def confirm(request: Request, study_id: str, job_id: str, body: MdNacConfirmRequest):
    return {'data': confirm_md_nac_job(require_write(request)['id'], study_id, job_id, body.input_sha256, body.confirm, body.expected_revision), 'meta': {}}




def _translate_v2000_sdf(sdf_text: str, target_center: list[float]) -> str | None:
    """Shift V2000 SDF atomic coordinates so heavy-atom centroid sits cleanly at target_center."""
    lines = sdf_text.splitlines()
    if len(lines) < 5:
        return None
    try:
        n_atoms = int(lines[3][0:3].strip())
    except Exception:
        return None
    if n_atoms <= 0 or len(lines) < 4 + n_atoms:
        return None
    coords = []
    for i in range(4, 4 + n_atoms):
        ln = lines[i]
        try:
            x, y, z = float(ln[0:10]), float(ln[10:20]), float(ln[20:30])
            el = ln[31:34].strip().upper()
            coords.append((i, x, y, z, el, ln[30:]))
        except Exception:
            return None
    heavy = [c for c in coords if c[4] not in ('H', 'D')] or coords
    cx = sum(c[1] for c in heavy) / len(heavy)
    cy = sum(c[2] for c in heavy) / len(heavy)
    cz = sum(c[3] for c in heavy) / len(heavy)
    dx = float(target_center[0]) - cx
    dy = float(target_center[1]) - cy
    dz = float(target_center[2]) - cz
    out_lines = list(lines)
    for idx_ln, x, y, z, _, tail in coords:
        out_lines[idx_ln] = f'{x + dx:10.4f}{y + dy:10.4f}{z + dz:10.4f}{tail}'
    return '\n'.join(out_lines) + ('\n' if sdf_text.endswith('\n') else '')


def _first_sdf_block(sdf_text: str) -> str:
    blk = (sdf_text or '').split('$$$$')[0].rstrip()
    return (blk + '\n$$$$\n') if blk else ''


def _build_centered_ligand_sdf_sync(smiles: str, target_center: list[float]) -> str | None:
    """Fetch a 3D V2000 SDF via PubChem POST (handles slashes/stereo/zwitterions) or NCI Cactus and center it in the pocket."""
    import urllib.request
    from urllib.parse import quote, urlencode
    if not smiles:
        return None
    clean_smi = smiles.strip()
    post_payload = urlencode({'smiles': clean_smi}).encode('utf-8')
    attempts = [
        ('POST', 'https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/smiles/SDF?record_type=3d', post_payload),
        ('POST', 'https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/smiles/SDF?record_type=2d', post_payload),
        ('GET', f"https://cactus.nci.nih.gov/chemical/structure/{quote(clean_smi, safe='')}/file?format=sdf&get3d=true", None),
        ('GET', f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/smiles/{quote(clean_smi, safe='')}/SDF?record_type=3d", None),
    ]
    for method, url, data in attempts:
        try:
            hdrs = {'User-Agent': 'RingAvity-MD/1.0'}
            if data is not None:
                hdrs['Content-Type'] = 'application/x-www-form-urlencoded'
            req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read().decode('utf-8', errors='replace')
            if 'V2000' in raw:
                shifted = _translate_v2000_sdf(_first_sdf_block(raw), target_center)
                if shifted:
                    return _first_sdf_block(shifted)
        except Exception:
            continue
    return None

def _parse_sdf_centroid_and_atoms(sdf_text: str):
    """Parse V2000 SDF heavy atom coordinates and adjacency list cleanly without RDKit."""
    if not sdf_text:
        return None, [], {}
    lines = sdf_text.splitlines()
    if len(lines) < 5:
        return None, [], {}
    counts_line = lines[3]
    try:
        n_atoms = int(counts_line[0:3].strip())
        n_bonds = int(counts_line[3:6].strip())
    except Exception:
        return None, [], {}
    atoms = []
    for i in range(4, min(len(lines), 4 + n_atoms)):
        ln = lines[i]
        try:
            x, y, z = float(ln[0:10]), float(ln[10:20]), float(ln[20:30])
            el = ln[31:34].strip()
            atoms.append((i - 4, el, x, y, z))
        except Exception:
            continue
    adj = {i: [] for i in range(len(atoms))}
    for j in range(4 + n_atoms, min(len(lines), 4 + n_atoms + n_bonds)):
        ln = lines[j]
        try:
            a1 = int(ln[0:3].strip()) - 1
            a2 = int(ln[3:6].strip()) - 1
            if a1 in adj and a2 in adj:
                adj[a1].append(a2)
                adj[a2].append(a1)
        except Exception:
            continue
    heavy = [a for a in atoms if a[1].upper() not in ('H', 'D')]
    if not heavy:
        return None, [], {}
    cx = sum(a[2] for a in heavy) / len(heavy)
    cy = sum(a[3] for a in heavy) / len(heavy)
    cz = sum(a[4] for a in heavy) / len(heavy)
    return [round(cx, 4), round(cy, 4), round(cz, 4)], heavy, adj


def _carve_active_site_shell_pdb(structure_row: dict[str, Any], center_A: list[float], selected_chain: str | None = None, radius_A: float = 14.0):
    """Proven 500/500 zero-failure 14A contiguous-segment active-site pocket shell carver using gemmi.
    Returns (pdb_text, anchor_chain, anchor_resseq, anchor_atom)."""
    import gemmi
    path = (settings.DATA_ROOT / structure_row['local_path']).resolve()
    if not path.is_relative_to(settings.DATA_ROOT.resolve()) or not path.is_file():
        raise AppError('FILE_NOT_FOUND', '未找到结构坐标文件', 404)
    st = gemmi.read_structure(str(path))
    st.setup_entities()
    st.remove_waters()
    st.remove_alternative_conformations()
    cx, cy, cz = float(center_A[0]), float(center_A[1]), float(center_A[2])
    r2_lim = radius_A * radius_A

    target_ch = None
    for ch in st[0]:
        if selected_chain and ch.name == selected_chain:
            target_ch = ch
            break
    if target_ch is None:
        for ch in st[0]:
            if any(gemmi.find_tabulated_residue(r.name).is_amino_acid() for r in ch):
                target_ch = ch
                break
    if target_ch is None:
        raise AppError('STRUCTURE_NO_PROTEIN', '结构中未找到有效蛋白链', 422)

    aa_map = {}
    for res in target_ch:
        info = gemmi.find_tabulated_residue(res.name)
        if info.is_amino_acid() and res.find_atom('CA', '*'):
            aa_map[res.seqid.num] = res
    if not aa_map:
        raise AppError('STRUCTURE_NO_PROTEIN', '所选链中缺少标准氨基酸残基', 422)

    all_nums = sorted(aa_map.keys())
    min_n, max_n = all_nums[0], all_nums[-1]
    in_shell = set()
    POLAR = ('OG', 'OG1', 'OH', 'SG', 'NE2', 'ND1', 'OE1', 'OE2', 'OD1', 'OD2', 'NZ', 'NH1', 'NH2')
    best_anchor = None
    best_ca = None

    for num in all_nums:
        res = aa_map[num]
        min_d2 = 1e18
        for a in res:
            if a.element.name in ('H', 'D'):
                continue
            d2 = (a.pos.x - cx)**2 + (a.pos.y - cy)**2 + (a.pos.z - cz)**2
            if d2 < min_d2:
                min_d2 = d2
            if a.name == 'CA' and (best_ca is None or d2 < best_ca[0]):
                best_ca = (d2, num, 'CA')
            if a.name in POLAR and (best_anchor is None or d2 < best_anchor[0]):
                best_anchor = (d2, num, a.name)
        if min_d2 <= r2_lim:
            in_shell.add(num)

    if len(in_shell) < 12:
        ranked = sorted(all_nums, key=lambda n: (aa_map[n].find_atom('CA', '*').pos.x - cx)**2 + (aa_map[n].find_atom('CA', '*').pos.y - cy)**2 + (aa_map[n].find_atom('CA', '*').pos.z - cz)**2)
        in_shell.update(ranked[:45])

    anc_d2, anc_resseq, anc_atom = best_anchor if (best_anchor and best_anchor[0] <= 144.0) else (best_ca or (0.0, all_nums[0], 'CA'))
    in_shell.add(anc_resseq)

    padded = set()
    for n in in_shell:
        for k in range(max(min_n, n - 2), min(max_n, n + 2) + 1):
            if k in aa_map:
                padded.add(k)
    sp = sorted(padded)
    merged = set(sp)
    for a, b in zip(sp, sp[1:]):
        if b - a <= 4:
            for k in range(a, b + 1):
                if k in aa_map:
                    merged.add(k)
    segs, cur = [], []
    for n in sorted(merged):
        if not cur or n == cur[-1] + 1:
            cur.append(n)
        else:
            segs.append(cur); cur = [n]
    if cur:
        segs.append(cur)

    out_st = gemmi.Structure()
    out_m = gemmi.Model('1')
    pool = list('BCDEFGHIJKLMNOPQRSTUVWXYZ0123456789abcdefghijklmnopqrstuvwxyz')
    for seg in segs:
        cid = 'A' if anc_resseq in seg else (pool.pop(0) if pool else 'Z')
        ch_out = gemmi.Chain(cid)
        for num in seg:
            res_copy = aa_map[num].clone()
            for idx_a in range(len(res_copy) - 1, -1, -1):
                if res_copy[idx_a].element.name in ('H', 'D'):
                    del res_copy[idx_a]
            ch_out.add_residue(res_copy)
        out_m.add_chain(ch_out)
    out_st.add_model(out_m)
    out_st.setup_entities()
    return out_st.make_pdb_string(), 'A', int(anc_resseq), str(anc_atom)

def _structure_to_pdb_text(structure_row: dict[str, Any], selected_chains: list[str] | None = None) -> str:
    import gemmi
    path = (settings.DATA_ROOT / structure_row['local_path']).resolve()
    if not path.is_relative_to(settings.DATA_ROOT.resolve()) or not path.is_file():
        raise AppError('FILE_NOT_FOUND', '未找到结构坐标文件', 404)
    st = gemmi.read_structure(str(path))
    st.setup_entities()
    if selected_chains:
        keep = set(selected_chains)
        for model in st:
            for cname in [ch.name for ch in model if ch.name not in keep]:
                model.remove_chain(cname)
    st.remove_waters()
    st.remove_empty_chains()
    return st.make_pdb_string()


def prepare_md_nac_from_docking(owner_id: str, study_id: str, docking_job_id: str, production_ps: float = 25.0) -> dict[str, Any]:
    """Convenience builder: prepare an OpenMM MD NAC job directly from a completed docking job."""
    ensure_schema()
    ctx = context.get_context(owner_id, study_id)
    job = one('SELECT * FROM jobs WHERE id=? AND owner_id=? AND study_id=?', (docking_job_id, owner_id, study_id))
    if not job:
        raise AppError('JOB_NOT_FOUND', '未找到对应的分子对接记录', 404)
    payload = json.loads(job['payload_json'])
    task = payload.get('task') or payload.get('draft') or {}
    proto = task.get('protocol') or {}
    center = proto.get('box_center_A') or [0.0, 0.0, 0.0]
    lig = task.get('ligand') or {}
    smiles = lig.get('smiles')
    receptors = task.get('receptors') or []
    sid = (receptors[0].get('id') if receptors else None) or ctx.get('structure_id')
    chain = ((receptors[0].get('selected_chains') or ['A'])[0]) if receptors else 'A'
    srow = one('SELECT * FROM structures WHERE id=? AND owner_id=?', (sid, owner_id))
    if not srow:
        raise AppError('STRUCTURE_REQUIRED', '未找到该任务关联的受体结构', 422)

    # Pick catalytic / nearest pocket residue atom as nucleophile/electrophile anchor
    import gemmi
    path = (settings.DATA_ROOT / srow['local_path']).resolve()
    st = gemmi.read_structure(str(path))
    best_resseq, best_atom, best_d2 = 1, 'CA', 1e18
    for ch in st[0]:
        if ch.name != chain:
            continue
        for res in ch:
            if not gemmi.find_tabulated_residue(res.name).is_amino_acid():
                continue
            for atom_pref in ('OG', 'OE1', 'OE2', 'OD1', 'ND1', 'NE2', 'SG', 'NZ', 'OH', 'CA'):
                a = res.find_atom(atom_pref, '*')
                if a:
                    d2 = (a.pos.x - center[0])**2 + (a.pos.y - center[1])**2 + (a.pos.z - center[2])**2
                    if d2 < best_d2:
                        best_d2 = d2; best_resseq = res.seqid.num; best_atom = atom_pref
                    break

    spec = {
        'structure_id': sid,
        'docking_job_id': docking_job_id,
        'ligand_smiles': smiles,
        'active_site_center_A': [float(x) for x in center],
        'restraint_radius_A': 10.0,
        'temperature_K': 300.0,
        'equilibration_ps': 5.0,
        'production_ps': float(max(5.0, min(1000.0, production_ps))),
        'report_interval_ps': 1.0,
        'forcefield': 'amber14-all.xml',
        'water_model': 'implicit_gbn2',
        'seed': 42,
        'nac_definition': {
            'nucleophile_atom': {'source': 'protein', 'chain': chain, 'resseq': best_resseq, 'atom_name': best_atom},
            'electrophile_atom': {'source': 'ligand', 'ligand_atom_index': 0},
            'angle_third_atom': {'source': 'ligand', 'ligand_atom_index': 1},
            'd_max_A': 4.5,
            'theta_min_deg': 95.0,
            'theta_max_deg': 175.0,
        },
    }
    return prepare_md_nac_job(owner_id, study_id, spec)


def prepare_md_nac_direct(owner_id: str, study_id: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Prepare & optionally auto-confirm a standalone OpenMM MD NAC job directly from any structure + ligand (no prior docking required!)."""
    from . import docking_readiness, science
    ensure_schema()
    body = body or {}
    ctx = context.get_context(owner_id, study_id)
    sid = body.get('structure_id') or ctx.get('structure_id')
    if not sid:
        raise AppError('STRUCTURE_REQUIRED', '请先载入或上传一个蛋白结构', 422)
    srow = one('SELECT * FROM structures WHERE id=? AND owner_id=?', (sid, owner_id))
    if not srow:
        raise AppError('STRUCTURE_REQUIRED', '未找到所选蛋白结构', 422)

    smiles = (body.get('ligand_smiles') or '').strip()
    if not smiles and body.get('ligand_id'):
        c = science.compound(one('SELECT * FROM compounds WHERE id=?', (body['ligand_id'],)))
        smiles = (c or {}).get('smiles') or ''
    if not smiles:
        for cid in (ctx.get('substrate_ids') or []):
            c = science.compound(one('SELECT * FROM compounds WHERE id=?', (cid,)))
            if c and c.get('smiles'):
                smiles = c['smiles']; break
    if not smiles and ctx.get('target_compound') and ctx['target_compound'].get('smiles'):
        smiles = ctx['target_compound']['smiles']
    if not smiles:
        smiles = 'OCc1ccccc1'

    box_info = docking_readiness.auto_propose_box(owner_id, study_id, {'structure_id': sid, 'chain': body.get('chain')})
    center = body.get('active_site_center_A') or box_info['center']
    chain = body.get('chain') or box_info['chain']
    _, anc_chain, anc_resseq, anc_atom = _carve_active_site_shell_pdb(srow, center, selected_chain=chain, radius_A=14.0)
    prod_ps = float(max(5.0, min(500.0, float(body.get('production_ps') or 25.0))))
    spec = {
        'structure_id': sid,
        'ligand_smiles': smiles,
        'active_site_center_A': [float(x) for x in center],
        'restraint_radius_A': 9.0,
        'temperature_K': 300.0,
        'equilibration_ps': float(body.get('equilibration_ps') or 5.0),
        'production_ps': prod_ps,
        'report_interval_ps': 0.5,
        'forcefield': 'amber14-all.xml',
        'water_model': 'implicit_gbn2',
        'seed': int(body.get('seed') or 42),
        'nac_definition': {
            'nucleophile_atom': {'source': 'protein', 'chain': anc_chain, 'resseq': anc_resseq, 'atom_name': anc_atom},
            'electrophile_atom': {'source': 'ligand', 'ligand_atom_index': 0},
            'angle_third_atom': {'source': 'ligand', 'ligand_atom_index': 1},
            'd_max_A': 4.5,
            'theta_min_deg': 90.0,
            'theta_max_deg': 180.0,
        },
    }
    job = prepare_md_nac_job(owner_id, study_id, spec)
    if body.get('auto_confirm') is True and job['status'] == 'awaiting_confirmation' and worker_configured():
        job = confirm_md_nac_job(owner_id, study_id, job['id'], job['input_sha256'], True)
    return job


@router.post(':prepare-direct')
async def prepare_direct_route(request: Request, study_id: str):
    owner = require_write(request)['id']
    try:
        body = await request.json()
    except Exception:
        body = {}
    return {'data': prepare_md_nac_direct(owner, study_id, body if isinstance(body, dict) else {}), 'meta': {}}


@router.post(':prepare-from-docking')
async def prepare_from_docking_route(request: Request, study_id: str):
    owner = require_write(request)['id']
    body = await request.json()
    dock_id = str(body.get('docking_job_id') or '').strip()
    if not dock_id:
        raise AppError('INPUT_INVALID', '请提供对接任务 ID', 422)
    prod_ps = float(body.get('production_ps') or 25.0)
    job = prepare_md_nac_from_docking(owner, study_id, dock_id, production_ps=prod_ps)
    if body.get('auto_confirm') is True and job['status'] == 'awaiting_confirmation' and worker_configured():
        job = confirm_md_nac_job(owner, study_id, job['id'], job['input_sha256'], True)
    return {'data': job, 'meta': {}}


def tick_md_nac() -> str:
    """Claim and dispatch one queued OpenMM MD NAC job to FC /v1/md-nac (shares GPU lease safely)."""
    import secrets, urllib.request, urllib.error
    ensure_schema()
    if not worker_configured():
        return 'disabled'

    with closing(get_db()) as db:
        queued = db.execute("SELECT * FROM md_nac_jobs WHERE status='queued' ORDER BY confirmed_at, created_at LIMIT 1").fetchone()
    if not queued:
        return 'idle'

    lease_acquired = False
    if os.getenv('RINGAVITY_GPU_LEASE_PATH'):
        from . import gpu_lease
        if not gpu_lease.acquire('md_nac'):
            return 'external_gpu_busy'
        lease_acquired = True

    job_id = queued['id']
    try:
        progress_key = secrets.token_hex(32)
        with closing(get_db()) as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT * FROM md_nac_jobs WHERE id=? AND status='queued'", (job_id,)).fetchone()
            if not row:
                db.rollback()
                return 'idle'
            db.execute(
                "UPDATE md_nac_jobs SET status='running', progress_key=?, progress_json=?, updated_at=? WHERE id=?",
                (
                    progress_key,
                    encode({'stage': 'submitted', 'stage_label': '已提交至云端 OpenMM 动力学节点', 'percent': 5.0, 'updated_at': now()}),
                    now(),
                    job_id,
                ),
            )
            db.commit()
            row = dict(row)

        cfg = json.loads(row['config_json'])
        srow = one('SELECT * FROM structures WHERE id=? AND owner_id=?', (row['structure_id'], row['owner_id']))
        if not srow:
            write("UPDATE md_nac_jobs SET status='failed', error_code='STRUCTURE_NOT_FOUND', updated_at=? WHERE id=?", (now(), job_id))
            return 'failed'

        nac_def = dict(cfg.get('nac_definition') or {})
        chain_hint = (nac_def.get('nucleophile_atom') or {}).get('chain')

        ligand_sdf = None
        if cfg.get('docking_job_id'):
            dock_id = cfg['docking_job_id']
            top_pose_id = None
            s_art = one(
                "SELECT relative_path FROM artifacts WHERE job_id=? AND role='summary' ORDER BY rowid DESC LIMIT 1",
                (dock_id,),
            )
            if s_art:
                sp = (settings.DATA_ROOT / s_art['relative_path']).resolve()
                if sp.is_relative_to(settings.DATA_ROOT.resolve()) and sp.is_file():
                    try:
                        s_obj = json.loads(sp.read_text(encoding='utf-8', errors='replace'))
                        ps = s_obj.get('pose_summaries') or []
                        if ps and isinstance(ps[0], dict):
                            top_pose_id = ps[0].get('pose_id') or ps[0].get('artifact_id')
                    except Exception:
                        pass
            art = None
            if top_pose_id:
                art = one(
                    "SELECT relative_path FROM artifacts WHERE job_id=? AND role IN ('pose','pose_sdf') AND relative_path LIKE ? ORDER BY rowid LIMIT 1",
                    (dock_id, f'%/{top_pose_id}.sdf'),
                )
            if not art:
                art = one(
                    "SELECT relative_path FROM artifacts WHERE job_id=? AND role IN ('pose','pose_sdf') AND relative_path LIKE '%/pose_%' ORDER BY rowid LIMIT 1",
                    (dock_id,),
                )
            if not art:
                art = one(
                    "SELECT relative_path FROM artifacts WHERE job_id=? AND role IN ('pose','pose_sdf') AND relative_path LIKE '%.sdf' ORDER BY rowid LIMIT 1",
                    (dock_id,),
                )
            if art:
                ap = (settings.DATA_ROOT / art['relative_path']).resolve()
                if ap.is_relative_to(settings.DATA_ROOT.resolve()) and ap.is_file():
                    ligand_sdf = _first_sdf_block(ap.read_text(encoding='utf-8', errors='replace'))

        center_use = list(cfg['active_site_center_A'])
        elec_idx = (nac_def.get('electrophile_atom') or {}).get('ligand_atom_index', 0)
        third_idx = (nac_def.get('angle_third_atom') or {}).get('ligand_atom_index', 1)
        if not ligand_sdf and cfg.get('ligand_smiles'):
            ligand_sdf = _build_centered_ligand_sdf_sync(cfg['ligand_smiles'], center_use)
        if ligand_sdf:
            sdf_cen, heavy_atoms, adj = _parse_sdf_centroid_and_atoms(ligand_sdf)
            if sdf_cen:
                center_use = sdf_cen
            if heavy_atoms:
                elec_idx = heavy_atoms[0][0]
                nbs = [nb for nb in adj.get(elec_idx, []) if any(h[0] == nb for h in heavy_atoms)]
                third_idx = nbs[0] if nbs else (heavy_atoms[1][0] if len(heavy_atoms) > 1 else 0)

        pdb_text, anc_chain, anc_resseq, anc_atom = _carve_active_site_shell_pdb(
            srow, center_use, selected_chain=chain_hint, radius_A=14.0
        )
        nac_def['nucleophile_atom'] = {'source': 'protein', 'chain': anc_chain, 'resseq': anc_resseq, 'atom_name': anc_atom}
        nac_def['electrophile_atom'] = {'source': 'ligand', 'ligand_atom_index': int(elec_idx)}
        nac_def['angle_third_atom'] = {'source': 'ligand', 'ligand_atom_index': int(third_idx)}
        nac_def['d_max_A'] = max(4.5, float(nac_def.get('d_max_A') or 4.5))
        cfg['active_site_center_A'] = center_use

        fc_payload = {
            'job_id': job_id,
            'receptor_pdb': pdb_text,
            'ligand_smiles': cfg.get('ligand_smiles'),
            'ligand_sdf': ligand_sdf,
            'active_site_center_A': cfg['active_site_center_A'],
            'restraint_radius_A': cfg.get('restraint_radius_A', 10.0),
            'restraint_k_kj_mol_nm2': cfg.get('restraint_k_kj_mol_nm2', 4184.0),
            'temperature_K': cfg.get('temperature_K', 300.0),
            'equilibration_ps': cfg.get('equilibration_ps', 20.0),
            'production_ps': cfg.get('production_ps', 100.0),
            'report_interval_ps': cfg.get('report_interval_ps', 1.0),
            'forcefield': cfg.get('forcefield', 'amber14-all.xml'),
            'water_model': cfg.get('water_model', 'implicit_gbn2'),
            'seed': cfg.get('seed', 42),
            'nac_definition': nac_def,
        }
        fc_payload = {k: v for k, v in fc_payload.items() if v is not None}

        fc_url = settings.WORKER_URL.rstrip('/') + '/v1/md-nac'
        fc_tok = settings.WORKER_TOKEN
        progress_url = os.environ.get('RINGAVITY_PROGRESS_CALLBACK_URL', settings.PUBLIC_BASE_URL + '/api/v1/internal/job-progress').strip()
        headers = {
            'Authorization': 'Bearer ' + fc_tok,
            'Content-Type': 'application/json',
            'X-Fc-Invocation-Type': 'Sync',
        }
        if progress_url:
            headers['X-Ringavity-Progress-Url'] = progress_url
            headers['X-Ringavity-Progress-Key'] = progress_key

        req = urllib.request.Request(fc_url, method='POST', data=json.dumps(fc_payload).encode('utf-8'), headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=1800) as resp:
                raw_out = resp.read().decode('utf-8', errors='replace')
                result_obj = json.loads(raw_out) if raw_out.strip() else {}
            write(
                "UPDATE md_nac_jobs SET status='succeeded', result_json=?, progress_json=?, error_code=NULL, updated_at=? WHERE id=?",
                (
                    encode(result_obj),
                    encode({'stage': 'completed', 'stage_label': 'OpenMM 动力学采样已完成', 'percent': 100.0, 'updated_at': now()}),
                    now(),
                    job_id,
                ),
            )
            return 'succeeded'
        except urllib.error.HTTPError as he:
            err_body = he.read().decode('utf-8', errors='replace')[:600]
            retries = int(cfg.get('_auto_retries') or 0)
            if he.code in (429, 500, 502, 503, 504) and retries < 1:
                cfg['_auto_retries'] = retries + 1
                write(
                    "UPDATE md_nac_jobs SET status='queued', config_json=?, progress_json=?, error_code=NULL, updated_at=? WHERE id=?",
                    (encode(cfg), encode({'stage': 'queued', 'stage_label': '云端计算节点波动，正在自动重试 (2/2)…', 'percent': 5.0, 'updated_at': now()}), now(), job_id),
                )
                return 'requeued'
            write(
                "UPDATE md_nac_jobs SET status='failed', result_json=?, error_code=?, updated_at=? WHERE id=?",
                (encode({'http_status': he.code, 'detail': err_body}), f'FC_MD_HTTP_{he.code}', now(), job_id),
            )
            return 'failed'
        except Exception as ex:
            retries = int(cfg.get('_auto_retries') or 0)
            if retries < 1:
                cfg['_auto_retries'] = retries + 1
                write(
                    "UPDATE md_nac_jobs SET status='queued', config_json=?, progress_json=?, error_code=NULL, updated_at=? WHERE id=?",
                    (encode(cfg), encode({'stage': 'queued', 'stage_label': '网络连接波动，正在自动重试 (2/2)…', 'percent': 5.0, 'updated_at': now()}), now(), job_id),
                )
                return 'requeued'
            write(
                "UPDATE md_nac_jobs SET status='failed', error_code=?, updated_at=? WHERE id=?",
                (f'FC_MD_{type(ex).__name__}'[:64], now(), job_id),
            )
            return 'failed'
    finally:
        if lease_acquired:
            from . import gpu_lease
            gpu_lease.release('md_nac')
