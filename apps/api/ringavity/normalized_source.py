"""Read selected PMN species/kind partitions through the private OSS cache.

The small locator is the only cross-species object read. Scientific partitions
are read only for an exact requested species/taxonomy or explicitly named PGDB.
Raw BioCyc slots/annotations remain attached to each returned scientific object.
"""
from __future__ import annotations
import gzip,hashlib,html,json,os,re,time
from pathlib import PurePosixPath
from . import settings
from .asset_store import AssetStore,AssetStoreError,configured
from .errors import AppError

FORMAT='pmn-normalized-v1'
RELEASE='PMN17_December2025'
DEFAULT_PREFIX='ringavity/databases/normalized/pmn/v1/'+RELEASE
MAX_LINE=16_000_000
MAX_PART=32_000_000
MAX_PARTITIONS=512
MAX_KIND_RECORDS=400_000
MAX_KIND_BYTES=512*1024**2
MAX_SECONDS=50
KINDS={'compounds','reactions','pathways','enzrxns','proteins','species','organisms'}
def clean(value):return html.unescape(re.sub(r'<[^>]*>','',str(value or ''))).strip()
def values(record,key):return [v['value'] for v in record.get(key,[]) if isinstance(v,dict) and isinstance(v.get('value'),str)]
def first(record,key,default=''):return next(iter(values(record,key)),default)
def xrefs(record):
    result=[]
    for value in values(record,'DBLINKS'):
        match=re.match(r'\(\s*\|?([^\s|]+)\|?\s+"?([^\s"()]+)',value)
        if match:result.append({'database':match[1],'accession':match[2]})
    return result
def identity(database,accession):return 'biocyc:'+database+':'+accession
def formula(record):
    text=' '.join(values(record,'CHEMICAL-FORMULA'));parts=re.findall(r'\(([A-Z][a-z]?) (\d+)\)',text)
    if not parts or re.sub(r'\([A-Z][a-z]? \d+\)','',text).strip():return None
    return ''.join(element+(count if count!='1' else '') for element,count in parts)
