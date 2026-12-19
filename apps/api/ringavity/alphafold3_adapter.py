"""Open-source AlphaFold 3 JSON configuration adapter alongside live Boltz-2.1.

Exports strictly validated `dialect="alphafold3"` (version 2) JSON inputs ready for
open-source `google-deepmind/alphafold3` (`run_alphafold.py`), as well as optional
AlphaFold Server dialect exports, from any Study enzyme/variant + substrate/cofactor.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from . import boltz_prediction, context, science, structures
from .auth import require_user, require_write
from .db import encode, one
from .errors import AppError

router = APIRouter(prefix='/api/v1/studies/{study_id}/alphafold3-input', tags=['AlphaFold 3'])

CHAIN_POOL = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
SAFE_NAME_RE = re.compile(r'[^A-Za-z0-9_.-]+')
AMINO_ACIDS_RE = re.compile(r'^[ACDEFGHIKLMNPQRSTVWY]{10,5000}$')


class AF3LigandSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')
    smiles: str | None = Field(default=None, min_length=1, max_length=2000)
    ccd: str | None = Field(default=None, min_length=1, max_length=5)
    count: int = Field(default=1, ge=1, le=8)
    name: str | None = Field(default=None, max_length=120)


class AF3ExportRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    variant_id: str | None = Field(default=None, min_length=1, max_length=128)
    oligomer_count: int = Field(default=1, ge=1, le=8)
    ligands: list[AF3LigandSpec] | None = Field(default=None, max_length=8)
    include_study_substrate: bool = Field(default=True)
    model_seeds: list[int] = Field(default_factory=lambda: [1], min_length=1, max_length=5)
    dialect: str = Field(default='alphafold3', pattern='^(alphafold3|alphafoldserver)$')
    job_name: str | None = Field(default=None, min_length=1, max_length=120)


def _sanitize_job_name(name: str) -> str:
    cleaned = SAFE_NAME_RE.sub('_', str(name or 'ringavity_af3').strip()).strip('_')
    return (cleaned or 'ringavity_af3')[:120]


def build_af3_job(
    name: str,
    sequence: str,
    *,
    oligomer_count: int = 1,
    ligands: list[dict[str, Any]] | None = None,
    model_seeds: list[int] | tuple[int, ...] = (1,),
    bonded_atom_pairs: list[Any] | None = None,
    user_ccd: str | None = None,
    dialect: str = 'alphafold3',
) -> dict[str, Any] | list[dict[str, Any]]:
    """Build a valid open-source AlphaFold 3 JSON payload (or AlphaFold Server payload)."""
    seq = str(sequence or '').strip().upper()
    if not AMINO_ACIDS_RE.fullmatch(seq):
        raise AppError('SEQUENCE_INVALID', 'AlphaFold 3 导出需要 10 至 5000 个标准氨基酸序列', 422)
    if type(oligomer_count) is not int or not 1 <= oligomer_count <= 8:
        raise AppError('INPUT_INVALID', '寡聚体拷贝数需在 1 至 8 之间', 422)
    seeds = [int(s) for s in (model_seeds or [1])]
    if not 1 <= len(seeds) <= 5 or any(s < 1 or s > 2147483647 for s in seeds):
        raise AppError('INPUT_INVALID', 'modelSeeds 需包含 1 至 5 个正整数种子', 422)
    norm_ligands = boltz_prediction.normalize_boltz_ligands(ligands)
    safe_name = _sanitize_job_name(name)

    if dialect == 'alphafoldserver':
        sequences: list[dict[str, Any]] = [
            {'proteinChain': {'sequence': seq, 'count': oligomer_count}}
        ]
        for lig in norm_ligands:
            if 'ccd' in lig:
                sequences.append({'ligand': {'ligand': 'CCD_' + lig['ccd'], 'count': lig['count']}})
            else:
                # AlphaFold Server dialect only accepts CCD codes for ligands; keep explicit SMILES note out of schema
                raise AppError('AF3_SERVER_SMILES_UNSUPPORTED', 'AlphaFold Server 格式仅支持 CCD 配体；含 SMILES 请使用开源 alphafold3 格式', 422)
        return [{
            'name': safe_name,
            'modelSeeds': seeds,
            'sequences': sequences,
            'dialect': 'alphafoldserver',
            'version': 1,
        }]

    if dialect != 'alphafold3':
        raise AppError('INPUT_INVALID', '不支持的 AlphaFold 3 JSON 方言', 422)

    protein_ids = list(CHAIN_POOL[:oligomer_count])
    sequences_oss: list[dict[str, Any]] = [{
        'protein': {
            'id': protein_ids[0] if oligomer_count == 1 else protein_ids,
            'sequence': seq,
        }
    }]
    cursor = oligomer_count
    for lig in norm_ligands:
        count = lig['count']
        if cursor + count > len(CHAIN_POOL):
            raise AppError('INPUT_INVALID', '复合物总链数超出 26 条上限', 422)
        lig_ids = list(CHAIN_POOL[cursor:cursor + count])
        cursor += count
        lig_entry: dict[str, Any] = {'id': lig_ids[0] if count == 1 else lig_ids}
        if 'smiles' in lig:
            lig_entry['smiles'] = lig['smiles']
        else:
            lig_entry['ccdCodes'] = [lig['ccd']]
        sequences_oss.append({'ligand': lig_entry})

    return {
        'name': safe_name,
        'modelSeeds': seeds,
        'sequences': sequences_oss,
        'bondedAtomPairs': bonded_atom_pairs,
        'userCCD': user_ccd,
        'dialect': 'alphafold3',
        'version': 2,
    }


def export_study_af3_json(
    owner_id: str,
    study_id: str,
    *,
    variant_id: str | None = None,
    oligomer_count: int = 1,
    ligands: list[dict[str, Any]] | None = None,
    include_study_substrate: bool = True,
    model_seeds: list[int] | tuple[int, ...] = (1,),
    dialect: str = 'alphafold3',
    job_name: str | None = None,
) -> dict[str, Any]:
    """Export an open-source AlphaFold 3 JSON configuration for the current Study enzyme/variant."""
    ctx, sequence = boltz_prediction.validated_sequence(owner_id, study_id, variant_id)
    protein = structures.enzyme(ctx['enzyme_id'])
    variant_name = 'WT'
    truncation = {'n_term_del': 0, 'c_term_del': 0}
    mutations: list[dict[str, Any]] = []
    if variant_id:
        vrow = one('SELECT * FROM variants WHERE id=? AND owner_id=?', (variant_id, owner_id))
        if vrow:
            vpub = context.variant_public(vrow)
            variant_name = vpub['name']
            truncation = vpub['truncation']
            mutations = vpub['mutations']

    resolved_ligands = list(ligands) if ligands else []
    auto_substrate = None
    if not resolved_ligands and include_study_substrate and ctx.get('substrate_ids'):
        sub = science.compound(one('SELECT * FROM compounds WHERE id=?', (ctx['substrate_ids'][0],)))
        if sub and sub.get('smiles'):
            resolved_ligands.append({'smiles': sub['smiles'], 'count': oligomer_count, 'name': sub.get('name')})
            auto_substrate = {'compound_id': sub['id'], 'name': sub.get('name'), 'smiles': sub['smiles']}

    default_name = f"Ringavity_{protein['accession']}_{variant_name}"
    af3_input = build_af3_job(
        job_name or default_name,
        sequence,
        oligomer_count=oligomer_count,
        ligands=resolved_ligands,
        model_seeds=model_seeds,
        dialect=dialect,
    )
    payload_sha = hashlib.sha256(encode(af3_input).encode('utf-8')).hexdigest()
    return {
        'study_id': study_id,
        'enzyme_id': protein['id'],
        'enzyme_accession': protein['accession'],
        'variant_id': variant_id,
        'variant_name': variant_name,
        'mutations': mutations,
        'truncation': truncation,
        'sequence_length': len(sequence),
        'sequence_sha256': hashlib.sha256(sequence.encode('ascii')).hexdigest(),
        'oligomer_count': oligomer_count,
        'auto_substrate': auto_substrate,
        'dialect': dialect,
        'input_sha256': payload_sha,
        'af3_input': af3_input,
        'gpu_submitted': False,
    }


@router.get('')
def download_default_af3(
    request: Request,
    study_id: str,
    variant_id: str | None = None,
    oligomer_count: int = 1,
    dialect: str = 'alphafold3',
):
    owner = require_user(request)['id']
    exported = export_study_af3_json(
        owner,
        study_id,
        variant_id=variant_id,
        oligomer_count=oligomer_count,
        dialect=dialect,
    )
    filename = f"{_sanitize_job_name(exported['enzyme_accession'] + '_' + exported['variant_name'])}_af3.json"
    return Response(
        encode(exported['af3_input']),
        media_type='application/json',
        headers={'Content-Disposition': f'attachment; filename="{filename}"'},
    )


@router.post('')
async def generate_af3(request: Request, study_id: str, body: AF3ExportRequest):
    owner = require_write(request)['id']
    ligands = [item.model_dump(exclude_none=True) for item in body.ligands] if body.ligands else None
    exported = export_study_af3_json(
        owner,
        study_id,
        variant_id=body.variant_id,
        oligomer_count=body.oligomer_count,
        ligands=ligands,
        include_study_substrate=body.include_study_substrate,
        model_seeds=body.model_seeds,
        dialect=body.dialect,
        job_name=body.job_name,
    )
    return {'data': exported, 'meta': {}}
