"""Real coordinate acquisition, immutable provenance and residue mapping."""
from contextlib import closing
import asyncio
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import zipfile
from . import settings
from .db import one, all_rows, get_db, write, uid, now, encode
from .net import fetch, fetch_json
from .errors import AppError

def enzyme(identifier):
    value=one('SELECT * FROM enzymes WHERE id=?',(identifier,))
    if not value:raise AppError('ENZYME_NOT_FOUND','请先选择反应酶',404)
    return value

def require_protein_access(owner_id,identifier):
    """Imported sequences stay private even though source enzymes share a table."""
    if not isinstance(identifier,str) or not identifier.startswith('user_'):return
    protein=enzyme(identifier);attachment=json.loads(protein['payload_json']).get('lineage',{}).get('attachment_id')
    if not attachment or not one('SELECT 1 FROM ringagent_attachments WHERE id=? AND owner_id=?',(attachment,owner_id)):
        raise AppError('ENZYME_NOT_FOUND','未找到当前用户的蛋白记录',404)

async def candidates(owner_id, enzyme_id):
    require_protein_access(owner_id,enzyme_id)
    protein=enzyme(enzyme_id);acc=protein['accession'];result=[]
    saved=all_rows('SELECT id FROM structures WHERE owner_id=? AND enzyme_id=?',(owner_id,enzyme_id))
    existing=[public_structure(owner_id,row['id']) for row in saved]
    # Saved official coordinates are already sufficient for this selection.
    # Do not put an external metadata round-trip on every page reload.
    if any(not value['variant_id'] and value['provider'] in ('alphafold_db','pdb') for value in existing):return existing
    source_error=None
    is_uniprot_acc=bool(re.fullmatch(r'(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})',acc or '',re.I))
    try:
        af=await asyncio.wait_for(fetch_json('https://alphafold.ebi.ac.uk/api/prediction/'+acc),timeout=9) if is_uniprot_acc else []
        for entry in af if isinstance(af,list) else []:
            identifier=entry.get('entryId') or entry.get('modelEntityId') or acc
            result.append({'id':'candidate_afdb_'+re.sub(r'[^A-Za-z0-9_-]','_',identifier),'provider':'alphafold_db','accession':identifier,'enzyme_id':enzyme_id,'use_scope':'pending_review','source_url':'https://alphafold.ebi.ac.uk/entry/'+acc,'sequence':protein['sequence'],'model_version':entry.get('latestVersion') or entry.get('modelVersion'),'coverage':[entry.get('uniprotStart',entry.get('sequenceStart')),entry.get('uniprotEnd',entry.get('sequenceEnd'))]})
    except AppError as e:
        if e.status!=404:source_error=e
    except (TimeoutError,asyncio.TimeoutError) as e:
        source_error=AppError('SOURCE_TIMEOUT','结构数据库查询超时，请重试',504)
    original=json.loads(protein['payload_json']).get('entry',{})
    from . import reference_local
    try:
        local_pdb=await asyncio.to_thread(reference_local.pdb_chains,[x['id'] for x in original.get('uniProtKBCrossReferences',[]) if x.get('database')=='PDB'],protein['sequence'])
    except reference_local.ReferenceError:local_pdb={'chains':[]}
    for cross in original.get('uniProtKBCrossReferences',[]):
        if cross.get('database')=='PDB':
            result.append({'id':'candidate_pdb_'+cross['id'],'provider':'pdb','accession':cross['id'],'enzyme_id':enzyme_id,'use_scope':'pending_review','source_url':'https://www.rcsb.org/structure/'+cross['id'],'sequence':protein['sequence'],'local_sequence_evidence':[v for v in local_pdb['chains'] if v['pdb_id']==cross['id'].upper()]})
            if len(result)>=30:break
    if not result and not existing and source_error:raise source_error
    return existing+result

