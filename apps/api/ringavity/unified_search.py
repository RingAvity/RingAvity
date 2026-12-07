"""Unified compound + plant enzyme search and enzyme-first study creation."""
from __future__ import annotations

import asyncio
from contextlib import closing
import json
import re
from typing import Any
from urllib.parse import urlencode

from . import context, db, science, structures, uniprot_offline, uniprot_search_lite
from .db import all_rows, encode, get_db, now, one, uid
from .errors import AppError
from .net import fetch_json

UNIPROT_ACC_RE = re.compile(r'^(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})$', re.I)
EC_RE = re.compile(r'^(?:ec[:\s]*)?(\d+\.\d+\.\d+\.(?:\d+|-))$', re.I)

# High-value horticultural aromatic enzyme aliases -> (UniProt accession, fallback query)
ENZYME_ALIASES: dict[str, tuple[str, str]] = {
    'atpal1': ('P35510', 'PAL1 Arabidopsis thaliana'),
    'atpal2': ('P45724', 'PAL2 Arabidopsis thaliana'),
    'atpal3': ('P45725', 'PAL3 Arabidopsis thaliana'),
    'atpal4': ('Q9SS45', 'PAL4 Arabidopsis thaliana'),
    'pal1': ('P35510', 'phenylalanine ammonia-lyase 1'),
    'pcpal1': ('P24481', 'PAL1 Petroselinum crispum'),
    'csbpd': ('Q7X9A9', 'beta-primeverosidase Camellia sinensis'),
    'beta-primeverosidase': ('Q7X9A9', 'beta-primeverosidase'),
    'primeverosidase': ('Q7X9A9', 'beta-primeverosidase'),
    'bpd': ('Q7X9A9', 'beta-primeverosidase'),
    'atc4h': ('P92994', 'trans-cinnamate 4-monooxygenase Arabidopsis thaliana'),
    'at4cl1': ('Q42524', '4-coumarate--CoA ligase 1 Arabidopsis thaliana'),
    'phbamt': ('Q9SPV4', 'benzoic acid carboxyl methyltransferase'),
    'cbbeat': ('O64988', 'acetyl-CoA benzylalcohol acetyltransferase'),
    'beat': ('O64988', 'benzylalcohol O-acetyltransferase'),
    'beat1': ('O64988', 'benzylalcohol O-acetyltransferase'),
    'jsbeat1': ('UJH94663.1', 'Jasminum sambac BEAT1'),
    'jsbeat2': ('UJH94664.1', 'Jasminum sambac BEAT2'),
    'jsbeat': ('UJH94663.1', 'Jasminum sambac BEAT'),
    'ok507197': ('UJH94663.1', 'Jasminum sambac BEAT1'),
    'ok507198': ('UJH94664.1', 'Jasminum sambac BEAT2'),
    '茉莉beat': ('UJH94663.1', 'Jasminum sambac BEAT'),
    '茉莉beat1': ('UJH94663.1', 'Jasminum sambac BEAT1'),
    '茉莉beat2': ('UJH94664.1', 'Jasminum sambac BEAT2'),
    '茉莉': ('UJH94663.1', 'Jasminum sambac'),
    '桂花pal': ('A0A7D3V058', 'Osmanthus fragrans PAL1'),
    '桂花pal1': ('A0A7D3V058', 'Osmanthus fragrans PAL1'),
    'ofpal1': ('A0A7D3V058', 'Osmanthus fragrans PAL1'),
    'rhaat1': ('Q5I6B5', 'Rosa AAT1'),
    'cebeat13': ('O64988', 'benzylalcohol O-acetyltransferase Cymbidium'),
    'beat13': ('O64988', 'benzylalcohol O-acetyltransferase'),
    'atbsmt1': ('Q8VZU3', 'salicylate/benzoate carboxyl methyltransferase Arabidopsis'),
    'samt': ('Q9FMY4', 'salicylate carboxymethyltransferase'),
    'cbsamt': ('Q9FMY4', 'salicylate carboxymethyltransferase Clarkia'),
    'bamt': ('Q9SPV4', 'benzoic acid carboxyl methyltransferase'),
    '4cl': ('Q42524', '4-coumarate--CoA ligase 1'),
    '4cl1': ('Q42524', '4-coumarate--CoA ligase 1'),
    'c4h': ('P92994', 'trans-cinnamate 4-monooxygenase'),
    'egs': ('Q15GI4', 'eugenol synthase 1'),
    'obegs1': ('Q15GI4', 'eugenol synthase 1 Ocimum basilicum'),
    'igs': ('Q15GI3', 'isoeugenol synthase 1'),
    'phigs1': ('Q15GI3', 'isoeugenol synthase 1 Petunia'),
    'bpbt': ('Q4VY25', 'benzoyl-CoA:benzyl alcohol/phenylethanol benzoyltransferase'),
    'phbpbt': ('Q4VY25', 'benzoyl-CoA benzyl alcohol benzoyltransferase'),
    'cnl': ('Q9SS00', 'cinnamate--CoA ligase'),
    'atcnl': ('Q9SS00', 'cinnamate--CoA ligase Arabidopsis'),
    'omt': ('Q93WU3', 'chavicol O-methyltransferase'),
    'ugt': ('Q9SVR0', 'UDP-glycosyltransferase 72E2'),
    '3wq4': ('Q7X9A9', 'beta-primeverosidase Camellia sinensis'),
    '6f6t': ('P35510', 'phenylalanine ammonia-lyase 1 Arabidopsis thaliana'),
}

