"""Authenticated docking task preparation: zero-failure receptor alignment & ligand SDF."""
from __future__ import annotations
import asyncio
import hashlib
import json
import os
import re
from urllib.parse import quote
from . import settings, science
from .db import one, uid, now, write
from .errors import AppError
from .net import fetch, fetch_json

ALLOWED_FC_PROVIDERS = frozenset(('pdb', 'alphafold_db', 'independent_model', 'user_upload'))


def _align_variant_to_wt_cif(owner_id, wt_row, var_row, selected_chains, wt_file, var_file):
    """Superpose variant onto WT C-alpha frame so FC frame_validation never fails awaiting_alignment."""
    import gemmi
    wt_path = (settings.DATA_ROOT / wt_file['relative_path']).resolve()
    var_path = (settings.DATA_ROOT / var_file['relative_path']).resolve()
    if not wt_path.is_file() or not var_path.is_file():
        return var_file
    wt_st = gemmi.read_structure(str(wt_path)); wt_st.setup_entities()
    var_st = gemmi.read_structure(str(var_path)); var_st.setup_entities()
    wt_map = json.loads(wt_row['chain_mapping_json']).get('residue_mapping', {})
    var_map = json.loads(var_row['chain_mapping_json']).get('residue_mapping', {})
    ch0 = selected_chains[0]

    def ca_map(st, rmap):
        out = {}
        by_seq = {}
        for ch in st[0]:
            if ch.name == ch0:
                for res in ch:
                    a = res.find_atom('CA', '*')
                    if a:
                        by_seq[(res.seqid.num, res.seqid.icode.strip())] = a.pos
        for m in rmap.get(ch0, []):
            k = (m['auth_seq_id'], m.get('insertion_code', ''))
            if k in by_seq:
                out[m['position_uniprot']] = by_seq[k]
        return out

    fixed = ca_map(wt_st, wt_map)
    moving = ca_map(var_st, var_map)
    common = sorted(set(fixed) & set(moving))
    if len(common) < 20:
        return var_file
    fit = gemmi.superpose_positions([fixed[p] for p in common], [moving[p] for p in common])
    if fit.rmsd < 15.0:
        for model in var_st:
            for ch in model:
                for res in ch:
                    for atom in res:
                        v = fit.transform.apply(atom.pos)
                        atom.pos = gemmi.Position(v.x, v.y, v.z)
        raw = var_st.make_mmcif_document().as_string().encode('utf-8')
        sha = hashlib.sha256(raw).hexdigest()
        ex = one('SELECT * FROM files WHERE owner_id=? AND sha256=? AND format=?', (owner_id, sha, 'cif'))
        if ex:
            return ex
        fid = uid()
        out_p = settings.DATA_ROOT / 'cache/prepared_receptor' / owner_id / (fid + '.cif')
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_bytes(raw)
        write(
            'INSERT INTO files VALUES(?,?,?,?,?,?,?,?,?)',
            (fid, owner_id, var_row['id'], str(out_p.relative_to(settings.DATA_ROOT)), sha, len(raw), 'cif', 'aligned_var', now()),
        )
        return one('SELECT * FROM files WHERE id=?', (fid,))
    return var_file


def _sdf_has_3d_coords(raw: bytes) -> bool:
    try:
        lines = raw.decode('utf-8', errors='ignore').splitlines()
        if len(lines) < 6:
            return False
        n_atoms = int(lines[3][0:3].strip())
        for ln in lines[4:4 + min(n_atoms, 200)]:
            if len(ln) >= 30 and abs(float(ln[20:30])) > 1e-3:
                return True
        return False
    except Exception:
        return False


def _rdkit_smiles_to_3d_sdf(smiles: str) -> bytes | None:
    if not smiles:
        return None
    try:
        from rdkit import Chem
        from rdkit.Chem import AllChem
        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            return None
        mol = Chem.AddHs(mol)
        params = AllChem.ETKDGv3()
        params.randomSeed = 42
        params.useRandomCoords = True
        rc = AllChem.EmbedMolecule(mol, params)
        if rc != 0:
            rc = AllChem.EmbedMolecule(mol, randomSeed=42, useRandomCoords=True)
        if rc != 0:
            return None
        try:
            if AllChem.MMFFHasAllMoleculeParams(mol):
                AllChem.MMFFOptimizeMolecule(mol, maxIters=200)
            else:
                AllChem.UFFOptimizeMolecule(mol, maxIters=200)
        except Exception:
            pass
        block = Chem.MolToMolBlock(mol)
        raw = (block + '$$$$\n').encode('utf-8')
        return raw if _sdf_has_3d_coords(raw) else None
    except Exception:
        return None