def parse_coordinates(path,wt_sequence=''):
    import gemmi # Native small parser is loaded only for actual structures.
    try:
        structure=gemmi.read_structure(str(path));structure.setup_entities()
    except (RuntimeError,ValueError) as e:raise AppError('STRUCTURE_INVALID','无法解析蛋白结构坐标',422) from e
    if not len(structure):raise AppError('STRUCTURE_EMPTY','结构中没有原子坐标',422)
    chains=[];mappings={};components=set();total_atoms=0
    for chain in structure[0]:
        residues=[];sequence=[]
        for residue in chain:
            total_atoms+=len(residue)
            info=gemmi.find_tabulated_residue(residue.name)
            letter=info.one_letter_code.upper() if info.is_amino_acid() else ''
            if letter and residue.find_atom('CA','*'):
                sequence.append(letter)
                residues.append({'auth_seq_id':residue.seqid.num,'insertion_code':residue.seqid.icode.strip(),'label_seq_id':residue.label_seq,'chain_id':chain.name,'label_asym_id':residue.subchain,'residue_name':residue.name,'aa':letter})
            elif residue.name not in ('HOH','WAT'):components.add(residue.name)
        if sequence:
            seq=''.join(sequence);mapping=[]
            if wt_sequence:
                matcher=SequenceMatcher(None,wt_sequence,seq,autojunk=False)
                for block in matcher.get_matching_blocks():
                    for offset in range(block.size):mapping.append({'position_uniprot':block.a+offset+1,**residues[block.b+offset]})
            chains.append({'id':chain.name,'sequence':seq,'residue_count':len(residues),'mapped_residues':len(mapping),'coverage':round(len(mapping)/max(len(wt_sequence),1),4) if wt_sequence else None})
            mappings[chain.name]=mapping
    if not chains:raise AppError('STRUCTURE_NO_PROTEIN','结构中未找到蛋白链',422)
    if total_atoms>500_000:raise AppError('STRUCTURE_TOO_LARGE','结构原子数超过处理上限',413)
    return {'chains':chains,'residue_mapping':mappings,'components':sorted(components),'atom_count':total_atoms,'model_count':len(structure)}