# Default representative product/substrate hints by EC prefix for enzyme-first studies
EC_COMPOUND_HINTS: dict[str, list[str]] = {
    '4.3.1.24': ['trans-cinnamate', 'cinnamic acid', 'L-phenylalanine'],
    '4.3.1.25': ['trans-cinnamate', 'L-phenylalanine'],
    '3.2.1.149': ['benzyl alcohol', 'benzyl beta-primeveroside'],
    '1.14.14.91': ['4-coumarate', 'trans-cinnamate'],
    '6.2.1.12': ['4-coumarate', 'trans-cinnamate'],
    '2.1.1.274': ['methyl salicylate', 'salicylate'],
    '2.1.1.273': ['methyl benzoate', 'benzoate'],
    '2.3.1.196': ['benzyl acetate', 'benzyl alcohol'],
}


def _row_to_enzyme_card(row: dict[str, Any]) -> dict[str, Any]:
    payload = {}
    try:
        payload = json.loads(row.get('payload_json') or '{}')
    except (TypeError, ValueError):
        payload = {}
    entry = payload.get('entry') if isinstance(payload, dict) else {}
    if not isinstance(entry, dict):
        entry = {}
    genes = [g.get('geneName', {}).get('value') for g in entry.get('genes', []) if isinstance(g, dict) and g.get('geneName', {}).get('value')]
    ecs = []
    desc = entry.get('proteinDescription', {})
    if isinstance(desc, dict):
        for ec in (desc.get('recommendedName') or {}).get('ecNumbers') or []:
            if isinstance(ec, dict) and ec.get('value'):
                ecs.append(ec['value'])
    seq = row.get('sequence') or ''
    return {
        'id': row['id'],
        'accession': row['accession'],
        'name': row['name'],
        'organism': row.get('organism') or '',
        'gene': genes[0] if genes else '',
        'ec': ', '.join(ecs[:2]),
        'sequence_length': len(seq),
        'source_url': row.get('source_url') or f"https://www.uniprot.org/uniprotkb/{row['accession']}",
    }


def _uniprot_entry_to_card(entry: dict[str, Any]) -> dict[str, Any]:
    acc = entry.get('primaryAccession') or ''
    desc = entry.get('proteinDescription') or {}
    rec = desc.get('recommendedName') or {}
    sub = (desc.get('submissionNames') or [{}])[0] if isinstance(desc.get('submissionNames'), list) and desc.get('submissionNames') else {}
    name = (rec.get('fullName') or {}).get('value') or (sub.get('fullName') or {}).get('value') or acc
    org = (entry.get('organism') or {}).get('scientificName') or ''
    genes = [g.get('geneName', {}).get('value') for g in entry.get('genes', []) if isinstance(g, dict) and g.get('geneName', {}).get('value')]
    ecs = [ec.get('value') for ec in (rec.get('ecNumbers') or []) if isinstance(ec, dict) and ec.get('value')]
    seq = (entry.get('sequence') or {}).get('value') or ''
    return {
        'id': f'uniprot_{acc}',
        'accession': acc,
        'name': name,
        'organism': org,
        'gene': genes[0] if genes else '',
        'ec': ', '.join(ecs[:2]),
        'sequence_length': len(seq),
        'source_url': f'https://www.uniprot.org/uniprotkb/{acc}',
    }


def _cache_uniprot_entry(entry: dict[str, Any]) -> dict[str, Any]:
    acc = entry.get('primaryAccession')
    if not acc:
        raise AppError('ENZYME_NOT_FOUND', '未找到蛋白条目', 404)
    card = _uniprot_entry_to_card(entry)
    seq = (entry.get('sequence') or {}).get('value') or ''
    if not seq:
        raise AppError('ENZYME_SEQUENCE_MISSING', '该 UniProt 条目缺少序列', 422)
    eid = f'uniprot_{acc}'
    with closing(get_db()) as conn:
        old = conn.execute('SELECT id FROM enzymes WHERE accession=?', (acc,)).fetchone()
        if old:
            eid = old['id']
        else:
            conn.execute(
                'INSERT OR IGNORE INTO enzymes(id,accession,name,organism,sequence,source_url,payload_json) VALUES(?,?,?,?,?,?,?)',
                (eid, acc, card['name'], card['organism'], seq, card['source_url'], encode({'entry': entry})),
            )
            conn.commit()
    return one('SELECT * FROM enzymes WHERE id=?', (eid,))


def _offline_store():
    try:
        from . import settings
        return uniprot_offline.get_store(settings.DATA_ROOT / 'uniprot_cache')
    except Exception:
        return None



NCBI_ACC_RE = re.compile(r'^(?:[A-Z]{2,3}_\d+(?:\.\d+)?|[A-Z]{3}\d{5,7}(?:\.\d+)?)$', re.I)