class NormalizedPMN:
    def __init__(self,store=None,prefix=None):
        self.prefix=(prefix or os.getenv('PMN_NORMALIZED_PREFIX',DEFAULT_PREFIX)).rstrip('/')
        if not self.prefix.startswith('ringavity/databases/normalized/pmn/v1/') or '..' in self.prefix.split('/'):raise AppError('SOURCE_CONFIG_INVALID','规范化数据源路径无效',503)
        reserve=int(getattr(settings,'DISK_FLOOR_BYTES',float(getattr(settings,'DISK_HARD_FLOOR_GB',5))*1024**3))
        self.store=store or AssetStore.from_environment(settings.DATA_ROOT/'cache/pmn-normalized',prefix='ringavity/databases',max_cache_bytes=256*1024**2,reserve_bytes=reserve,max_asset_bytes=32_000_000)
        self.started=time.monotonic()
    def _time(self):
        if time.monotonic()-self.started>MAX_SECONDS:raise AppError('SOURCE_PARTITION_TIMEOUT','所选物种的查询达到时间上限，已保留缓存，可再次查询',504)
    def read_json(self,key,expected_sha=None,limit=8_000_000):
        self._time()
        try:data=self.store.read_bytes(key,expected_sha=expected_sha,max_bytes=limit)
        except AssetStoreError as exc:
            code='SOURCE_NORMALIZATION_PENDING' if str(exc)=='OSS_ASSET_NOT_FOUND' else 'SOURCE_UNAVAILABLE'
            raise AppError(code,'所选物种的规范化数据正在准备' if code.endswith('PENDING') else '规范化数据源暂不可用',503) from None
        try:return json.loads(data)
        except (ValueError,UnicodeError):raise AppError('SOURCE_PARTITION_INVALID','规范化数据清单格式无效',502) from None
    def locate(self,source_taxon):
        source=clean(source_taxon)
        if not source:raise AppError('SOURCE_TAXON_REQUIRED','请选择准确参考物种或taxonomy ID',422)
        locator=self.read_json(self.prefix+'/locator.json')
        if locator.get('schema_version')!=1 or locator.get('format_version')!=FORMAT or locator.get('source_version')!=RELEASE:raise AppError('SOURCE_PARTITION_INVALID','规范化来源版本不匹配',502)
        entries=locator.get('databases',[])
        if not isinstance(entries,list) or len(entries)>583:raise AppError('SOURCE_PARTITION_INVALID','物种定位清单超出范围',502)
        matches=[]
        for entry in entries:
            same_database=source in (entry.get('source_db'),entry.get('archive_id'))
            names=[clean(name).casefold() for species in entry.get('species',[]) for name in species.get('names',[])]
            taxids=[str(taxid) for species in entry.get('species',[]) for taxid in species.get('taxon_ids',[])]
            if same_database or source.isdigit() and source in taxids or not source.isdigit() and source.casefold() in names:matches.append(entry)
        if len(matches)>1:raise AppError('SOURCE_DATABASE_AMBIGUOUS','该物种对应多个来源库，请使用明确来源库编号选择',422)
        if not matches:return None
        entry=matches[0];key=entry.get('manifest_key','')
        archive=entry.get('archive_id','');digest=entry.get('source_archive_sha256','')
        if not re.fullmatch('[a-f0-9]{16}',archive) or not re.fullmatch('[a-f0-9]{64}',digest) or not re.fullmatch('[a-f0-9]{64}',entry.get('manifest_sha256','')):raise AppError('SOURCE_PARTITION_INVALID','来源身份字段无效',502)
        root=self.prefix+'/'+archive+'/'+digest[:16]
        if key!=root+'/manifest.json':raise AppError('SOURCE_PARTITION_INVALID','来源清单不属于所选物种库',502)
        manifest=self.read_json(key,entry.get('manifest_sha256'))
        if manifest.get('format_version')!=FORMAT or manifest.get('source_db')!=entry.get('source_db') or manifest.get('source_archive_sha256')!=digest or manifest.get('source_version')!=RELEASE:raise AppError('SOURCE_PARTITION_INVALID','来源清单与物种定位记录不一致',502)
        return {'entry':entry,'manifest':manifest,'root':root}
    def rows(self,selected,kind):
        if kind not in KINDS:raise AppError('SOURCE_KIND_INVALID','来源记录类别无效',422)
        info=selected['manifest'].get('kinds',{}).get(kind,{})
        parts=info.get('partitions',[])
        if not isinstance(parts,list) or len(parts)>MAX_PARTITIONS or int(info.get('records',0))>MAX_KIND_RECORDS:raise AppError('SOURCE_QUERY_BOUND','当前物种分区超出本次查询范围',413)
        total_bytes=0;total_records=0
        for part in parts:
            self._time();key=part.get('key','');root=selected['root']+'/'+kind+'/'
            if not key.startswith(root) or not re.fullmatch(r'part-\d{5}\.jsonl\.gz',key[len(root):]):raise AppError('SOURCE_PARTITION_INVALID','分区路径越出所选物种与类别',502)
            if not re.fullmatch('[a-f0-9]{64}',part.get('sha256','')) or not re.fullmatch('[a-f0-9]{64}',part.get('uncompressed_sha256','')):raise AppError('SOURCE_PARTITION_INVALID','分区缺少完整性校验字段',502)
            length=int(part.get('uncompressed_bytes',0));total_bytes+=length
            if not 0<length<=MAX_PART or total_bytes>MAX_KIND_BYTES:raise AppError('SOURCE_QUERY_BOUND','分区解压读取超过当前查询范围',413)
            digest=hashlib.sha256();seen_bytes=0;count=0
            try:
                with self.store.open_asset(key,expected_sha=part.get('sha256')) as (stream,metadata):
                    if metadata.bytes!=part.get('bytes'):raise AppError('SOURCE_PARTITION_INVALID','分区字节数与清单不一致',502)
                    with gzip.GzipFile(fileobj=stream,mode='rb') as lines:
                        while True:
                            line=lines.readline(MAX_LINE+1)
                            if not line:break
                            self._time();seen_bytes+=len(line);count+=1;total_records+=1
                            if len(line)>MAX_LINE or seen_bytes>length or total_records>MAX_KIND_RECORDS:raise AppError('SOURCE_QUERY_BOUND','来源记录超过当前读取范围',413)
                            digest.update(line);row=json.loads(line)
                            if row.get('schema_version')!=1 or row.get('source_db')!=selected['entry']['source_db'] or row.get('kind')!=kind or row.get('source_version')!=RELEASE or row.get('source_file_sha256')!=info.get('source_sha256') or not isinstance(row.get('record'),dict):raise AppError('SOURCE_PARTITION_INVALID','分区内容不属于所选版本或类别',502)
                            yield row
                if seen_bytes!=length or digest.hexdigest()!=part.get('uncompressed_sha256') or count!=part.get('records'):raise AppError('SOURCE_PARTITION_INVALID','分区解压后完整性校验失败',502)
            except (OSError,EOFError,UnicodeError,ValueError,AssetStoreError):raise AppError('SOURCE_PARTITION_INVALID','规范化分区读取或完整性校验失败',502) from None
    def records(self,selected,kind,wanted):
        return {row['accession']:row for row in self.rows(selected,kind) if row.get('accession') in wanted}
    def provenance(self,selected,row):
        return {'source_db':row['source_db'],'source_version':row['source_version'],'source_archive_sha256':selected['entry']['source_archive_sha256'],'source_file_sha256':row['source_file_sha256'],'accession':row['accession'],'kind':row['kind'],'storage':'private_oss_normalized','parser_version':selected['manifest'].get('parser_version')}
    def compound(self,selected,row):
        record=row['record'];key=first(record,'INCHI-KEY').removeprefix('InChIKey=') or None
        return {'id':identity(row['source_db'],row['accession']),'name':clean(first(record,'COMMON-NAME',row['accession'])),'formula':formula(record),'smiles':first(record,'SMILES') or None,'inchi_key':key,'source_url':'https://plantcyc.org/','xref':xrefs(record),'provenance':self.provenance(selected,row),'raw_source':record}
    def find_target(self,selected,target):
        wanted_id=target.get('id','');wanted_key=target.get('inchi_key');found=[]
        for row in self.rows(selected,'compounds'):
            record=row['record'];actual_key=first(record,'INCHI-KEY').removeprefix('InChIKey=')
            if wanted_key and actual_key and wanted_key!=actual_key:continue
            match=identity(row['source_db'],row['accession'])==wanted_id or bool(wanted_key and actual_key==wanted_key)
            if not match and ':' in wanted_id:
                namespace,accession=wanted_id.split(':',1)
                aliases={'pubchem':{'PUBCHEM','PUBCHEM-COMPOUND'},'kegg':{'LIGAND-CPD','KEGG','KEGG-COMPOUND'},'chebi':{'CHEBI'}}.get(namespace,set())
                match=any(ref['database'].upper() in aliases and ref['accession'].removeprefix('CHEBI:')==accession for ref in xrefs(record))
            if match:found.append(row)
            if len(found)>64:raise AppError('TARGET_AMBIGUOUS','目标产物对应过多记录，请核对准确化学身份',422)
        return found
    def routes(self,source_taxon,target):
        selected=self.locate(source_taxon)
        if not selected:return {'routes':[],'status':'source_normalization_pending','source_taxon':source_taxon,'data_source':'private_oss_normalized'}
        matches=self.find_target(selected,target)
        if not matches:return {'routes':[],'status':'no_target_identity_match','source_taxon':source_taxon,'source_db':selected['entry']['source_db'],'data_source':'private_oss_normalized'}
        target_ids={row['accession'] for row in matches};terminals={}
        for row in self.rows(selected,'reactions'):
            direction=first(row['record'],'REACTION-DIRECTION')
            products=values(row['record'],'LEFT' if direction in ('RIGHT-TO-LEFT','PHYSIOL-RIGHT-TO-LEFT') else 'RIGHT')
            if target_ids.intersection(products):terminals[row['accession']]=row
            if len(terminals)>64:raise AppError('SOURCE_QUERY_BOUND','目标产物关联反应过多，请选择更具体研究范围',413)
        paths=[]
        for row in self.rows(selected,'pathways'):
            if len(paths)<8 and set(values(row['record'],'REACTION-LIST')).intersection(terminals):paths.append(row)
        wanted=set(terminals)
        for row in paths:
            if len(values(row['record'],'REACTION-LIST'))>80:raise AppError('SOURCE_QUERY_BOUND','参考路线超过80个反应，请选择更具体路径',413)
            wanted.update(values(row['record'],'REACTION-LIST'))
        if len(wanted)>400:raise AppError('SOURCE_QUERY_BOUND','参考路径步骤超出本次查询范围',413)
        reactions=self.records(selected,'reactions',wanted)
        compounds_needed={value for row in reactions.values() for field in ('LEFT','RIGHT') for value in values(row['record'],field)}
        compounds=self.records(selected,'compounds',compounds_needed)
        activities=self.records(selected,'enzrxns',{value for row in reactions.values() for value in values(row['record'],'ENZYMATIC-REACTION')})
        proteins=self.records(selected,'proteins',{value for row in activities.values() for value in values(row['record'],'ENZYME')})
        database=selected['entry']['source_db'];species=next((species.get('name') for species in selected['entry'].get('species',[]) if species.get('name')),source_taxon)
        steps={key:self.reaction_step(selected,row,compounds,activities,proteins,species) for key,row in reactions.items()}
        routes=[]
        for row in paths:
            accessions=values(row['record'],'REACTION-LIST')
            routes.append({'id':identity(database,row['accession']),'title':clean(first(row['record'],'COMMON-NAME',row['accession'])),'source':'PMN original '+database,'source_url':'https://plantcyc.org/','species':species,'steps':[steps[key] for key in accessions if key in steps],'evidence_level':'database_pathway','scope':'reference_not_host_pathway','step_order':'source_reaction_list','predecessors':values(row['record'],'PREDECESSORS'),'provenance':self.provenance(selected,row),'raw_source':row['record']})
        if not routes:
            for key in terminals:
                routes.append({'id':'terminal:'+identity(database,key),'title':steps[key]['equation'],'source':'PMN original '+database,'source_url':'https://plantcyc.org/','species':species,'steps':[steps[key]],'route_type':'terminal_reaction','evidence_level':'database_reaction','scope':'reference_not_host_pathway','provenance':steps[key]['provenance']})
        result={'routes':routes[:12],'status':'completed' if routes else 'no_reference_route','source_taxon':source_taxon,'source_db':database,'data_source':'private_oss_normalized'}
        if len(json.dumps(result,ensure_ascii=False).encode())>16_000_000:raise AppError('SOURCE_QUERY_BOUND','参考路线内容超过当前响应范围，请缩小研究范围',413)
        return result
    def reaction_step(self,selected,row,compounds,activities,proteins,species):
        record=row['record'];database=row['source_db'];direction=first(record,'REACTION-DIRECTION');reverse=direction in ('RIGHT-TO-LEFT','PHYSIOL-RIGHT-TO-LEFT')
        def side(field):
            result=[]
            for item in record.get(field,[]):
                accession=item['value'];compound=compounds.get(accession)
                value=self.compound(selected,compound) if compound else {'id':identity(database,accession),'name':accession,'identity_status':'not_available'}
                raw_coefficient=(item.get('annotations',{}).get('COEFFICIENT') or ['1'])[0]
                try:coefficient=float(raw_coefficient);coefficient=coefficient if coefficient>0 else None
                except (TypeError,ValueError):coefficient=None
                result.append({**value,'stoichiometry':coefficient,'stoichiometry_raw':raw_coefficient,'compartment':item.get('annotations',{}).get('COMPARTMENT',[]),'source_annotations':item.get('annotations',{})})
            return result
        substrates=side('RIGHT' if reverse else 'LEFT');products=side('LEFT' if reverse else 'RIGHT');enzyme_rows=[activities[v] for v in values(record,'ENZYMATIC-REACTION') if v in activities]
        reference=[];cofactors=list(values(record,'COFACTORS'))
        for activity in enzyme_rows:
            cofactors+=values(activity['record'],'COFACTORS')
            for accession in values(activity['record'],'ENZYME'):
                protein=proteins.get(accession)
                if not protein:continue
                p=protein['record'];sequence=re.sub(r'\s','',first(p,'SEQUENCE'))
                links=[v for v in xrefs(p) if v['database'].upper() in ('UNIPROT','SWISS-PROT','SWISSPROT','TREMBL')]
                cofactors+=values(p,'COFACTORS')
                if sequence and re.fullmatch('[ACDEFGHIKLMNPQRSTVWYXBZUOJ]+',sequence):
                    reference.append({'id':identity(database,protein['accession']),'accession':links[0]['accession'] if links else identity(database,protein['accession']),'name':clean(first(p,'COMMON-NAME',protein['accession'])),'organism':species,'sequence':sequence,'source_url':'https://plantcyc.org/','basis':'PMN explicit reaction/activity/protein link','provenance':self.provenance(selected,protein),'raw_source':p})
        terms=lambda side:' + '.join((str(v['stoichiometry'])+' ' if v['stoichiometry'] not in (1,None) else '')+v['name'] for v in side)
        supported=direction in ('LEFT-TO-RIGHT','RIGHT-TO-LEFT','PHYSIOL-LEFT-TO-RIGHT','PHYSIOL-RIGHT-TO-LEFT','REVERSIBLE')
        return {'reaction_id':identity(database,row['accession']),'equation':terms(substrates)+(' ⇌ ' if direction=='REVERSIBLE' else ' → ' if supported else ' = ')+terms(products),'ec':','.join(value.removeprefix('EC-') for value in values(record,'EC-NUMBER')),'source':'PMN original '+database,'source_url':'https://plantcyc.org/','substrates':substrates,'products':products,'direction':direction,'chemical_status':'complete' if supported and substrates and products and all(v['stoichiometry'] is not None for v in substrates+products) else 'unknown','cofactors':list(dict.fromkeys(cofactors)),'reference_proteins':reference,'reference_accessions':list(dict.fromkeys(link['accession'] for activity in enzyme_rows for accession in values(activity['record'],'ENZYME') if accession in proteins for link in xrefs(proteins[accession]['record']) if link['database'].upper() in ('UNIPROT','SWISS-PROT','SWISSPROT','TREMBL'))),'provenance':self.provenance(selected,row),'raw_source':record}

def reference_routes(source_taxon,target):
    if not configured():return {'routes':[],'status':'source_not_configured','source_taxon':source_taxon,'data_source':'private_oss_normalized'}
    try:return NormalizedPMN().routes(source_taxon,target)
    except AssetStoreError:raise AppError('SOURCE_UNAVAILABLE','规范化数据源暂不可用',503) from None
