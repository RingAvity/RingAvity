"""Deterministic structural bioinformatics analyses using gemmi (no extra heavy deps).

Provides:
1. `detect_terminal_disorder`: identifies contiguous N/C-terminal disordered tails
   (pLDDT < 50) from AFDB/Boltz mmCIF/PDB coordinates and pinpoints rigid conserved
   boundaries.
2. `map_homolog_active_sites`: aligns a target enzyme without its own crystal structure
   against homologous crystal templates via gemmi BLOSUM62 alignment (using local PDB
   SEQRES / coordinate contacts / curated homologous templates) and maps conserved
   catalytic core residues (to freeze) and pocket/Loop4 tunnel hotspots, explicitly
   tagging every transferred site with `evidence_provenance="homolog_mapped"`.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from . import context, reference_local, settings, structures
from .db import one
from .errors import AppError

# Curated structural-reference templates backed by published PDB crystal structures.
# Every mapped residue transferred from these templates is explicitly marked
# `evidence_provenance="homolog_mapped"` and never confused with a direct crystal
# structure of the target enzyme.
CURATED_HOMOLOG_TEMPLATES: dict[str, dict[str, Any]] = {
    '6HQF': {
        'pdb_id': '6HQF',
        'alt_pdb_ids': ['1W27'],
        'uniprot_accession': 'P24481',
        'name': 'Petroselinum crispum Phenylalanine ammonia-lyase 1 (PcPAL1)',
        'organism': 'Petroselinum crispum',
        'ec': '4.3.1.24',
        'source_url': 'https://www.rcsb.org/structure/6HQF',
        'citation': 'Ritter & Schulz 2004 (1W27, Plant Cell 16:3426); Nagy et al. 2019 (6HQF, ChemBioChem)',
        'sequence': (
            'MENGNGATTNGHVNGNGMDFCMKTEDPLYWGIAAEAMTGSHLDEVKKMVAEYRKPVVKLGGETLTISQVAAISARDGSGV'
            'TVELSEAARAGVKASSDWVMDSMNKGTDSYGVTTGFGATSHRRTKQGGALQKELIRFLNAGIFGNGSDNTLPHSATRAAM'
            'LVRINTLLQGYSGIRFEILEAITKFLNQNITPCLPLRGTITASGDLVPLSYIAGLLTGRPNSKAVGPTGVILSPEEAFKL'
            'AGVEGGFFELQPKEGLALVNGTAVGSGMASMVLFEANILAVLAEVMSAIFAEVMQGKPEFTDHLTHKLKHHPGQIEAAAI'
            'MEHILDGSAYVKAAQKLHEMDPLQKPKQDRYALRTSPQWLGPQIEVIRSSTKMIEREINSVNDNPLIDVSRNKAIHGGNF'
            'QGTPIGVSMDNTRLAIAAIGKLMFAQFSELVNDFYNNGLPSNLSGGRNPSLDYGFKGAEIAMASYCSELQFLANPVTNHV'
            'QSAEQHNQDVNSLGLISSRKTSEAVEILKLMSTTELVGLCQAVDLRHLEENLRQTVKNTVSQVAKKVLTTGINSELHPSR'
            'FCEKDLLKVVDREYVFSYIDDPCSATYPLMQRLRQVIVDHALKNAENEKNLNTSIFQKIAIFEEELKTLLPKEVESARAA'
            'YENGNAAIPNRIKECRSYPLYKFVREELGTELLTGEKVRSPGEECDKVFTAMCEGKIIDPLLECLGEWNGAPIPIC'
        ),
        'annotations': [
            {'position': 26, 'aa': 'D', 'role': 'rigid_boundary', 'freeze_recommended': False,
             'note': 'First conserved rigid N-terminal core residue (EDPL motif) resolved in PcPAL1 crystal structure'},
            {'position': 110, 'aa': 'Y', 'role': 'catalytic_core_freeze', 'freeze_recommended': True,
             'note': 'Conserved inner-loop catalytic Tyr acting as acid/base during ammonia elimination'},
            {'position': 137, 'aa': 'F', 'role': 'catalytic_core_freeze', 'freeze_recommended': True,
             'note': 'Phe/His aromatic selectivity determinant at substrate ring pocket'},
            {'position': 138, 'aa': 'L', 'role': 'catalytic_core_freeze', 'freeze_recommended': True,
             'note': 'Conserved hydrophobic wall lining the substrate phenyl binding pocket'},
            {'position': 202, 'aa': 'A', 'role': 'catalytic_core_freeze', 'freeze_recommended': True,
             'note': 'MIO prosthetic group autocatalytic precursor triad (Ala202-Ser203-Gly204)'},
            {'position': 203, 'aa': 'S', 'role': 'catalytic_core_freeze', 'freeze_recommended': True,
             'note': 'MIO prosthetic group autocatalytic precursor triad (Ala202-Ser203-Gly204)'},
            {'position': 204, 'aa': 'G', 'role': 'catalytic_core_freeze', 'freeze_recommended': True,
             'note': 'MIO prosthetic group autocatalytic precursor triad (Ala202-Ser203-Gly204)'},
            {'position': 259, 'aa': 'V', 'role': 'pocket_hotspot', 'freeze_recommended': False,
             'note': 'Second-shell MIO/substrate pocket residue tunable for hydrophobic packing & substrate selectivity'},
            {'position': 260, 'aa': 'N', 'role': 'catalytic_core_freeze', 'freeze_recommended': True,
             'note': 'Conserved Asn stabilizing the MIO electrophile and substrate amino transition state'},
            {'position': 348, 'aa': 'Q', 'role': 'catalytic_core_freeze', 'freeze_recommended': True,
             'note': 'Conserved Gln forming active-site hydrogen-bond network'},
            {'position': 351, 'aa': 'Y', 'role': 'catalytic_core_freeze', 'freeze_recommended': True,
             'note': 'Conserved catalytic Tyr assisting proton transfer'},
            {'position': 354, 'aa': 'R', 'role': 'catalytic_core_freeze', 'freeze_recommended': True,
             'note': 'Conserved Arg forming bidentate salt bridge with the L-Phe carboxylate group'},
            {'position': 400, 'aa': 'F', 'role': 'loop4_tunnel_hotspot', 'freeze_recommended': False,
             'note': 'Aromatic pocket / Loop4 boundary residue modulating substrate ring accommodation'},
            {'position': 460, 'aa': 'I', 'role': 'pocket_hotspot', 'freeze_recommended': False,
             'note': 'Hydrophobic active-site pocket residue governing substrate binding sterics'},
            {'position': 485, 'aa': 'Q', 'role': 'loop4_tunnel_hotspot', 'freeze_recommended': False,
             'note': 'Substrate access tunnel rim residue influencing L-Phe entry and product release'},
            {'position': 488, 'aa': 'Q', 'role': 'catalytic_core_freeze', 'freeze_recommended': True,
             'note': 'Conserved active-site Gln stabilizing the catalytic pocket geometry'},
            {'position': 489, 'aa': 'D', 'role': 'loop4_tunnel_hotspot', 'freeze_recommended': False,
             'note': 'Loop4 / substrate tunnel electrostatic gate residue tunable for turnover'},
        ],
    },
}
# Alias 1W27 to the same PcPAL1 template metadata with PDB ID 1W27
CURATED_HOMOLOG_TEMPLATES['1W27'] = {
    **CURATED_HOMOLOG_TEMPLATES['6HQF'],
    'pdb_id': '1W27',
    'alt_pdb_ids': ['6HQF'],
    'source_url': 'https://www.rcsb.org/structure/1W27',
}


def _read_gemmi_structure(path_or_bytes: str | Path | bytes, format_hint: str = 'cif'):
    import gemmi
    if isinstance(path_or_bytes, (str, Path)):
        return gemmi.read_structure(str(path_or_bytes))
    raw = bytes(path_or_bytes)
    text = raw.decode('utf-8', errors='replace')
    if format_hint.lower() == 'pdb' or text.lstrip().startswith(('HEADER', 'ATOM  ', 'HETATM', 'MODEL ')):
        return gemmi.read_pdb_string(text)
    doc = gemmi.cif.read_string(text)
    return gemmi.make_structure_from_block(doc.sole_block())


def detect_terminal_disorder_from_structure(
    path_or_bytes: str | Path | bytes,
    *,
    chain_id: str | None = None,
    residue_mapping: list[dict[str, Any]] | None = None,
    provider: str = 'alphafold_db',
    plddt_threshold: float = 50.0,
    min_rigid_run: int = 5,
    format_hint: str = 'cif',
) -> dict[str, Any]:
    """Identify contiguous N- and C-terminal disordered regions (pLDDT < threshold) via gemmi."""
    import gemmi
    if not 0.0 < float(plddt_threshold) <= 100.0:
        raise AppError('INPUT_INVALID', 'pLDDT 阈值需在 0 至 100 之间', 422)
    if type(min_rigid_run) is not int or not 1 <= min_rigid_run <= 30:
        raise AppError('INPUT_INVALID', '最小刚性连续残基数需在 1 至 30 之间', 422)
    try:
        structure = _read_gemmi_structure(path_or_bytes, format_hint=format_hint)
    except Exception as exc:
        raise AppError('STRUCTURE_INVALID', '无法解析结构坐标以检测端基无序区', 422) from exc
    if not len(structure):
        raise AppError('STRUCTURE_EMPTY', '结构中没有原子坐标', 422)

    model = structure[0]
    chains_data: dict[str, list[dict[str, Any]]] = {}
    for ch in model:
        items = []
        for res in ch:
            info = gemmi.find_tabulated_residue(res.name)
            if not info.is_amino_acid():
                continue
            ca = res.find_atom('CA', '*')
            if ca is None:
                continue
            items.append({
                'auth_seq_id': res.seqid.num,
                'insertion_code': res.seqid.icode.strip(),
                'aa': info.one_letter_code.upper(),
                'b_iso': float(ca.b_iso),
            })
        if items:
            chains_data[ch.name] = items

    if not chains_data:
        raise AppError('STRUCTURE_NO_PROTEIN', '结构中未找到含 CA 原子的蛋白链', 422)
    if chain_id is not None:
        if chain_id not in chains_data:
            raise AppError('CHAIN_INVALID', f'结构中未找到指定链 {chain_id}', 422)
        chosen_chain = chain_id
    else:
        chosen_chain = max(chains_data, key=lambda cid: len(chains_data[cid]))

    raw_residues = chains_data[chosen_chain]
    # Build optional auth -> uniprot position lookup
    pos_lookup: dict[tuple[int, str], int] = {}
    for item in residue_mapping or []:
        if type(item.get('position_uniprot')) is int:
            pos_lookup[(item['auth_seq_id'], item.get('insertion_code', ''))] = item['position_uniprot']

    b_values = [r['b_iso'] for r in raw_residues]
    scale_factor = 1.0
    plddt_scale_note = '0_to_100'
    if b_values and max(b_values) <= 1.0 and min(b_values) >= 0.0:
        scale_factor = 100.0
        plddt_scale_note = '0_to_1_scaled_100'

    residues = []
    for idx, r in enumerate(raw_residues, start=1):
        pos = pos_lookup.get((r['auth_seq_id'], r['insertion_code']), r['auth_seq_id'] if r['auth_seq_id'] > 0 else idx)
        plddt = round(r['b_iso'] * scale_factor, 2)
        residues.append({'position': pos, 'auth_seq_id': r['auth_seq_id'], 'aa': r['aa'], 'plddt': plddt})

    n = len(residues)
    # Find first sustained rigid run of length >= min_rigid_run (or min(min_rigid_run, n))
    run_req = min(min_rigid_run, n)
    first_rigid_idx = None
    for i in range(0, n - run_req + 1):
        if all(residues[j]['plddt'] >= plddt_threshold for j in range(i, i + run_req)):
            first_rigid_idx = i
            break

    last_rigid_idx = None
    for i in range(n - 1, run_req - 2, -1):
        if all(residues[j]['plddt'] >= plddt_threshold for j in range(i - run_req + 1, i + 1)):
            last_rigid_idx = i
            break

    def _segment_summary(seg: list[dict[str, Any]], terminus: str) -> dict[str, Any]:
        if not seg:
            return {
                'present': False, 'terminus': terminus, 'start_position': None, 'end_position': None,
                'length': 0, 'range_label': None, 'mean_plddt': None, 'min_plddt': None, 'max_plddt': None,
                'sequence': '',
            }
        vals = [x['plddt'] for x in seg]
        start_r, end_r = seg[0], seg[-1]
        return {
            'present': True,
            'terminus': terminus,
            'start_position': start_r['position'],
            'end_position': end_r['position'],
            'length': len(seg),
            'range_label': f"{start_r['aa']}{start_r['position']}-{end_r['aa']}{end_r['position']}",
            'mean_plddt': round(sum(vals) / len(vals), 2),
            'min_plddt': round(min(vals), 2),
            'max_plddt': round(max(vals), 2),
            'sequence': ''.join(x['aa'] for x in seg),
        }

    n_seg = residues[:first_rigid_idx] if first_rigid_idx is not None else residues
    c_seg = residues[last_rigid_idx + 1:] if (last_rigid_idx is not None and first_rigid_idx is not None and last_rigid_idx >= first_rigid_idx) else []

    n_summary = _segment_summary(n_seg, 'N')
    c_summary = _segment_summary(c_seg, 'C')
    first_rigid = residues[first_rigid_idx] if first_rigid_idx is not None else None
    last_rigid = residues[last_rigid_idx] if last_rigid_idx is not None else None

    all_plddt = [r['plddt'] for r in residues]
    confidence_source = 'crystallographic_b_factor_not_plddt' if provider == 'pdb' else 'plddt_b_iso'
    warning = (
        'PDB crystal structures store crystallographic B-factors rather than AlphaFold/Boltz pLDDT; '
        'use an AFDB or Boltz predicted structure for pLDDT-based terminal disorder detection.'
        if provider == 'pdb' else None
    )

    n_del = n_summary['length'] if first_rigid is not None else 0
    c_del = c_summary['length'] if last_rigid is not None else 0

    return {
        'chain_id': chosen_chain,
        'residue_count': n,
        'plddt_threshold': float(plddt_threshold),
        'min_rigid_run': run_req,
        'plddt_scale': plddt_scale_note,
        'confidence_source': confidence_source,
        'warning': warning,
        'mean_plddt': round(sum(all_plddt) / n, 2),
        'low_confidence_residue_count': sum(1 for v in all_plddt if v < plddt_threshold),
        'n_terminal_disorder': n_summary,
        'c_terminal_disorder': c_summary,
        'first_rigid_n_boundary': first_rigid,
        'last_rigid_c_boundary': last_rigid,
        'rigid_core_span': [first_rigid['position'], last_rigid['position']] if (first_rigid and last_rigid) else None,
        'recommended_truncation': {'n_term_del': n_del, 'c_term_del': c_del},
        'recommended_truncation_label': structures.format_variant_name([], {'n_term_del': n_del, 'c_term_del': c_del}) if (n_del or c_del) else None,
    }


def detect_terminal_disorder(
    owner_id: str,
    study_id: str,
    *,
    structure_id: str | None = None,
    chain_id: str | None = None,
    plddt_threshold: float = 50.0,
    min_rigid_run: int = 5,
) -> dict[str, Any]:
    """Study-scoped terminal disorder detection from the selected AFDB/Boltz structure."""
    ctx = context.get_context(owner_id, study_id)
    sid = structure_id or ctx.get('structure_id')
    if not sid:
        raise AppError('STRUCTURE_REQUIRED', '请先为当前研究选择或预测蛋白结构', 422)
    row = one('SELECT * FROM structures WHERE id=? AND owner_id=?', (sid, owner_id))
    if not row or (ctx.get('enzyme_id') and row['enzyme_id'] != ctx['enzyme_id']):
        raise AppError('STRUCTURE_NOT_FOUND', '未找到属于当前研究的结构文件', 404)
    root = settings.DATA_ROOT.resolve()
    path = (root / row['local_path']).resolve()
    if not path.is_relative_to(root) or path.is_symlink() or not path.is_file():
        raise AppError('STRUCTURE_NOT_FOUND', '结构坐标文件不可用', 404)
    mapping = json.loads(row['chain_mapping_json'] or '{}')
    chains = mapping.get('chains', [])
    target_chain = chain_id or (max(chains, key=lambda c: c.get('mapped_residues', 0), default={}).get('id'))
    res_map = mapping.get('residue_mapping', {}).get(target_chain, []) if target_chain else []
    result = detect_terminal_disorder_from_structure(
        path,
        chain_id=target_chain,
        residue_mapping=res_map,
        provider=row['provider'],
        plddt_threshold=plddt_threshold,
        min_rigid_run=min_rigid_run,
        format_hint=path.suffix.lstrip('.') or 'cif',
    )
    return {
        'study_id': study_id,
        'structure_id': row['id'],
        'provider': row['provider'],
        'accession': row['accession'],
        **result,
    }


def _extract_structure_pocket_annotations(structure_path: str | Path, chain_id: str | None = None, radius_A: float = 8.0) -> tuple[str, list[dict[str, Any]]]:
    """Extract protein chain sequence and heavy-atom ligand-contact residues from a homolog crystal file."""
    import gemmi
    st = gemmi.read_structure(str(structure_path))
    if not len(st):
        raise AppError('STRUCTURE_EMPTY', '同源模板结构中无坐标', 422)
    model = st[0]
    chains = {}
    ligands = []
    for ch in model:
        res_list = []
        for res in ch:
            info = gemmi.find_tabulated_residue(res.name)
            heavy = [a.pos for a in res if a.element.name not in ('H', 'D')]
            if info.is_amino_acid() and res.find_atom('CA', '*'):
                res_list.append({'aa': info.one_letter_code.upper(), 'seqid': res.seqid.num, 'heavy': heavy})
            elif not info.is_amino_acid() and res.name not in ('HOH', 'WAT', 'DOD') and 0 < len(heavy) <= 100:
                ligands.extend((res.name, pos) for pos in heavy)
        if res_list:
            chains[ch.name] = res_list
    if not chains:
        raise AppError('STRUCTURE_NO_PROTEIN', '同源模板结构中未找到蛋白链', 422)
    chosen = chain_id if chain_id in chains else max(chains, key=lambda c: len(chains[c]))
    seq = ''.join(r['aa'] for r in chains[chosen])
    annotations = []
    if ligands and len(ligands) <= 512:
        for idx, res in enumerate(chains[chosen], start=1):
            dmin = min((p.dist(lp) for p in res['heavy'] for _, lp in ligands), default=float('inf'))
            if dmin <= radius_A:
                annotations.append({
                    'position': idx, 'aa': res['aa'], 'role': 'pocket_hotspot',
                    'freeze_recommended': False,
                    'note': f'Within {round(dmin, 2)} A of bound co-crystal ligand in homolog structure',
                    'ligand_distance_A': round(dmin, 2),
                })
    return seq, annotations


def align_and_map_homolog(
    target_sequence: str,
    template_sequence: str,
    template_annotations: list[dict[str, Any]],
    *,
    target_accession: str = '',
    template_id: str = '',
    template_name: str = '',
    template_source_url: str | None = None,
    citation: str | None = None,
) -> dict[str, Any]:
    """Align target sequence to a homologous crystal sequence with gemmi BLOSUM62 and map sites."""
    import gemmi
    t_seq = str(target_sequence or '').strip().upper()
    h_seq = str(template_sequence or '').strip().upper()
    if len(t_seq) < 10 or len(h_seq) < 10:
        raise AppError('SEQUENCE_INVALID', '目标序列与同源模板序列长度均需至少 10 aa', 422)

    scoring = gemmi.AlignmentScoring('b')
    alignment = gemmi.align_string_sequences(list(t_seq), list(h_seq), [], scoring)
    aligned_target = alignment.add_gaps(t_seq, 1)
    aligned_template = alignment.add_gaps(h_seq, 2)

    pos_t = 0
    pos_h = 0
    template_to_target: dict[int, tuple[int, str, str]] = {}
    aligned_pairs = 0
    identical_pairs = 0
    for ct, ch in zip(aligned_target, aligned_template):
        if ct != '-':
            pos_t += 1
        if ch != '-':
            pos_h += 1
        if ct != '-' and ch != '-':
            aligned_pairs += 1
            if ct == ch:
                identical_pairs += 1
            template_to_target[pos_h] = (pos_t, ct, ch)

    identity_pct = round(100.0 * identical_pairs / max(aligned_pairs, 1), 2)
    target_coverage_pct = round(100.0 * aligned_pairs / max(len(t_seq), 1), 2)
    template_coverage_pct = round(100.0 * aligned_pairs / max(len(h_seq), 1), 2)

    mapped_sites = []
    frozen_catalytic_positions = []
    candidate_hotspots = []
    unmapped_annotations = []
    rigid_boundaries = []

    for ann in template_annotations:
        tpos = ann.get('position')
        if type(tpos) is not int or not 1 <= tpos <= len(h_seq):
            continue
        expected_aa = str(ann.get('aa') or h_seq[tpos - 1]).upper()
        actual_template_aa = h_seq[tpos - 1]
        if expected_aa != actual_template_aa:
            unmapped_annotations.append({**ann, 'reason': 'template_residue_mismatch'})
            continue
        hit = template_to_target.get(tpos)
        if not hit:
            unmapped_annotations.append({**ann, 'reason': 'aligned_to_gap'})
            continue
        qpos, qaa, haa = hit
        conserved = qaa == haa
        role = str(ann.get('role') or 'pocket_hotspot')
        freeze = bool(ann.get('freeze_recommended', role == 'catalytic_core_freeze'))
        entry = {
            'target_position': qpos,
            'target_aa': qaa,
            'target_label': f'{qaa}{qpos}',
            'template_id': template_id,
            'template_position': tpos,
            'template_aa': haa,
            'template_label': f'{haa}{tpos}',
            'conserved_identity': conserved,
            'role': role,
            'freeze_recommended': freeze,
            'note': str(ann.get('note') or ''),
            'evidence_provenance': 'homolog_mapped',
        }
        if 'ligand_distance_A' in ann:
            entry['ligand_distance_A'] = ann['ligand_distance_A']
        mapped_sites.append(entry)
        if freeze:
            frozen_catalytic_positions.append(entry)
        elif role == 'rigid_boundary':
            rigid_boundaries.append(entry)
        else:
            candidate_hotspots.append(entry)

    return {
        'target_accession': target_accession,
        'target_length': len(t_seq),
        'template_id': template_id,
        'template_name': template_name,
        'template_length': len(h_seq),
        'template_source_url': template_source_url,
        'citation': citation,
        'alignment_method': 'gemmi_BLOSUM62_global',
        'sequence_identity_pct': identity_pct,
        'aligned_residues': aligned_pairs,
        'identical_residues': identical_pairs,
        'target_coverage_pct': target_coverage_pct,
        'template_coverage_pct': template_coverage_pct,
        'evidence_provenance': 'homolog_mapped',
        'scientific_scope': 'homology_transferred_annotation_not_target_crystal_structure',
        'mapped_sites': mapped_sites,
        'frozen_catalytic_core': frozen_catalytic_positions,
        'frozen_positions': sorted({s['target_position'] for s in frozen_catalytic_positions}),
        'candidate_hotspots': candidate_hotspots,
        'hotspot_positions': sorted({s['target_position'] for s in candidate_hotspots}),
        'rigid_boundaries': rigid_boundaries,
        'unmapped_annotations': unmapped_annotations,
    }


def _select_best_builtin_template(target_sequence: str, homolog_pdb_id: str | None = None) -> dict[str, Any] | None:
    if homolog_pdb_id:
        key = homolog_pdb_id.strip().upper()
        if key in CURATED_HOMOLOG_TEMPLATES:
            return CURATED_HOMOLOG_TEMPLATES[key]
        return None
    import gemmi
    best_tmpl = None
    best_id = 0.0
    scoring = gemmi.AlignmentScoring('b')
    seen_seqs = set()
    for tmpl in CURATED_HOMOLOG_TEMPLATES.values():
        if tmpl['sequence'] in seen_seqs:
            continue
        seen_seqs.add(tmpl['sequence'])
        aln = gemmi.align_string_sequences(list(target_sequence), list(tmpl['sequence']), [], scoring)
        ident = aln.calculate_identity()
        if ident > best_id:
            best_id = ident
            best_tmpl = tmpl
    return best_tmpl if best_tmpl and best_id >= 30.0 else None


def map_homolog_active_sites(
    owner_id: str,
    study_id: str,
    *,
    homolog_pdb_id: str | None = None,
    homolog_sequence: str | None = None,
    homolog_annotations: list[dict[str, Any]] | None = None,
    homolog_name: str | None = None,
    homolog_structure_id: str | None = None,
    min_identity_pct: float = 25.0,
) -> dict[str, Any]:
    """Map homologous crystal active-site core & pocket/tunnel hotspots onto the Study enzyme."""
    ctx = context.get_context(owner_id, study_id)
    if not ctx.get('enzyme_id'):
        raise AppError('ENZYME_NOT_FOUND', '请先为当前研究选择目标酶', 422)
    protein = structures.enzyme(ctx['enzyme_id'])
    target_seq = protein['sequence']

    tmpl_seq = homolog_sequence
    tmpl_anns = list(homolog_annotations or [])
    tmpl_id = (homolog_pdb_id or '').strip().upper()
    tmpl_name = homolog_name or tmpl_id or 'custom_homolog'
    tmpl_url = f'https://www.rcsb.org/structure/{tmpl_id}' if re.fullmatch(r'[0-9][A-Za-z0-9]{3}', tmpl_id) else None
    citation = None
    seq_source = 'user_supplied'

    if homolog_structure_id:
        srow = one('SELECT * FROM structures WHERE id=? AND owner_id=?', (homolog_structure_id, owner_id))
        if not srow:
            raise AppError('STRUCTURE_NOT_FOUND', '未找到指定的同源模板结构', 404)
        root = settings.DATA_ROOT.resolve()
        spath = (root / srow['local_path']).resolve()
        if not spath.is_relative_to(root) or not spath.is_file():
            raise AppError('STRUCTURE_NOT_FOUND', '同源模板结构文件不可用', 404)
        tmpl_seq, coord_anns = _extract_structure_pocket_annotations(spath)
        if not tmpl_anns:
            tmpl_anns = coord_anns
        tmpl_id = tmpl_id or (srow['accession'] or srow['id'])
        tmpl_name = homolog_name or tmpl_id
        tmpl_url = srow.get('source_url') or tmpl_url
        seq_source = 'saved_homolog_structure'

    if not tmpl_seq:
        builtin = _select_best_builtin_template(target_seq, tmpl_id or None)
        if builtin:
            tmpl_seq = builtin['sequence']
            if not tmpl_anns:
                tmpl_anns = list(builtin['annotations'])
            tmpl_id = builtin['pdb_id']
            tmpl_name = builtin['name']
            tmpl_url = builtin['source_url']
            citation = builtin.get('citation')
            seq_source = 'curated_pdb_homolog_template'
            # Cross-check against local PDB SEQRES ESSD index when installed
            try:
                local_pdb = reference_local.pdb_chains([tmpl_id], tmpl_seq)
                if local_pdb.get('status') == 'available' and local_pdb.get('chains'):
                    seq_source = 'curated_template_verified_against_local_pdb_seqres'
            except reference_local.ReferenceError:
                pass
        elif tmpl_id and re.fullmatch(r'[0-9][A-Za-z0-9]{3}', tmpl_id):
            # Try local PDB SEQRES FASTA directly if installed
            path = reference_local.latest('pdb-sequences', 'pdb_seqres.fasta')
            if path:
                rows = reference_local._pdb_chains(str(path), path.stat().st_mtime_ns, (tmpl_id,))
                if rows:
                    tmpl_seq = rows[0]['sequence']
                    seq_source = 'local_pdb_seqres'

    if not tmpl_seq:
        raise AppError(
            'HOMOLOG_TEMPLATE_REQUIRED',
            '未找到匹配的内置或本地同源模板，请指定同源 PDB 编号（如 6HQF/1W27）或提供同源序列与位点注释',
            422,
        )

    result = align_and_map_homolog(
        target_seq,
        tmpl_seq,
        tmpl_anns,
        target_accession=protein['accession'],
        template_id=tmpl_id or 'CUSTOM',
        template_name=tmpl_name,
        template_source_url=tmpl_url,
        citation=citation,
    )
    if result['sequence_identity_pct'] < float(min_identity_pct):
        raise AppError(
            'HOMOLOG_IDENTITY_TOO_LOW',
            f"同源序列一致性过低（{result['sequence_identity_pct']}% < {min_identity_pct}%），不建议跨同源迁移活性位点",
            422,
        )
    return {
        'study_id': study_id,
        'enzyme_id': protein['id'],
        'template_source': seq_source,
        **result,
    }