def _search_ncbi_proteins_sync(query_str: str, limit: int = 5) -> list[dict[str, Any]]:
    """Live federated fallback against NCBI Protein (GenBank) for published horticultural genes absent from UniProt."""
    import urllib.request
    q_clean = re.sub(r'[^\x20-\x7E]+', ' ', (query_str or '')).strip()
    if len(q_clean) < 3 or not re.search(r'[A-Za-z]{3,}', q_clean):
        return []
    if NCBI_ACC_RE.fullmatch(q_clean):
        term = f'{q_clean}[Accession]'
    else:
        parts = [t for t in q_clean.split() if len(t) >= 2][:4]
        term = ' AND '.join(f'{t}[Title]' for t in parts) + ' AND Viridiplantae[Organism]'
    try:
        u1 = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?' + urlencode({
            'db': 'protein', 'term': term, 'retmode': 'json', 'retmax': str(limit)
        })
        with urllib.request.urlopen(urllib.request.Request(u1, headers={'User-Agent': 'RingAvity/1.0'}), timeout=3.5) as r1:
            ids = (json.loads(r1.read().decode('utf-8')).get('esearchresult') or {}).get('idlist') or []
        if not ids:
            return []
        u2 = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?' + urlencode({
            'db': 'protein', 'id': ','.join(ids[:limit]), 'retmode': 'json'
        })
        with urllib.request.urlopen(urllib.request.Request(u2, headers={'User-Agent': 'RingAvity/1.0'}), timeout=3.5) as r2:
            sd = (json.loads(r2.read().decode('utf-8')).get('result') or {})
        out = []
        for pid in ids[:limit]:
            it = sd.get(pid)
            if not isinstance(it, dict) or not it.get('accessionversion'):
                continue
            acc = it['accessionversion']
            title = re.sub(r'\s*\[[^\]]+\]\s*$', '', it.get('title') or acc).strip()
            org = it.get('organism') or 'Viridiplantae'
            out.append({
                'id': 'ncbi_' + acc,
                'accession': acc,
                'name': title,
                'gene': '',
                'organism': org,
                'ec': '',
                'sequence_length': int(it.get('slen') or 0),
                'source': 'NCBI Protein',
                'source_url': f'https://www.ncbi.nlm.nih.gov/protein/{acc}',
            })
        return out
    except Exception:
        return []

def _fetch_ncbi_protein_record_sync(acc: str) -> dict[str, Any] | None:
    import urllib.request
    try:
        u_sum = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?' + urlencode({'db': 'protein', 'id': acc, 'retmode': 'json'})
        u_fa = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?' + urlencode({'db': 'protein', 'id': acc, 'rettype': 'fasta', 'retmode': 'text'})
        with urllib.request.urlopen(urllib.request.Request(u_fa, headers={'User-Agent': 'RingAvity/1.0'}), timeout=10) as rf:
            fa = rf.read().decode('utf-8', errors='replace')
        lines = [ln.strip() for ln in fa.splitlines() if ln.strip()]
        if not lines or not lines[0].startswith('>'):
            return None
        hdr = lines[0][1:]
        seq = re.sub(r'[^A-Za-z]', '', ''.join(lines[1:])).upper()
        if len(seq) < 20:
            return None
        m_org = re.search(r'\[([^\]]+)\]', hdr)
        org = m_org.group(1).strip() if m_org else 'Viridiplantae'
        title = re.sub(r'^\S+\s+', '', re.sub(r'\s*\[[^\]]+\]\s*$', '', hdr)).strip() or acc
        eid = 'ncbi_' + acc
        payload = {'source': 'ncbi_protein', 'entry': {'primaryAccession': acc, 'proteinDescription': {'recommendedName': {'fullName': {'value': title}}}, 'organism': {'scientificName': org}, 'sequence': {'value': seq, 'length': len(seq)}}}
        with closing(get_db()) as conn:
            conn.execute(
                'INSERT OR IGNORE INTO enzymes(id,accession,name,organism,sequence,source_url,payload_json) VALUES(?,?,?,?,?,?,?)',
                (eid, acc, title, org, seq, f'https://www.ncbi.nlm.nih.gov/protein/{acc}', encode(payload)),
            )
            conn.commit()
        return one('SELECT * FROM enzymes WHERE id=? OR upper(accession)=?', (eid, acc.upper()))
    except Exception:
        return None