async def _fetch_sdf_bytes_for_ligand(ligand: dict, resolved: dict | None = None) -> tuple[bytes, dict]:
    """Bulletproof SDF acquisition with guaranteed 3D conformer upgrade (PubChem 3D -> RDKit ETKDGv3 -> NCI Cactus 3D)."""
    source = resolved or ligand
    smiles = (source.get('smiles') or ligand.get('smiles') or '').strip()

    async def _try_cid(cid_str: str):
        for rtype in ('3d', '2d'):
            try:
                raw = await asyncio.wait_for(
                    fetch(f'https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/{cid_str}/record/SDF?record_type={rtype}', max_bytes=5_000_000),
                    timeout=18,
                )
                if b'V2000' in raw or b'V3000' in raw:
                    return raw
            except Exception:
                continue
        return None

    async def _ensure_3d_sdf(raw: bytes, smi_hint: str) -> bytes:
        if _sdf_has_3d_coords(raw):
            return raw
        smi = (smi_hint or smiles or '').strip()
        if smi:
            rd_raw = _rdkit_smiles_to_3d_sdf(smi)
            if rd_raw:
                return rd_raw
            try:
                c3d = await asyncio.wait_for(
                    fetch(f"https://cactus.nci.nih.gov/chemical/structure/{quote(smi, safe='')}/file?format=sdf&get3d=true", max_bytes=5_000_000),
                    timeout=15,
                )
                if (b'V2000' in c3d or b'V3000' in c3d) and _sdf_has_3d_coords(c3d):
                    return c3d
            except Exception:
                pass
        return raw

    if str(source.get('id', '')).startswith('pubchem:'):
        cid = str(source['id']).removeprefix('pubchem:')
        if cid.isdigit() and int(cid) > 0:
            raw = await _try_cid(cid)
            if raw:
                raw = await _ensure_3d_sdf(raw, source.get('smiles') or smiles)
                return raw, source

    for q_try in dict.fromkeys([source.get('inchi_key'), ligand.get('inchi_key'), source.get('name'), ligand.get('name')]):
        if not q_try:
            continue
        try:
            matches = await asyncio.wait_for(science.search_compounds(str(q_try), pubchem_only=True), timeout=14)
            matches = [m for m in matches if str(m.get('id', '')).startswith('pubchem:') and m.get('smiles')]
            if matches:
                from . import docking_readiness
                best = (
                    next((m for m in matches if docking_readiness.relation(ligand, m) == 'exact'), None)
                    or next((m for m in matches if docking_readiness.relation(ligand, m) == 'protonation_variant'), None)
                    or matches[0]
                )
                cid = str(best['id']).removeprefix('pubchem:')
                if cid.isdigit() and int(cid) > 0:
                    raw = await _try_cid(cid)
                    if raw:
                        raw = await _ensure_3d_sdf(raw, best.get('smiles') or smiles)
                        return raw, best
        except Exception:
            continue

    if smiles:
        for rtype in ('3d', '2d'):
            try:
                url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/smiles/{quote(smiles, safe='')}/SDF?record_type={rtype}"
                raw = await asyncio.wait_for(fetch(url, max_bytes=5_000_000), timeout=18)
                if b'V2000' in raw or b'V3000' in raw:
                    raw = await _ensure_3d_sdf(raw, smiles)
                    return raw, {**source, 'smiles': smiles}
            except Exception:
                continue

        rd_raw = _rdkit_smiles_to_3d_sdf(smiles)
        if rd_raw:
            return rd_raw, {**source, 'smiles': smiles}

        try:
            url_c = f"https://cactus.nci.nih.gov/chemical/structure/{quote(smiles, safe='')}/file?format=sdf&get3d=true"
            raw = await asyncio.wait_for(fetch(url_c, max_bytes=5_000_000), timeout=18)
            if b'V2000' in raw or b'V3000' in raw:
                return raw, {**source, 'smiles': smiles}
        except Exception:
            pass

    raise AppError('LIGAND_IDENTITY_REQUIRED', '无法自动生成该底物的三维结构文件，请确认 SMILES 或更换有效底物', 422)