def save_structure(owner_id,enzyme_id,raw,provider,accession,source_url=None,model_version=None,scope=None,variant_id=None,format='cif'):
    require_protein_access(owner_id,enzyme_id)
    protein=enzyme(enzyme_id) if enzyme_id else None
    variant=one('SELECT * FROM variants WHERE id=? AND owner_id=?',(variant_id,owner_id)) if variant_id else None
    if variant_id and (not variant or variant['enzyme_id']!=enzyme_id):raise AppError('VARIANT_NOT_FOUND','变体与所选蛋白不匹配',422)
    expected_sequence=variant['sequence'] if variant else protein['sequence'] if protein else ''
    identifier=uid();root=settings.DATA_ROOT/'cache/structure'/owner_id/identifier
    root.mkdir(parents=True,exist_ok=False)
    path=root/('original.'+format);path.write_bytes(raw)
    try:
        mapping=parse_coordinates(path,expected_sequence)
    except Exception:
        path.unlink();root.rmdir();raise
    sha=hashlib.sha256(raw).hexdigest()
    if scope is None:
        coverage=max((c.get('coverage') or 0 for c in mapping['chains']),default=0)
        scope='docking_eligible' if mapping['chains'] else 'pending_review'
    if provider=='alphafold_server':scope='structural_view'
    sequence=expected_sequence or mapping['chains'][0]['sequence']
    file_id=uid()
    with closing(get_db()) as db:
        db.execute('INSERT INTO structures VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(identifier,owner_id,enzyme_id,variant_id,provider,source_url,accession,str(model_version) if model_version is not None else None,hashlib.sha256(sequence.encode()).hexdigest(),scope,str(path.relative_to(settings.DATA_ROOT)),sha,encode(mapping),now()))
        db.execute('INSERT INTO files VALUES(?,?,?,?,?,?,?,?,?)',(file_id,owner_id,identifier,str(path.relative_to(settings.DATA_ROOT)),sha,len(raw),format,provider,now()))
        db.commit()
    return public_structure(owner_id,identifier)

def public_structure(owner_id,identifier):
    value=one('SELECT * FROM structures WHERE id=? AND owner_id=?',(identifier,owner_id))
    if not value:raise AppError('STRUCTURE_NOT_FOUND','未找到结构文件',404)
    mapping=json.loads(value['chain_mapping_json']);file=one('SELECT id,format FROM files WHERE structure_id=? AND owner_id=?',(identifier,owner_id))
    protein=enzyme(value['enzyme_id']) if value['enzyme_id'] else None
    variant=one('SELECT sequence FROM variants WHERE id=? AND owner_id=?',(value['variant_id'],owner_id)) if value['variant_id'] else None
    return {k:value[k] for k in ('id','enzyme_id','variant_id','provider','accession','model_version','source_url','use_scope','sequence_sha256')} | {'file_id':file['id'] if file else None,'format':file['format'] if file else None,'chains':mapping['chains'],'residue_mapping':mapping['residue_mapping'],'components':mapping['components'],'sequence':variant['sequence'] if variant else protein['sequence'] if protein else mapping['chains'][0]['sequence']}

async def fetch_structure(owner_id,enzyme_id,provider,accession):
    require_protein_access(owner_id,enzyme_id)
    protein=enzyme(enzyme_id)
    if provider=='alphafold_db':
        entries=await fetch_json('https://alphafold.ebi.ac.uk/api/prediction/'+protein['accession'])
        selected=[e for e in entries if (e.get('entryId') or e.get('modelEntityId') or protein['accession'])==accession]
        if not selected:raise AppError('STRUCTURE_NOT_FOUND','请从返回列表选择结构片段',404)
        entry=selected[0];url=entry.get('cifUrl') or entry.get('pdbUrl')
        if not url:raise AppError('STRUCTURE_NOT_FOUND','数据源没有提供结构坐标',404)
        raw=await fetch(url,max_bytes=30_000_000)
        return save_structure(owner_id,enzyme_id,raw,provider,accession,url,entry.get('latestVersion') or entry.get('modelVersion'),format='cif' if entry.get('cifUrl') else 'pdb')
    if provider=='pdb':
        if not re.fullmatch(r'[0-9][A-Za-z0-9]{3}',accession):raise AppError('STRUCTURE_INVALID','PDB编号无效',422)
        allowed={e['id'].upper() for e in json.loads(protein['payload_json']).get('entry',{}).get('uniProtKBCrossReferences',[]) if e.get('database')=='PDB'}
        if accession.upper() not in allowed:raise AppError('STRUCTURE_PROTEIN_MISMATCH','结构未匹配所选蛋白',422)
        url='https://files.rcsb.org/download/'+accession.upper()+'.cif'
        raw=await fetch(url,max_bytes=30_000_000)
        return save_structure(owner_id,enzyme_id,raw,provider,accession.upper(),url,format='cif')
    raise AppError('STRUCTURE_PROVIDER_INVALID','结构来源无效',422)

def import_coordinates(owner_id,enzyme_id,path,provider,variant_id=None):
    if provider not in ('alphafold_server','user_upload','independent_model'):
        raise AppError('STRUCTURE_PROVIDER_INVALID','上传结构来源无效',422)
    if variant_id and not one('SELECT id FROM variants WHERE id=? AND owner_id=?',(variant_id,owner_id)):
        raise AppError('VARIANT_NOT_FOUND','未找到变体记录',404)
    result=[]
    if path.suffix.lower()=='.zip':
        with zipfile.ZipFile(path) as archive:
            infos=archive.infolist()
            if len(infos)>2000 or sum(i.file_size for i in infos)>500_000_000:raise AppError('ARCHIVE_TOO_LARGE','压缩包展开量超过处理上限',413)
            candidates=[]
            for item in infos:
                name=PurePosixPath(item.filename.replace('\\','/'))
                if name.is_absolute() or '..' in name.parts or ':' in str(name) or stat.S_ISLNK(item.external_attr>>16):raise AppError('ARCHIVE_UNSAFE','压缩包包含无效路径',422)
                if name.suffix.lower() in ('.zip','.tar','.gz','.7z','.rar'):raise AppError('ARCHIVE_UNSAFE','请上传不含嵌套压缩包的结构结果',422)
                if name.suffix.lower() in ('.cif','.mmcif','.pdb'):
                    if item.file_size>30_000_000:raise AppError('STRUCTURE_TOO_LARGE','单份结构超过处理上限',413)
                    candidates.append(item)
                    if len(candidates)>20:raise AppError('ARCHIVE_TOO_LARGE','一次最多导入20份结构',413)
            for item in candidates:
                # Decode and parse exactly one coordinate file at a time on the 2 GB host.
                raw=archive.read(item)
                result.append(save_structure(owner_id,enzyme_id,raw,provider,Path(item.filename).stem,scope='docking_eligible',variant_id=variant_id,format='pdb' if item.filename.lower().endswith('.pdb') else 'cif'))
                del raw
    else:
        if path.suffix.lower() not in ('.cif','.mmcif','.pdb'):raise AppError('STRUCTURE_FORMAT_INVALID','请选择PDB、mmCIF或结构ZIP',422)
        if path.stat().st_size>30_000_000:raise AppError('STRUCTURE_TOO_LARGE','单份结构超过处理上限',413)
        result.append(save_structure(owner_id,enzyme_id,path.read_bytes(),provider,path.stem,scope='docking_eligible',variant_id=variant_id,format='pdb' if path.suffix.lower()=='.pdb' else 'cif'))
    if not result:raise AppError('STRUCTURE_EMPTY','压缩包中未找到结构坐标',422)
    return result

AMINO_ACIDS=frozenset('ACDEFGHIKLMNPQRSTVWY')

def normalize_truncation(truncation):
    if truncation is None:
        return {'n_term_del':0,'c_term_del':0}
    if not isinstance(truncation,dict) or set(truncation)-{'n_term_del','c_term_del'}:
        raise AppError('TRUNCATION_INVALID','截短配置仅支持 n_term_del 和 c_term_del 整数参数',422)
    n_del=truncation.get('n_term_del',0);c_del=truncation.get('c_term_del',0)
    if type(n_del) is not int or type(c_del) is not int or n_del<0 or c_del<0:
        raise AppError('TRUNCATION_INVALID','截短长度必须为非负整数',422)
    return {'n_term_del':n_del,'c_term_del':c_del}

def parse_variant_spec(raw):
    """Backward-compatible parser: accepts legacy list JSON or dict{mutations,truncation}."""
    data=json.loads(raw) if isinstance(raw,str) else raw
    if isinstance(data,list):
        return data,{'n_term_del':0,'c_term_del':0}
    if isinstance(data,dict):
        return list(data.get('mutations') or []),normalize_truncation(data.get('truncation'))
    raise AppError('MUTATIONS_INVALID','变体突变定义格式无效',422)

def encode_variant_spec(mutations,truncation=None):
    trunc=normalize_truncation(truncation)
    if trunc['n_term_del']==0 and trunc['c_term_del']==0:
        return encode(list(mutations))
    return encode({'mutations':list(mutations),'truncation':trunc})

def format_variant_name(mutations,truncation=None):
    trunc=normalize_truncation(truncation)
    parts=[]
    if trunc['n_term_del']>0:parts.append(f"ΔN{trunc['n_term_del']}")
    if trunc['c_term_del']>0:parts.append(f"ΔC{trunc['c_term_del']}")
    for m in mutations or []:
        parts.append(f"{str(m['wt']).upper()}{m['position']}{str(m['mutant']).upper()}")
    return '+'.join(parts) if parts else 'WT'

def build_variant_sequence(wt_sequence,mutations=None,truncation=None):
    """Validate multi-point substitutions (WT 1-based numbering) and N/C-terminal truncations."""
    if not isinstance(wt_sequence,str) or not wt_sequence:
        raise AppError('SEQUENCE_INVALID','WT序列无效',422)
    trunc=normalize_truncation(truncation)
    n_del,c_del=trunc['n_term_del'],trunc['c_term_del']
    wt_len=len(wt_sequence)
    if n_del+c_del>=wt_len:
        raise AppError('TRUNCATION_INVALID','截短长度不能覆盖或超过完整序列长度',422)
    mut_list=list(mutations) if mutations is not None else []
    if not isinstance(mutations,(list,type(None))) or len(mut_list)>20:
        raise AppError('MUTATIONS_INVALID','请输入0至20个位点替换',422)
    if not mut_list and n_del==0 and c_del==0:
        raise AppError('MUTATIONS_INVALID','请输入1至20个位点替换或有效的端基截短',422)
    sequence=list(wt_sequence);seen=set();normalized=[]
    c_cutoff=wt_len-c_del
    for mutation in mut_list:
        if not isinstance(mutation,dict):
            raise AppError('MUTATIONS_INVALID','位点替换项格式无效',422)
        position=mutation.get('position')
        old=str(mutation.get('wt','')).upper();new=str(mutation.get('mutant','')).upper()
        if type(position) is not int or position in seen or not 1<=position<=wt_len or len(old)!=1 or len(new)!=1 or old!=sequence[position-1] or new not in AMINO_ACIDS or old==new:
            raise AppError('MUTATION_WT_MISMATCH','位点或原始氨基酸与WT序列不符',422)
        if position<=n_del or position>c_cutoff:
            raise AppError('MUTATION_IN_TRUNCATED_REGION','位点替换落在已截短删除的端基区域内',422)
        seen.add(position);sequence[position-1]=new
        item={'position':position,'wt':old,'mutant':new}
        if mutation.get('chain'):item['chain']=str(mutation['chain'])
        normalized.append(item)
    final_seq=''.join(sequence[n_del:c_cutoff])
    return final_seq,normalized,trunc

def make_variant(owner_id,enzyme_id,mutations=None,truncation=None):
    require_protein_access(owner_id,enzyme_id)
    protein=enzyme(enzyme_id)
    final_seq,normalized,trunc=build_variant_sequence(protein['sequence'],mutations,truncation)
    stored_spec=encode_variant_spec(normalized,trunc)
    value={'id':uid(),'enzyme_id':enzyme_id,'sequence':final_seq,'mutations':normalized,'truncation':trunc,'name':format_variant_name(normalized,trunc)}
    write('INSERT INTO variants VALUES(?,?,?,?,?,?,?)',(value['id'],owner_id,enzyme_id,value['sequence'],hashlib.sha256(value['sequence'].encode()).hexdigest(),stored_spec,now()))
    return value


BIOLOGICAL_COFACTORS = frozenset((
    'MIO', 'MDO', 'HEM', 'HEC', 'HEA', 'FAD', 'FMN', 'NAD', 'NAP', 'NDP', 'NAI',
    'SAM', 'SAH', 'COA', 'ACO', 'UDP', 'U2G', 'UPG', 'PLP', 'TPP', 'THP',
    'ATP', 'ADP', 'AMP', 'GTP', 'GDP', 'ZN', 'MG', 'FE', 'FE2', 'MN', 'CU',
    'CA', 'FES', 'SF4', 'F3S', 'MO', 'CO', 'NI', 'B12', 'PQQ', 'BTN', 'THF',
))
CRYSTAL_ADDITIVES = frozenset((
    'HOH', 'WAT', 'DOD', 'GOL', 'EDO', 'SO4', 'PO4', 'ACT', 'ACY', 'PEG', 'PGE',
    'PG4', '1PE', 'DMS', 'DMSO', 'CL', 'NA', 'K', 'BR', 'IOD', 'FMT', 'TRS',
    'MES', 'HEP', 'EPE', 'CIT', 'MPD', 'BME', 'DTT', 'TRS', 'NH4', 'NO3', 'ACE',
    'NAG', 'BMA', 'MAN', 'GLC', 'BGC', 'GAL', 'FUC', 'XYS', 'FRU', 'SUC', 'NDG',
    'MLA', 'TLA', 'TAR', 'IMD', 'IPA', 'EOH', 'MOH', 'UNX', 'UNL',
))


def classify_components(components):
    comps = [str(c).strip().upper() for c in (components or []) if str(c).strip()]
    cofactors = [c for c in comps if c in BIOLOGICAL_COFACTORS]
    additives = [c for c in comps if c in CRYSTAL_ADDITIVES]
    other_ligands = [c for c in comps if c not in BIOLOGICAL_COFACTORS and c not in CRYSTAL_ADDITIVES]
    return {'cofactors': sorted(set(cofactors)), 'additives': sorted(set(additives)), 'other_ligands': sorted(set(other_ligands))}


def prepare_docking_receptor_file(owner_id, structure_row, selected_chains, cofactor_protocol='auto_clean'):
    """Prepare a clean, SHA256-verified receptor CIF stripping crystal waters/additives/displaceable ligands for FC docking."""
    import gemmi
    src_path = (settings.DATA_ROOT / structure_row['local_path']).resolve()
    if not src_path.is_relative_to(settings.DATA_ROOT.resolve()) or not src_path.is_file():
        raise AppError('FILE_NOT_FOUND', '未找到受体文件', 404)
    st = gemmi.read_structure(str(src_path))
    st.setup_entities()
    selected_set = set(selected_chains)
    for model in st:
        to_del_chains = [ch.name for ch in model if ch.name not in selected_set]
        for cname in to_del_chains:
            model.remove_chain(cname)
        for ch in model:
            for idx in range(len(ch) - 1, -1, -1):
                res = ch[idx]
                info = gemmi.find_tabulated_residue(res.name)
                is_aa = bool(info.is_amino_acid() and res.find_atom('CA', '*'))
                if not is_aa:
                    # Strip all non-amino-acid hetero residues for clean soluble_protein_explicit_microstate_v1 docking
                    # (covalent MIO/modified backbone residues with CA stay intact automatically!)
                    del ch[idx]
    st.remove_empty_chains()
    raw = st.make_mmcif_document().as_string().encode('utf-8')
    sha = hashlib.sha256(raw).hexdigest()
    existing = one('SELECT * FROM files WHERE owner_id=? AND sha256=? AND format=?', (owner_id, sha, 'cif'))
    if existing:
        return existing
    fid = uid()
    out_path = settings.DATA_ROOT / 'cache/prepared_receptor' / owner_id / (fid + '.cif')
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(raw)
    write(
        'INSERT INTO files VALUES(?,?,?,?,?,?,?,?,?)',
        (fid, owner_id, structure_row['id'], str(out_path.relative_to(settings.DATA_ROOT)), sha, len(raw), 'cif', 'prepared_' + cofactor_protocol, now()),
    )
    return one('SELECT * FROM files WHERE id=?', (fid,))