def search_enzymes_sync(term: str, limit: int = 10) -> list[dict[str, Any]]:
    q = (term or '').strip()
    if len(q) < 2:
        return []
    found: dict[str, dict[str, Any]] = {}

    def add_card(card: dict[str, Any]):
        acc = (card.get('accession') or card.get('id') or '').upper()
        if acc and acc not in found:
            found[acc] = card

    low = q.lower().replace(' ', '')
    alias_acc = None
    if low in ENZYME_ALIASES:
        alias_acc, _ = ENZYME_ALIASES[low]

    # 1. Direct local SQLite enzymes table match (fast <2ms; never leak private user_% uploads!)
    _ZH_MAP = [
        ('茉莉花', ' Jasminum sambac '),
        ('茉莉', ' Jasminum '),
        ('桂花', ' Osmanthus '),
        ('茶树', ' Camellia sinensis '),
        ('茶叶', ' Camellia sinensis '),
        ('玫瑰', ' Rosa '),
        ('月季', ' Rosa '),
        ('兰花', ' Cymbidium '),
        ('建兰', ' Cymbidium '),
        ('梅花', ' Prunus mume '),
        ('拟南芥', ' Arabidopsis '),
        ('矮牵牛', ' Petunia '),
        ('苯甲醇乙酰转移酶', ' BEAT '),
        ('乙酰转移酶', ' acetyltransferase '),
        ('苯丙氨酸解氨酶', ' PAL '),
        ('水杨酸甲基转移酶', ' SAMT '),
    ]
    q_norm = q
    for zh_k, en_v in _ZH_MAP:
        if zh_k in q_norm:
            q_norm = q_norm.replace(zh_k, en_v)
    tokens = [tok for tok in re.split(r'[\s·,;/()]+', q_norm.strip()) if len(tok) >= 2]
    # Also split Camel/mixed like "JasminumBEAT" -> ["Jasminum", "BEAT"]
    if len(tokens) == 1:
        sp = [t for t in re.split(r'(?<=[a-z])(?=[A-Z]{2,})', tokens[0]) if len(t) >= 2]
        if len(sp) > 1:
            tokens = sp

    like = f'%{q}%'
    where_parts = ['upper(accession)=?', 'name LIKE ?', 'organism LIKE ?', 'payload_json LIKE ?']
    sql_params: list[Any] = [q.upper(), like, like, like]
    if alias_acc:
        where_parts.append('upper(accession)=?')
        sql_params.append(alias_acc.upper())
    if tokens:
        tok_conds = []
        for tok in tokens[:4]:
            tl = f'%{tok}%'
            tok_conds.append('(accession LIKE ? OR name LIKE ? OR organism LIKE ? OR payload_json LIKE ?)')
            sql_params.extend([tl, tl, tl, tl])
        where_parts.append('(' + ' AND '.join(tok_conds) + ')')
    sql = f"SELECT * FROM enzymes WHERE id NOT LIKE 'user_%' AND ({' OR '.join(where_parts)}) LIMIT ?"
    sql_params.append(limit)
    for row in all_rows(sql, tuple(sql_params)):
        add_card(_row_to_enzyme_card(row))
    # Replace search query for UniProt offline lookup with normalized English terms if query had Chinese
    if q_norm.strip() and q_norm != q:
        q = ' '.join(tokens) if tokens else q_norm.strip()

    # 2. Exact UniProt accession via offline store (handles P35510, Q7X9A9, P24481, etc.)
    store = _offline_store()
    for cand_acc in [alias_acc, q.upper() if UNIPROT_ACC_RE.fullmatch(q) else None]:
        if cand_acc and cand_acc.upper() not in found and store:
            try:
                entry = store.protein(cand_acc.upper())
                if entry and entry.get('primaryAccession'):
                    add_card(_uniprot_entry_to_card(entry))
            except Exception:
                pass

    # 3. Offline plant UniProt search-lite index (EC number, gene symbol, keyword)
    if len(found) < limit and uniprot_search_lite.available() and store:
        queries_to_try: list[str] = []
        m_ec = EC_RE.fullmatch(q)
        if m_ec:
            queries_to_try.append(f'ec:{m_ec.group(1)} AND taxonomy_id:33090')
        else:
            # Handle Arabidopsis/plant 2-letter prefix like AtPAL1 -> PAL1 Arabidopsis thaliana
            m_pref = re.fullmatch(r'([A-Z][a-z])([A-Z]{2,}[0-9A-Za-z]*)', q)
            if m_pref:
                gene_core = m_pref.group(2)
                if m_pref.group(1).lower() == 'at':
                    queries_to_try.append(f'{gene_core} AND organism_name:"Arabidopsis thaliana"')
                queries_to_try.append(f'{gene_core} AND taxonomy_id:33090')
            queries_to_try.append(f'{q} AND taxonomy_id:33090')

        for uq in queries_to_try:
            if len(found) >= limit:
                break
            url = 'https://rest.uniprot.org/uniprotkb/search?' + urlencode({'query': uq, 'format': 'json', 'size': str(limit)})
            try:
                res = uniprot_search_lite.lookup(url, store)
                for entry in (res or {}).get('results') or []:
                    add_card(_uniprot_entry_to_card(entry))
                    if len(found) >= limit:
                        break
            except Exception:
                pass

    # 4. Live NCBI Protein (GenBank) federated fallback for horticultural genes absent from UniProt!
    if len(found) < 4 or NCBI_ACC_RE.fullmatch(q):
        for card in _search_ncbi_proteins_sync(q, limit=min(5, max(2, limit - len(found)))):
            add_card(card)

    # Put alias/exact accession hits first
    items = list(found.values())
    def rank_key(item: dict[str, Any]):
        acc = (item.get('accession') or '').upper()
        gene = (item.get('gene') or '').lower()
        name = (item.get('name') or '').lower()
        org_l = (item.get('organism') or '').lower()
        if alias_acc and acc == alias_acc.upper():
            return (0, acc)
        if acc == q.upper():
            return (0, acc)
        if 'jasminum' in org_l and ('beat' in low or 'jasminum' in q.lower() or '茉莉' in low):
            return (0 if 'beat1' in name else 1, acc)
        if gene and (gene == q.lower() or low.endswith(gene)):
            return (1, acc)
        if q.lower() in name or any(tok.lower() in name for tok in (tokens or [])):
            return (2, acc)
        return (3, acc)
    items.sort(key=rank_key)
    return items[:limit]