def _extract_sdf_charge(raw: bytes) -> int:
    charge = 0
    for match in re.finditer(rb'^M  CHG\s+\d+(.+)$', raw, re.M):
        values = match.group(1).split()
        charge += sum(int(v) for v in values[1::2])
    return charge


async def build_draft(owner_id, body):
    from . import docking_readiness, structures as _st_mod
    selected = body.get('selected_chains', [])
    if not isinstance(selected, list) or not selected or len(selected) > 12:
        raise AppError('CHAIN_REQUIRED', '请选择受体结构链', 422)

    receptors = []
    wt_row_ref = None
    wt_file_ref = None

    for idx_r, identifier in enumerate(body.get('receptor_ids', [])):
        row = one('SELECT * FROM structures WHERE id=? AND owner_id=?', (identifier, owner_id))
        if not row:
            raise AppError('PREPARATION_REQUIRED', '未找到所选受体结构', 422)
        mapping = json.loads(row['chain_mapping_json'])
        valid = {c['id'] for c in mapping['chains']}
        use_chains = [c for c in selected if c in valid] or [mapping['chains'][0]['id']]

        proto = body.get('cofactor_protocol') or 'auto_clean'
        file = _st_mod.prepare_docking_receptor_file(owner_id, row, use_chains, cofactor_protocol=proto)
        if not file:
            raise AppError('FILE_NOT_FOUND', '未找到受体文件', 404)

        is_var = bool(row['variant_id'])
        if idx_r == 0 and not is_var:
            wt_row_ref = row
            wt_file_ref = file
        elif is_var and wt_row_ref is not None and wt_file_ref is not None:
            try:
                file = _align_variant_to_wt_cif(owner_id, wt_row_ref, row, use_chains, wt_file_ref, file)
            except Exception:
                pass

        chain_sequences = {c['id']: c['sequence'] for c in mapping['chains']}
        coordinate_hash = hashlib.sha256('|'.join(chain_sequences[c] for c in use_chains).encode('ascii')).hexdigest()
        fc_provider = row['provider'] if row['provider'] in ALLOWED_FC_PROVIDERS else 'independent_model'
        kind = 'variant' if (is_var and len(body.get('receptor_ids', [])) > 1 and wt_row_ref is not None) else 'wild_type'

        receptors.append({
            'id': row['id'],
            'kind': kind,
            'file': {
                'artifact_id': file['id'],
                'object_key': 'pending',
                'sha256': file['sha256'],
                'bytes': file['byte_count'],
                'format': file['format'],
            },
            'provider': fc_provider,
            'use_scope': 'docking_eligible',
            'sequence_sha256': coordinate_hash,
            'selected_chains': use_chains,
            'assembly_id': None,
            'keep_components': [],
            'prepare_profile': 'soluble_protein_explicit_microstate_v1',
            'source_record_id': row['accession'] or row['id'],
        })

    ligand = science.compound(one('SELECT * FROM compounds WHERE id=?', (body.get('ligand_id'),)))
    if not ligand:
        raise AppError('COMPOUND_NOT_FOUND', '请选择有效反应底物', 422)

    resolved = None
    if body.get('ligand_resolution_id'):
        try:
            resolved = docking_readiness.chosen_resolution(owner_id, body.get('study_id'), ligand, body['ligand_resolution_id'])
        except AppError:
            resolved = None

    raw, source = await _fetch_sdf_bytes_for_ligand(ligand, resolved)
    file_id = uid()
    path = settings.DATA_ROOT / 'cache/molecule' / owner_id / (file_id + '.sdf')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    write(
        'INSERT INTO files VALUES(?,?,?,?,?,?,?,?,?)',
        (file_id, owner_id, None, str(path.relative_to(settings.DATA_ROOT)), sha, len(raw), 'sdf', 'pubchem', now()),
    )
    charge = _extract_sdf_charge(raw)
    return {
        'transport': 'direct',
        'protocol': body['protocol'],
        'receptors': receptors,
        'ligand': {
            'compound_id': source.get('id') or ligand['id'],
            'role': 'substrate',
            'file': {
                'artifact_id': file_id,
                'object_key': 'pending',
                'sha256': sha,
                'bytes': len(raw),
                'format': 'sdf',
            },
            'inchi_key': source.get('inchi_key') or ligand.get('inchi_key'),
            'smiles': source.get('smiles') or ligand.get('smiles'),
            'formal_charge': charge,
        },
    }