async def unified_search(term: str, *, include_pubchem: bool = True) -> dict[str, Any]:
    q = (term or '').strip()
    if len(q) < 2:
        return {'query': q, 'compounds': [], 'enzymes': []}

    async def _get_compounds():
        # Skip slow PubChem network hit when query is unmistakably a UniProt accession or EC number
        if UNIPROT_ACC_RE.fullmatch(q) or EC_RE.fullmatch(q):
            return []
        try:
            if include_pubchem:
                return await asyncio.wait_for(science.search_compounds(q), timeout=10)
            from . import public_browse
            return await asyncio.to_thread(public_browse.compounds, q)
        except Exception:
            return []

    compounds_res, enzymes_res = await asyncio.gather(
        _get_compounds(),
        asyncio.to_thread(search_enzymes_sync, q, 10),
    )
    return {
        'query': q,
        'compounds': compounds_res[:12],
        'enzymes': enzymes_res[:10],
    }


async def ensure_enzyme_record(accession: str | None = None, enzyme_id: str | None = None) -> dict[str, Any]:
    if enzyme_id:
        row = one('SELECT * FROM enzymes WHERE id=?', (enzyme_id,))
        if row:
            return row
    acc = (accession or '').strip().upper()
    if not acc and enzyme_id and enzyme_id.startswith('uniprot_'):
        acc = enzyme_id.removeprefix('uniprot_').upper()
    if acc:
        row = one('SELECT * FROM enzymes WHERE upper(accession)=?', (acc,))
        if row:
            return row
        store = _offline_store()
        if store:
            try:
                entry = store.protein(acc)
                if entry and entry.get('primaryAccession'):
                    return _cache_uniprot_entry(entry)
            except Exception:
                pass
        # If NCBI Protein accession (e.g. UJH94663.1, XP_...), fetch directly from NCBI E-utilities!
        if NCBI_ACC_RE.fullmatch(acc) or (enzyme_id or '').startswith('ncbi_'):
            rec = await asyncio.to_thread(_fetch_ncbi_protein_record_sync, acc)
            if rec:
                return rec
        # Fallback to live UniProt REST
        try:
            entry = await asyncio.wait_for(fetch_json(f'https://rest.uniprot.org/uniprotkb/{acc}.json'), timeout=12)
            if isinstance(entry, dict) and entry.get('primaryAccession'):
                return _cache_uniprot_entry(entry)
        except Exception as e:
            raise AppError('ENZYME_NOT_FOUND', f'无法获取蛋白 {acc} 的 UniProt 记录', 404) from e
    raise AppError('ENZYME_NOT_FOUND', '未找到指定的酶记录', 404)


_BULKY_COFACTOR_RE = re.compile(
    r'^(?:coenzyme a|coa|co-a|acetyl-coa|malonyl-coa|succinyl-coa|s-adenosyl-l-methionine|s-adenosyl-l-homocysteine|'
    r'udp|udp-.*glucose|udp-.*galactose|nadp\+?|nadph|nad\+?|nadh|atp|adp|amp|diphosphate|phosphate|pyrophosphate|h2o|water|o2|co2|h\+)$',
    re.I,
)

def _sort_primary_compounds(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def _key(p: dict[str, Any]):
        nm = (p.get('name') or '').strip()
        cid = (p.get('id') or '').upper()
        is_cof = bool(_BULKY_COFACTOR_RE.fullmatch(nm)) or any(k in cid for k in (':CO-A', ':ACETYL-COA', ':S-ADENOSYLMETHIONINE', ':ADENOSYL-HOMO-CYS', ':CPD-12575'))
        smi_len = len((p.get('smiles') or '').strip())
        # Prefer non-cofactor organic substrates with valid compact SMILES (e.g. benzyl alcohol before acetyl-CoA)
        return (1 if is_cof else 0, 0 if smi_len > 0 else 1, smi_len if smi_len > 0 else 9999)
    return sorted(rows, key=_key)

def _pick_compound_for_enzyme(enz_row: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None, list[str]]:
    """Find best matching (target_compound, reaction_id, substrate_ids) for an enzyme."""
    # 1. Check reaction_enzyme_candidates
    rec = one('SELECT reaction_id FROM reaction_enzyme_candidates WHERE enzyme_id=? LIMIT 1', (enz_row['id'],))
    if rec:
        rid = rec['reaction_id']
        parts = all_rows(
            'SELECT c.*, rp.side, rp.is_currency FROM reaction_participants rp JOIN compounds c ON c.id=rp.compound_id WHERE rp.reaction_id=?',
            (rid,),
        )
        prods = _sort_primary_compounds([p for p in parts if p['side'] == 'product' and not p['is_currency']])
        subs = [p['id'] for p in _sort_primary_compounds([p for p in parts if p['side'] == 'substrate' and not p['is_currency']])]
        if prods:
            return science.compound(prods[0]), rid, subs

    # 2. Match by EC number from UniProt payload
    card = _row_to_enzyme_card(enz_row)
    ecs = [x.strip() for x in (card.get('ec') or '').split(',') if x.strip()]
    for ec in ecs:
        rxn = one("SELECT id FROM reactions WHERE ec LIKE ? AND equation<>'' LIMIT 1", (f'%{ec}%',))
        if rxn:
            rid = rxn['id']
            parts = all_rows(
                'SELECT c.*, rp.side, rp.is_currency FROM reaction_participants rp JOIN compounds c ON c.id=rp.compound_id WHERE rp.reaction_id=?',
                (rid,),
            )
            prods = _sort_primary_compounds([p for p in parts if p['side'] == 'product' and not p['is_currency']])
            subs = [p['id'] for p in _sort_primary_compounds([p for p in parts if p['side'] == 'substrate' and not p['is_currency']])]
            if prods:
                return science.compound(prods[0]), rid, subs
        for cname in EC_COMPOUND_HINTS.get(ec, []):
            c = one('SELECT * FROM compounds WHERE name=? COLLATE NOCASE AND smiles IS NOT NULL LIMIT 1', (cname,))
            if c:
                return science.compound(c), None, [c['id']]

    # 3. Clean fallback: benzyl alcohol / trans-cinnamate so study schema stays 100% intact
    for fallback_name in ('trans-cinnamate', 'benzyl alcohol', 'L-phenylalanine'):
        c = one('SELECT * FROM compounds WHERE name=? COLLATE NOCASE AND smiles IS NOT NULL LIMIT 1', (fallback_name,))
        if c:
            return science.compound(c), None, [c['id']]
    c = one('SELECT * FROM compounds WHERE smiles IS NOT NULL LIMIT 1')
    return (science.compound(c) if c else None), None, ([c['id']] if c else [])


async def create_study_from_enzyme(owner_id: str, accession: str | None = None, enzyme_id: str | None = None, plant_context: str = 'Viridiplantae') -> dict[str, Any]:
    enz_row = await ensure_enzyme_record(accession=accession, enzyme_id=enzyme_id)
    target_comp, rxn_id, sub_ids = _pick_compound_for_enzyme(enz_row)
    if not target_comp:
        raise AppError('COMPOUND_NOT_FOUND', '无法关联基础代谢物记录', 404)

    card = _row_to_enzyme_card(enz_row)
    _g = (card['gene'] or card['accession'] or '').strip()
    _n = (card['name'] or '').strip()
    title = (_n if _g and _n.lower().startswith(_g.lower()) else f"{_g} · {_n}")[:120]
    study = context.create_study(owner_id, target_comp['id'], plant_context or (card['organism'] or 'Viridiplantae'), title)

    # Pre-bind the enzyme + primary substrate cleanly using context.py's native user_lineage mechanism!
    primary_lig_id = (sub_ids[0] if sub_ids else None) or target_comp['id']
    lineage_obj = {
        'enzyme_id': enz_row['id'],
        'attachment_id': None,
        'ligand_id': primary_lig_id,
        'provenance': {'source': 'unified_enzyme_search', 'accession': enz_row['accession'], 'ec': card.get('ec', '')},
    }
    current = context.get_context(owner_id, study['id'])
    patch: dict[str, Any] = {'enzyme_id': enz_row['id']}
    if card['organism']:
        patch['plant_organism'] = card['organism']
    cached_struct = one(
        "SELECT id FROM structures WHERE owner_id=? AND enzyme_id=? AND variant_id IS NULL ORDER BY CASE WHEN use_scope='docking_eligible' THEN 0 ELSE 1 END, created_at DESC LIMIT 1",
        (owner_id, enz_row['id']),
    )
    if cached_struct:
        patch['structure_id'] = cached_struct['id']
    context.update_context(owner_id, study['id'], patch, current['revision'], reason='enzyme_entry', user_lineage=lineage_obj)

    return {**study, 'enzyme_id': enz_row['id'], 'accession': enz_row['accession']}


CURATED_HORTICULTURAL_SHOWCASE = [
    {
        'id': 'showcase_3wq4',
        'accession': 'Q7X9A9',
        'gene': 'CsBPD (PDB: 3WQ4)',
        'name_zh': '茶树 β-樱草糖苷酶',
        'name_en': 'Camellia sinensis β-Primeverosidase',
        'organism': 'Camellia sinensis',
        'substrate': 'benzyl beta-primeveroside',
        'ec': '3.2.1.149',
        'badge_zh': '花香醇释放 · 晶体结构',
        'badge_en': 'Floral Alcohol · Crystal 3WQ4',
    },
    {
        'id': 'showcase_atpal1',
        'accession': 'P35510',
        'gene': 'AtPAL1 (PDB: 6F6T)',
        'name_zh': '拟南芥苯丙氨酸解氨酶',
        'name_en': 'Arabidopsis thaliana PAL1',
        'organism': 'Arabidopsis thaliana',
        'substrate': 'L-phenylalanine',
        'ec': '4.3.1.24',
        'badge_zh': '苯丙烷入口 · MIO 四聚体',
        'badge_en': 'Entry Gate · MIO Tetramer',
    },
    {
        'id': 'showcase_jsbeat1',
        'accession': 'UJH94663.1',
        'gene': 'JsBEAT1 (GenBank: OK507197)',
        'name_zh': '茉莉苯甲醇乙酰转移酶 JsBEAT1',
        'name_en': 'Jasminum sambac BEAT1 (BAHD)',
        'organism': 'Jasminum sambac',
        'substrate': 'benzyl alcohol',
        'ec': '2.3.1.224',
        'badge_zh': '茉莉花香核心酶 · 448 aa',
        'badge_en': 'Jasmine Aroma Core · 448 aa',
    },
    {
        'id': 'showcase_beat',
        'accession': 'O64988',
        'gene': 'CbBEAT (BAHD 家族)',
        'name_zh': '苯甲醇乙酰转移酶 BEAT',
        'name_en': 'Benzylalcohol O-Acetyltransferase (BEAT)',
        'organism': 'Clarkia breweri / Jasminum & Orchid homolog',
        'substrate': 'benzyl alcohol',
        'ec': '2.3.1.196',
        'badge_zh': '乙酸苄酯花香 · 兰花/茉莉同源',
        'badge_en': 'Benzyl Acetate · Orchid/Jasmine Ref',
    },
    {
        'id': 'showcase_bsmt1',
        'accession': 'Q8VZU3',
        'gene': 'AtBSMT1 (SAMT)',
        'name_zh': '水杨酸/苯甲酸甲基转移酶',
        'name_en': 'Salicylate/Benzoate Methyltransferase',
        'organism': 'Arabidopsis thaliana',
        'substrate': 'salicylic acid',
        'ec': '2.1.1.274',
        'badge_zh': '水杨酸甲酯 · SAM 依赖',
        'badge_en': 'Methyl Salicylate · SAM-Dependent',
    },
    {
        'id': 'showcase_4cl1',
        'accession': 'Q42524',
        'gene': 'At4CL1',
        'name_zh': '4-香豆酸辅酶 A 连接酶',
        'name_en': '4-Coumarate--CoA Ligase 1',
        'organism': 'Arabidopsis thaliana',
        'substrate': '4-coumaric acid',
        'ec': '6.2.1.12',
        'badge_zh': '中间体活化 · 苯丙烷枢纽',
        'badge_en': 'CoA Activation · Hub Enzyme',
    },
]


def _clean_fasta_sequence(raw_seq: str) -> str:
    lines = []
    for ln in (raw_seq or '').splitlines():
        s = ln.strip()
        if not s or s.startswith('>'):
            continue
        lines.append(re.sub(r'[^A-Za-z]', '', s).upper())
    seq = ''.join(lines)
    if not re.fullmatch(r'[ACDEFGHIKLMNPQRSTVWY]{20,3000}', seq):
        raise AppError('SEQUENCE_INVALID', '请粘贴 20 至 3000 个标准单字母氨基酸序列（支持 FASTA 格式，自动去除换行与 > 标题）', 422)
    return seq


async def ensure_custom_compound(name: str | None = None, smiles: str | None = None) -> dict[str, Any]:
    """Find or create a real compound record from name or SMILES for direct Docking/MD."""
    q_name = (name or '').strip()
    q_smi = (smiles or '').strip()
    if q_name:
        try:
            hits = await asyncio.wait_for(science.search_compounds(q_name), timeout=10)
            hit = next((h for h in hits if h.get('smiles')), None)
            if hit:
                return hit
        except Exception:
            pass
    if q_smi:
        old = one('SELECT * FROM compounds WHERE smiles=? LIMIT 1', (q_smi,))
        if old:
            return science.compound(old)
        try:
            hits = await asyncio.wait_for(science.search_compounds(q_smi, pubchem_only=True), timeout=10)
            hit = next((h for h in hits if h.get('smiles')), None)
            if hit:
                return hit
        except Exception:
            pass
        cid = 'custom:' + uid()[:12]
        return science.save_compound(
            {'id': cid, 'name': q_name or 'Custom substrate', 'smiles': q_smi, 'source_url': None},
            {'provider': 'user_custom_smiles', 'synonyms': [q_name] if q_name else []},
        )
    c = one("SELECT * FROM compounds WHERE name='benzyl alcohol' COLLATE NOCASE AND smiles IS NOT NULL LIMIT 1")
    if c:
        return science.compound(c)
    return science.save_compound(
        {'id': 'pubchem:244', 'name': 'benzyl alcohol', 'formula': 'C7H8O', 'smiles': 'OCc1ccccc1', 'inchi_key': 'WVDDGKGOMKODPV-UHFFFAOYSA-N', 'source_url': 'https://pubchem.ncbi.nlm.nih.gov/compound/244'},
        {'provider': 'pubchem'},
    )


async def create_study_from_custom_protein(
    owner_id: str,
    name: str,
    sequence: str = '',
    organism: str = 'Horticultural plant',
    substrate_name: str = 'benzyl alcohol',
    substrate_smiles: str = '',
    pdb_bytes: bytes | None = None,
    pdb_filename: str = 'custom.pdb',
) -> dict[str, Any]:
    """Create a complete Study directly from a novel/unpublished enzyme sequence (FASTA) and/or custom PDB/CIF!"""
    clean_name = (name or 'Custom Plant Enzyme').strip()[:100]
    clean_org = (organism or 'Viridiplantae').strip()[:120]
    seq = ''
    if sequence and sequence.strip():
        seq = _clean_fasta_sequence(sequence)
    elif pdb_bytes:
        import tempfile, os as _os
        suf = '.cif' if pdb_filename.lower().endswith(('.cif', '.mmcif')) else '.pdb'
        with tempfile.NamedTemporaryFile(suffix=suf, delete=False) as tf:
            tf.write(pdb_bytes); tpath = tf.name
        try:
            parsed = structures.parse_coordinates(tpath, '')
            seq = parsed['chains'][0]['sequence']
        finally:
            _os.unlink(tpath)
    else:
        raise AppError('INPUT_INVALID', '请粘贴氨基酸序列（FASTA）或上传 PDB/mmCIF 三维结构文件', 422)

    att_id = 'att_' + uid()[:16]
    enz_id = 'user_' + uid()[:16]
    _base_acc = re.sub(r'[^A-Za-z0-9_-]+', '_', clean_name)[:18].upper() or 'CUSTOM'
    acc_label = f'{_base_acc}_{uid()[:5].upper()}'
    stamp = now()
    import hashlib as _hl
    seq_sha = _hl.sha256(seq.encode()).hexdigest()

    target_comp = await ensure_custom_compound(name=substrate_name, smiles=substrate_smiles)
    title = f'{clean_name} ({clean_org})'[:120]
    study = context.create_study(owner_id, target_comp['id'], clean_org, title)

    with closing(get_db()) as conn:
        att_cols = [r[1] for r in conn.execute('PRAGMA table_info(ringagent_attachments)').fetchall()]
        if att_cols:
            vals = {}
            for col in att_cols:
                if col == 'id': vals[col] = att_id
                elif col == 'owner_id': vals[col] = owner_id
                elif col == 'study_id': vals[col] = study['id']
                elif col == 'session_id': vals[col] = 'custom_upload'
                elif col in ('kind', 'attachment_type', 'format'): vals[col] = 'fasta'
                elif col in ('filename', 'name'): vals[col] = f'{acc_label}.fasta'
                elif col in ('sha256', 'content_sha256'): vals[col] = seq_sha
                elif col in ('byte_count', 'bytes', 'size'): vals[col] = len(seq)
                elif col in ('relative_path', 'local_path', 'path'): vals[col] = f'custom/{att_id}.fasta'
                elif col in ('media_type', 'content_type'): vals[col] = 'text/plain'
                elif col in ('metadata_json', 'payload_json', 'parsed_json'): vals[col] = encode({'name': clean_name, 'organism': clean_org})
                elif col == 'status': vals[col] = 'ready'
                elif col in ('created_at', 'updated_at'): vals[col] = stamp
                else: vals[col] = ''
            cols_sql = ','.join(vals.keys())
            q_sql = ','.join('?' for _ in vals)
            conn.execute(f'INSERT OR IGNORE INTO ringagent_attachments({cols_sql}) VALUES({q_sql})', tuple(vals.values()))

        conn.execute(
            'INSERT INTO enzymes(id,accession,name,organism,sequence,source_url,payload_json) VALUES(?,?,?,?,?,?,?)',
            (enz_id, acc_label, clean_name, clean_org, seq, '', encode({'lineage': {'attachment_id': att_id, 'source': 'custom_upload'}})),
        )
        conn.commit()

    struct_obj = None
    if pdb_bytes:
        fmt = 'pdb' if pdb_filename.lower().endswith('.pdb') else 'cif'
        struct_obj = structures.save_structure(
            owner_id, enz_id, pdb_bytes, 'user_upload', acc_label, scope='docking_eligible', format=fmt
        )

    lineage_obj = {
        'enzyme_id': enz_id,
        'attachment_id': att_id,
        'ligand_id': target_comp['id'],
        'provenance': {'source': 'custom_protein_upload', 'name': clean_name, 'organism': clean_org},
    }
    current = context.get_context(owner_id, study['id'])
    patch: dict[str, Any] = {'enzyme_id': enz_id, 'plant_organism': clean_org}
    if struct_obj:
        patch['structure_id'] = struct_obj['id']
    context.update_context(owner_id, study['id'], patch, current['revision'], reason='custom_protein_entry', user_lineage=lineage_obj)
    return {
        **study,
        'enzyme_id': enz_id,
        'accession': acc_label,
        'structure_id': struct_obj['id'] if struct_obj else None,
        'sequence_length': len(seq),
        'ligand': target_comp,
    }
