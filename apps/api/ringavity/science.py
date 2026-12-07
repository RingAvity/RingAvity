"""On-demand, source-linked chemical, reaction, protein and literature data."""
from contextlib import closing
import json
import html
import re
from urllib.parse import quote, urlencode
from .db import all_rows, one, write, get_db, encode
from .net import fetch, fetch_json
from .errors import AppError
from .chemical_identity import resolve as reconcile_compounds
from . import normalized_source

ALIASES={'苯甲醇':'benzyl alcohol','苯甲醛':'benzaldehyde','水杨酸甲酯':'methyl salicylate','异丁香酚':'isoeugenol',
         '水杨酸':'salicylic acid','肉桂酸':'cinnamic acid','反式肉桂酸':'trans-cinnamic acid',
         '对香豆酸':'p-coumaric acid','咖啡酸':'caffeic acid','阿魏酸':'ferulic acid',
         '香兰素':'vanillin','香草醛':'vanillin','丁香酚':'eugenol','苯甲酸':'benzoic acid',
         'L-苯丙氨酸':'L-phenylalanine','苯丙氨酸':'L-phenylalanine','乙酸苄酯':'benzyl acetate',
         '苯甲酰辅酶A':'benzoyl-CoA','乙酰辅酶A':'acetyl-CoA','苯乙醇':'2-phenylethanol','2-苯乙醇':'2-phenylethanol',
         '松柏醇':'coniferyl alcohol','苯甲基樱草糖苷':'benzyl beta-primeveroside'}
# PMN uses the conjugate base in its biochemical reaction participants. Keep
# the full structure and charge distinct in chemical identity and docking.
# https://www.ebi.ac.uk/chebi/CHEBI:30762
PMN_CONJUGATE_KEYS={'YGSDEFSMJLZEOE-UHFFFAOYSA-N': 'YGSDEFSMJLZEOE-UHFFFAOYSA-M'}
CURRENCY={'C00001','C00002','C00003','C00004','C00005','C00006','C00007','C00008','C00009','C00010','C00011','C00013','C00014','C00080'}

def display_name(value):
    # BioCyc uses limited typographic HTML in chemical labels. Display plain,
    # decoded scientific names; never render database HTML as executable markup.
    return re.sub(r'</?(?:i|em|b|strong|sub|sup)(?:\s[^>]*)?>', '', html.unescape(str(value or '')), flags=re.I)

def _resolve_local_smiles(cid, name, payload):
    dblinks=(payload.get('kegg') or {}).get('DBLINKS') or []
    for dl in dblinks:
        if isinstance(dl,str) and dl.startswith('ChEBI:'):
            for chid in re.findall(r'\d+',dl):
                hit=one("SELECT smiles FROM compounds WHERE id=? AND smiles IS NOT NULL AND trim(smiles)<>''",('chebi:'+chid,))
                if hit:return hit['smiles']
    cands=[name]+[x for x in (payload.get('synonyms') or [])[:3] if isinstance(x,str)]
    for nm in cands:
        if not nm:continue
        hit=one("SELECT smiles FROM compounds WHERE name=? COLLATE NOCASE AND smiles IS NOT NULL AND trim(smiles)<>'' LIMIT 1",(nm.strip(),))
        if hit:return hit['smiles']
    return None

def compound(record):
    if not record:return None
    result={k:record.get(k) for k in ('id','name','formula','smiles','inchi_key','molecular_weight','source_url')}
    result['name']=display_name(result['name'])
    payload=json.loads(record.get('payload_json') or '{}')
    result['synonyms']=payload.get('synonyms',[])
    if not (result.get('smiles') or '').strip():
        smi=_resolve_local_smiles(result.get('id'),result['name'],payload)
        if smi:
            result['smiles']=smi
            try:write("UPDATE compounds SET smiles=? WHERE id=? AND (smiles IS NULL OR trim(smiles)='')",(smi,result['id']))
            except Exception:pass
    return result

def save_compound(value,payload=None):
    with closing(get_db()) as db:
        db.execute('''INSERT INTO compounds(id,name,formula,smiles,inchi_key,molecular_weight,source_url,payload_json) VALUES(?,?,?,?,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET name=excluded.name,formula=COALESCE(excluded.formula,compounds.formula),smiles=COALESCE(excluded.smiles,compounds.smiles),inchi_key=COALESCE(excluded.inchi_key,compounds.inchi_key),molecular_weight=COALESCE(excluded.molecular_weight,compounds.molecular_weight),source_url=excluded.source_url,payload_json=excluded.payload_json''',
        (value['id'],value['name'],value.get('formula'),value.get('smiles'),value.get('inchi_key'),value.get('molecular_weight'),value.get('source_url'),encode(payload or {})))
        db.commit()
    return compound(one('SELECT * FROM compounds WHERE id=?',(value['id'],)))

async def search_compounds(query, *, pubchem_only=False):
    q=query.strip()
    if not q or len(q)>500:raise AppError('QUERY_INVALID','请输入有效分子名称或标识',422)
    target=ALIASES.get(q,q)
    cached=all_rows('SELECT * FROM compounds WHERE id=? OR name=? COLLATE NOCASE OR name=? COLLATE NOCASE LIMIT 20',(q,q,target))
    if pubchem_only:cached=[r for r in cached if r['id'].startswith('pubchem:')]
    if any(row.get('smiles') for row in cached):return reconcile_compounds([compound(r) for r in cached],all_rows)
    if re.fullmatch(r'C\d{5}',q,re.I):
        result=await kegg_compound(q.upper())
        return reconcile_compounds([result],all_rows)
    cid=re.sub(r'^(?:pubchem:|CID\s*)','',q,flags=re.I)
    if cid.isdigit():cids=[int(cid)]
    else:
        mode='inchikey' if re.fullmatch(r'[A-Z]{14}-[A-Z]{10}-[A-Z]',target) else 'smiles' if any(x in target for x in ('=','#','(',')','[',']')) and ' ' not in target else 'name'
        url='https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/'+mode+'/'+quote(target,safe='')+'/cids/JSON'
        try:
            response=await fetch_json(url)
        except AppError as exc:
            if exc.code!='SOURCE_NOT_FOUND':raise
            response={}
        cids=response.get('IdentifierList',{}).get('CID',[])[:6]
    if not cids:return reconcile_compounds([compound(r) for r in cached],all_rows)
    try:
        prop=await fetch_json('https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/'+','.join(map(str,cids))+'/property/Title,MolecularFormula,MolecularWeight,SMILES,InChIKey/JSON')
    except AppError as exc:
        if exc.code!='SOURCE_NOT_FOUND':raise
        return reconcile_compounds([compound(r) for r in cached],all_rows)
    output=[]
    for p in prop.get('PropertyTable',{}).get('Properties',[]):
        value={'id':'pubchem:'+str(p['CID']),'name':p.get('Title',target),'formula':p.get('MolecularFormula'),'molecular_weight':float(p['MolecularWeight']) if p.get('MolecularWeight') else None,'smiles':p.get('SMILES') or p.get('ConnectivitySMILES') or p.get('CanonicalSMILES'),'inchi_key':p.get('InChIKey'),'source_url':'https://pubchem.ncbi.nlm.nih.gov/compound/'+str(p['CID'])}
        if q in ALIASES:value['name']=q
        output.append(save_compound(value,{'synonyms':[target], 'provider':'pubchem','retrieved_property_fields':list(p)}))
    return reconcile_compounds(output,all_rows)

def flatfile(text):
    result={};field=None
    for line in text.splitlines():
        if line.startswith('///'):break
        label=line[:12].strip();value=line[12:].strip()
        if label:field=label
        if field:result.setdefault(field,[]).append(value)
    return result

async def kegg_compound(accession):
    if not re.fullmatch(r'C\d{5}',accession):raise AppError('COMPOUND_INVALID','化合物编号无效',422)
    old=one('SELECT * FROM compounds WHERE id=?',('kegg:'+accession,))
    if old and old.get('formula'):return compound(old)
    text=(await fetch('https://rest.kegg.jp/get/'+accession)).decode()
    data=flatfile(text)
    names=' '.join(data.get('NAME',[accession])).rstrip(';').split('; ')
    value={'id':'kegg:'+accession,'name':names[0],'formula':' '.join(data.get('FORMULA',[])) or None,'molecular_weight':float(data['EXACT_MASS'][0]) if data.get('EXACT_MASS') else None,'source_url':'https://www.kegg.jp/entry/'+accession}
    return save_compound(value,{'kegg':data,'synonyms':names,'chemical_status':'identity_record'})

async def target_kegg_ids(target):
    if target['id'].startswith('kegg:'):return [target['id']]
    direct=all_rows("SELECT accession FROM compound_xrefs WHERE compound_id=? AND lower(db_name) IN ('kegg','kegg compound')",(target['id'],))
    values=['kegg:'+r['accession'].removeprefix('kegg:') for r in direct if re.fullmatch(r'(?:kegg:)?C\d{5}',r['accession'])]
    if values:return values
    payload=json.loads(one('SELECT payload_json FROM compounds WHERE id=?',(target['id'],))['payload_json'])
    names=payload.get('synonyms',[])+[target['name']]
    name=next((n for n in names if re.fullmatch(r'[A-Za-z0-9 ,()\-]+',n)),'')
    if not name:return []
    text=(await fetch('https://rest.kegg.jp/find/compound/'+quote(name,safe=''))).decode()
    for line in text.splitlines():
        parts=line.split('\t',1)
        if len(parts)!=2:continue
        accession=parts[0].removeprefix('cpd:')
        synonyms=[s.strip().casefold() for s in parts[1].split(';')]
        if name.casefold() in synonyms and re.fullmatch(r'C\d{5}',accession):
            values.append('kegg:'+accession)
            write('INSERT OR IGNORE INTO compound_xrefs VALUES(?,?,?)',(target['id'],'kegg',accession))
    return values[:3]

async def complete_reaction(reaction_id):
    record=one('SELECT * FROM reactions WHERE id=?',(reaction_id,))
    if not record:return None
    if record['equation'] and all_rows('SELECT * FROM reaction_participants WHERE reaction_id=?',(reaction_id,)):
        return record
    accession=reaction_id.removeprefix('kegg:')
    if not re.fullmatch(r'R\d{5}',accession):return None
    raw=(await fetch('https://rest.kegg.jp/get/'+accession)).decode()
    data=flatfile(raw);equation=' '.join(data.get('EQUATION',[]));definition=' '.join(data.get('DEFINITION',[]))
    if not equation or not any(s in equation for s in ('<=>','=>','<=')):return None
    sides=re.split(r'\s*(?:<=>|=>|<=)\s*',equation)
    if len(sides)!=2:return None
    if '<=' in equation and '<=>' not in equation:sides.reverse()
    terms=[]
    for side,text in zip(('substrate','product'),sides):
        for term in text.split(' + '):
            m=re.fullmatch(r'(?:(\d+(?:\.\d+)?) )?(C\d{5})',term.strip())
            if not m:return None # symbolic stoichiometry must not be silently guessed.
            terms.append((side,m.group(2),float(m.group(1) or 1)))
    import asyncio as _aio
    await _aio.gather(*(kegg_compound(cid) for _,cid,_ in terms),return_exceptions=True)
    payload=json.loads(record.get('payload_json') or '{}');payload.update({'chemical_status':'complete','kegg_record':data,'equation_ids':equation,'direction':'reversible' if '<=>' in equation else 'forward','source_url':'https://www.kegg.jp/entry/'+accession})
    with closing(get_db()) as db:
        db.execute('UPDATE reactions SET equation=?,ec=?,source_url=?,payload_json=? WHERE id=?',(definition or equation,' '.join(data.get('ENZYME',[])),payload['source_url'],encode(payload),reaction_id))
        db.execute('DELETE FROM reaction_participants WHERE reaction_id=?',(reaction_id,))
        for side,cid,stoich in terms:
            db.execute('INSERT INTO reaction_participants VALUES(?,?,?,?,?)',(reaction_id,'kegg:'+cid,side,stoich,int(cid in CURRENCY)))
        db.commit()
    return one('SELECT * FROM reactions WHERE id=?',(reaction_id,))

def reaction_step(record, *, reverse=False):
    participants=all_rows('SELECT c.*,rp.side,rp.stoichiometry,rp.is_currency FROM reaction_participants rp JOIN compounds c ON c.id=rp.compound_id WHERE rp.reaction_id=?',(record['id'],))
    data={'reaction_id':record['id'],'equation':record['equation'],'ec':record['ec'] or '', 'source_url':record['source_url'],'substrates':[],'products':[],'cofactors':[]}
    if reverse:
        opposite={'substrate':'product','product':'substrate'}
        participants=[{**p,'side':opposite[p['side']]} for p in participants]
    for p in participants:
        item={**compound(p),'stoichiometry':p['stoichiometry'],'side':p['side']}
        if p['is_currency']:data['cofactors'].append((str(p['stoichiometry'])+' ' if p['stoichiometry']!=1 else '')+item['name'])
        else:data['substrates' if p['side']=='substrate' else 'products'].append(item)
    if participants:
        def side_label(side):
            return ' + '.join((str(p['stoichiometry']).removesuffix('.0')+' ' if p['stoichiometry']!=1 else '')+display_name(p['name']) for p in participants if p['side']==side)
        direction=json.loads(record.get('payload_json') or '{}').get('direction')
        reversible=direction=='reversible' or '<=>' in record['equation']
        data['equation']=side_label('substrate')+(' ⇌ ' if reversible else ' → ')+side_label('product')
    return data

def local_curated_routes(target):
    """Use original PMN chemical identities and explicit pathway predecessors only."""
    # Search can enrich a sparse source record via an exact explicit cross-reference.
    # Resolve it again when a study reloads the original ID from the database.
    exact_key=target.get('inchi_key')
    if not exact_key:
        exact_key=reconcile_compounds([target],all_rows)[0].get('inchi_key')
    identities={target['id']}
    for key in (exact_key, PMN_CONJUGATE_KEYS.get(exact_key)):
        if key:
            identities.update(r['id'] for r in all_rows('SELECT id FROM compounds WHERE inchi_key=?',(key,)))
    existing=one('SELECT payload_json FROM compounds WHERE id=?',(target['id'],))
    aliases=json.loads(existing['payload_json']).get('synonyms',[]) if existing else []
    for name in [target['name'],*aliases[:4]]:
        # Never join two explicitly different stereochemical identities by name.
        identities.update(r['id'] for r in all_rows("SELECT id FROM compounds WHERE name=? COLLATE NOCASE AND id LIKE 'biocyc:%' AND (inchi_key IS NULL OR inchi_key=?) AND (formula IS NULL OR formula=?)",(name,target.get('inchi_key'),target.get('formula'))))
    if not identities:return []
    placeholders=','.join('?' for _ in identities)
    terminal_prod=all_rows("SELECT DISTINCT r.* FROM reaction_participants rp JOIN reactions r ON r.id=rp.reaction_id WHERE rp.compound_id IN ("+placeholders+") AND rp.side='product' AND (r.source LIKE 'PMN original %' OR r.source LIKE 'Rhea%') AND r.equation<>'' LIMIT 8",tuple(identities))
    terminal_sub=all_rows("SELECT DISTINCT r.* FROM reaction_participants rp JOIN reactions r ON r.id=rp.reaction_id WHERE rp.compound_id IN ("+placeholders+") AND rp.side='substrate' AND (r.source LIKE 'PMN original %' OR r.source LIKE 'Rhea%') AND r.equation<>'' LIMIT 6",tuple(identities))
    seen_rx={r['id'] for r in terminal_prod}
    terminal=list(terminal_prod)+[r for r in terminal_sub if r['id'] not in seen_rx]
    if not terminal:
        terminal=all_rows("SELECT DISTINCT r.* FROM reaction_participants rp JOIN reactions r ON r.id=rp.reaction_id WHERE rp.compound_id IN ("+placeholders+") AND rp.side IN ('product','substrate') AND r.equation<>'' LIMIT 10",tuple(identities))
    routes=[]
    for reaction in terminal:
        payload=json.loads(reaction.get('payload_json') or '{}')
        paths=all_rows('SELECT p.* FROM pathway_steps ps JOIN pathways p ON p.id=ps.pathway_id WHERE ps.reaction_id=? AND p.source LIKE ? LIMIT 8',(reaction['id'],'PMN original %'))
        for path in paths or [None]:
            selected=[reaction]
            if path:
                source=json.loads(path['payload_json']);raw_record=source.get('record',{});graph={}
                for value in raw_record.get('PREDECESSORS',[]):
                    text=value['value'] if isinstance(value,dict) else str(value)
                    ids=re.findall(r'[A-Za-z0-9_.:-]+',text)
                    if ids:graph.setdefault(ids[0],[]).extend(ids[1:])
                prefix=reaction['id'].rsplit(':',1)[0]+':';last=reaction['id'].rsplit(':',1)[1]
                ordered=[];seen=set();active=set();complete=True
                def visit(identifier,depth=0):
                    nonlocal complete
                    # A source may declare a real metabolic cycle. Its cyclic
                    # predecessor chain is not an ordered biosynthesis route.
                    if identifier in active:complete=False;return
                    if identifier in seen:return
                    if depth>=8 or len(seen)>=12:complete=False;return
                    active.add(identifier)
                    for prior in graph.get(identifier,[]):visit(prior,depth+1)
                    active.remove(identifier)
                    seen.add(identifier)
                    row=one('SELECT * FROM reactions WHERE id=? AND equation<>\'\'',(prefix+identifier,))
                    if row and all_rows('SELECT 1 FROM reaction_participants WHERE reaction_id=? LIMIT 1',(row['id'],)):ordered.append(row)
                    else:complete=False
                if graph:
                    visit(last)
                    if complete and ordered:selected=ordered
            steps=[reaction_step(r) for r in selected]
            title=path['title'] if path and len(selected)>1 else reaction['equation']
            route={'id':'pmn_'+(path['id'] if path else reaction['id']).replace(':','_')+'_'+reaction['id'].rsplit(':',1)[1],'title':html.unescape(re.sub(r'<[^>]+>','',title)),'source':reaction['source'],'source_url':'https://plantcyc.org/','species':path.get('species') or '' if path else '', 'steps':steps,'route_type':'curated_pathway' if len(selected)>1 else 'terminal_reaction','source_pathway_id':path['id'] if path else None}
            # A cyclic or incomplete pathway can fall back to the same terminal
            # reaction as another source pathway in this database.
            if len(selected)==1 and any(len(old['steps'])==1 and old['steps'][0]['reaction_id']==reaction['id'] for old in routes):
                continue
            routes.append(route)
            if len(routes)>=12:return routes
    return routes

def store_routes(study_id,routes):
    with closing(get_db()) as db:
        db.execute('DELETE FROM study_routes WHERE study_id=?',(study_id,))
        for route in routes:db.execute('INSERT INTO study_routes VALUES(?,?,?)',(study_id,route['id'],encode(route)))
        db.commit()

async def find_pathways(study):
    if not study.get('target_compound_id'):raise AppError('TARGET_REQUIRED','当前研究尚未指定目标产物，请先选择目标分子；独立蛋白对接可直接在 RingAgent 或对接页继续',422)
    target=compound(one('SELECT * FROM compounds WHERE id=?',(study['target_compound_id'],)))
    if not target:raise AppError('TARGET_NOT_FOUND','目标分子不存在',404)
    import asyncio
    curated_all=local_curated_routes(target)
    plant=json.loads(study.get('plant_context_json') or '{}').get('scope','Viridiplantae')
    current=one('SELECT payload_json FROM study_contexts WHERE study_id=?',(study['id'],))
    if current:plant=json.loads(current['payload_json']).get('plant_organism',plant)
    specific=bool(plant and plant.casefold() not in ('viridiplantae','plants','plant','植物','33090'))
    curated=[route for route in curated_all if str(route.get('species','')).casefold()==plant.casefold()] if specific else curated_all
    if curated:
        store_routes(study['id'],curated)
        return {'routes':curated,'status':'ready'}
    if specific:
        try:
            result=await asyncio.wait_for(asyncio.to_thread(normalized_source.reference_routes,plant,target),timeout=3.5)
        except Exception:
            result={}
        if result.get('routes'):
            cache_normalized_routes(result['routes'])
            store_routes(study['id'],result['routes'])
            return {**result,'status':'ready'}
        # Fall back instantly to Viridiplantae curated PlantCyc routes (rich multi-step + SMILES, <50ms!)
        if curated_all:
            store_routes(study['id'],curated_all)
            return {'routes':curated_all,'status':'ready'}
    kegg_ids=await target_kegg_ids(target)
    if not kegg_ids:return {'routes':[],'status':'awaiting_mapping'}
    candidates=[]
    for cid in kegg_ids:
        # Fast indexed reaction_participants lookup (<1ms) BEFORE any external KEGG round-trip!
        local_rx=all_rows('SELECT DISTINCT reaction_id AS id FROM reaction_participants WHERE compound_id=? LIMIT 12',(cid,))
        candidates.extend(r['id'] for r in local_rx)
        if len(candidates)<6:
            try:
                links=(await asyncio.wait_for(fetch('https://rest.kegg.jp/link/reaction/'+cid.removeprefix('kegg:')),timeout=5.0)).decode()
                candidates.extend('kegg:'+m for m in re.findall(r'rn:(R\d{5})',links))
            except Exception:pass
    candidates=list(dict.fromkeys(candidates))[:6]
    for rid in candidates:
        if not one('SELECT id FROM reactions WHERE id=?',(rid,)):
            write('INSERT INTO reactions(id,equation,ec,source,source_url,payload_json) VALUES(?,?,?,?,?,?)',(rid,'','','KEGG','https://www.kegg.jp/entry/'+rid.removeprefix('kegg:'),'{}'))
    # Fetch missing KEGG reactions concurrently instead of sequentially!
    async def _safe_complete(rid):
        try:return await asyncio.wait_for(complete_reaction(rid),timeout=6.0)
        except Exception:return None
    completed=await asyncio.gather(*(_safe_complete(rid) for rid in candidates))
    routes=[]
    for rid,record in zip(candidates,completed):
        if not record:continue
        step=reaction_step(record)
        target_sides=[p['id'] for p in step['products']]
        reversed_step=False
        if not any(x in target_sides for x in kegg_ids):
            data=json.loads(record.get('payload_json') or '{}')
            if data.get('direction')=='reversible' and any(p['id'] in kegg_ids for p in step['substrates']):
                step=reaction_step(record,reverse=True);reversed_step=True
            else:continue
        paths=all_rows('SELECT p.* FROM pathway_steps ps JOIN pathways p ON p.id=ps.pathway_id WHERE ps.reaction_id=? LIMIT 8',(rid,))
        # Pathway membership alone does not establish one species or full upstream order.
        route={'id':'terminal_'+rid.replace(':','_'),'title':step['equation'],'source':record['source'],'source_url':record['source_url'],'species':'','steps':[step],'pathway_memberships':[{'id':p['id'],'title':p['title'],'source_url':p['source_url']} for p in paths],'route_type':'terminal_reaction','species_context':'Viridiplantae','species_evidence':'reaction_database_membership','reversed_reversible_reaction':reversed_step}
        routes.append(route)
        if len(routes)>=6:break
    store_routes(study['id'],routes)
    return {'routes':routes,'status':'ready' if routes else 'awaiting_reaction_data'}

def cache_normalized_routes(routes):
    """Materialize only selected source objects for existing downstream tools.

    This is a scientific read cache, not a 583-PGDB import. Existing scientific
    rows and user/Study tables are never replaced. Raw slots and version hashes
    remain attached so enzyme and substrate selection retain exact provenance.
    """
    with closing(get_db()) as db:
        for route in routes:
            for step in route['steps']:
                rid=step['reaction_id']
                db.execute('INSERT OR IGNORE INTO reactions VALUES(?,?,?,?,?,?)',(rid,step['equation'],step.get('ec',''),step.get('source',route['source']),step.get('source_url'),encode(step)))
                for side in ('substrates','products'):
                    for c in step.get(side,[]):
                        old=db.execute('SELECT inchi_key FROM compounds WHERE id=?',(c['id'],)).fetchone()
                        if old and old[0] and c.get('inchi_key') and old[0]!=c['inchi_key']:raise AppError('SOURCE_IDENTITY_CONFLICT','来源化合物结构身份发生冲突，已停止导入该路线',409)
                        db.execute('INSERT OR IGNORE INTO compounds(id,name,formula,smiles,inchi_key,source_url,payload_json) VALUES(?,?,?,?,?,?,?)',(c['id'],c['name'],c.get('formula'),c.get('smiles'),c.get('inchi_key'),c.get('source_url'),encode(c)))
                        if c.get('stoichiometry') is not None:
                            db.execute('INSERT OR IGNORE INTO reaction_participants VALUES(?,?,?,?,?)',(rid,c['id'],'substrate' if side=='substrates' else 'product',c['stoichiometry'],0))
                for p in step.get('reference_proteins',[]):
                    old=db.execute('SELECT id,sequence FROM enzymes WHERE accession=?',(p['accession'],)).fetchone()
                    if old and old['sequence']!=p['sequence']:continue # Preserve versioned existing sequences.
                    identifier=old['id'] if old else p['id']
                    db.execute('INSERT OR IGNORE INTO enzymes VALUES(?,?,?,?,?,?,?)',(identifier,p['accession'],p['name'],p['organism'],p['sequence'],p.get('source_url'),encode(p)))
                    db.execute('INSERT OR IGNORE INTO reaction_enzyme_candidates VALUES(?,?,?,?)',(rid,identifier,'PMN normalized explicit reaction/activity/protein link',__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()))
        db.commit()


def pmn_enzyme_links(reaction_id):
    """Resolve only explicit same-PGDB reaction -> activity -> protein links.

    EC matching is a useful broader search but is not a source-specific enzyme
    assignment. Imported PMN records retain the original relationship slots, so
    these exact links are preferred without loading all 583 databases into RAM.
    """
    if not reaction_id.startswith('biocyc:'):
        return [], []
    cached=one('SELECT payload_json FROM reactions WHERE id=?',(reaction_id,))
    payload=json.loads(cached['payload_json']) if cached else {}
    if payload.get('provenance',{}).get('storage')=='private_oss_normalized':
        proteins=all_rows('SELECT e.* FROM enzymes e JOIN reaction_enzyme_candidates r ON r.enzyme_id=e.id WHERE r.reaction_id=? LIMIT 15',(reaction_id,))
        return [{k:p[k] for k in ('id','accession','name','organism','sequence','source_url')}|{'selection_basis':'PMN normalized explicit protein link','source_reaction_id':reaction_id} for p in proteins],payload.get('reference_accessions',[])[:8]
    if not one("SELECT 1 AS present FROM sqlite_master WHERE type='table' AND name='biocyc_source_records'"):
        return [], []
    _, source_db, accession = reaction_id.split(':', 2)
    def source_record(kind, identifier):
        row = one('SELECT payload_json FROM biocyc_source_records WHERE source_db=? AND kind=? AND accession=?',
                  (source_db, kind, identifier))
        return json.loads(row['payload_json']).get('record', {}) if row else {}
    def slots(record, field):
        return [item['value'] for item in record.get(field, []) if isinstance(item, dict) and isinstance(item.get('value'), str)]
    reaction = source_record('reactions', accession)
    proteins = []
    for activity_id in slots(reaction, 'ENZYMATIC-REACTION')[:32]:
        proteins.extend(slots(source_record('enzrxns', activity_id), 'ENZYME'))
    exact = []
    accessions = []
    for protein_id in list(dict.fromkeys(proteins))[:32]:
        protein = source_record('proteins', protein_id)
        local = one('SELECT * FROM enzymes WHERE id=?', ('biocyc:' + source_db + ':' + protein_id,))
        if local and local.get('sequence'):
            exact.append({key: local[key] for key in ('id', 'accession', 'name', 'organism', 'sequence', 'source_url')} |
                         {'selection_basis': 'PMN explicit reaction/activity/protein link', 'source_reaction_id': reaction_id})
        for raw in slots(protein, 'DBLINKS'):
            match = re.match(r'\(\s*\|?(UNIPROT|SWISS-PROT|SWISSPROT|TREMBL)\|?\s+"?([A-Z0-9]+)', raw, re.I)
            if match:
                acc = match[2].upper()
                if re.fullmatch(r'(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})', acc):
                    accessions.append(acc)
    return exact[:15], list(dict.fromkeys(accessions))[:8]

def save_uniprot_enzyme(entry, ecs, basis, reaction_id):
    acc = entry['primaryAccession']
    desc = entry.get('proteinDescription', {})
    name = desc.get('recommendedName', {}).get('fullName', {}).get('value')
    if not name:
        alternatives = desc.get('submissionNames') or desc.get('alternativeNames') or []
        name = alternatives[0].get('fullName', {}).get('value', acc) if alternatives else acc
    value = {'id': 'uniprot_' + acc, 'accession': acc, 'name': name,
             'organism': entry.get('organism', {}).get('scientificName', ''),
             'sequence': entry.get('sequence', {}).get('value', ''),
             'source_url': 'https://www.uniprot.org/uniprotkb/' + acc,
             'selection_basis': basis, 'source_reaction_id': reaction_id}
    if not value['sequence']:
        return None
    # Upsert the same protein identity, never REPLACE a row referenced by structures.
    with closing(get_db()) as db:
        db.execute('''INSERT INTO enzymes VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET name=excluded.name,organism=excluded.organism,
            sequence=excluded.sequence,source_url=excluded.source_url,payload_json=excluded.payload_json''',
            (value['id'], acc, name, value['organism'], value['sequence'], value['source_url'],
             encode({'entry': entry, 'matched_ec': ecs, 'selection_basis': basis})))
        db.commit()
    return value

async def enzymes_for(reaction_id):
    reaction=one('SELECT * FROM reactions WHERE id=?',(reaction_id,))
    if not reaction:raise AppError('REACTION_NOT_FOUND','未找到反应',404)
    ecs=re.findall(r'\d+\.\d+\.\d+\.\d+',reaction.get('ec') or '')
    output, linked_accessions = pmn_enzyme_links(reaction_id)
    for acc in linked_accessions:
        try:
            entry = await fetch_json('https://rest.uniprot.org/uniprotkb/' + acc + '.json')
        except AppError:
            continue
        value = save_uniprot_enzyme(entry, ecs, 'PMN explicit protein/UniProt cross-reference', reaction_id)
        if value and all(value['id'] != previous['id'] for previous in output):
            output.append(value)
    if output or not ecs:
        return output[:15]
    query='('+' OR '.join('ec:'+ec for ec in ecs[:4])+') AND taxonomy_id:33090'
    raw=await fetch_json('https://rest.uniprot.org/uniprotkb/search?'+urlencode({'query':query,'format':'json','size':15}))
    for entry in raw.get('results',[]):
        value = save_uniprot_enzyme(entry, ecs, 'plant taxonomy + reaction EC candidate', reaction_id)
        if value:
            output.append(value)
    return output

async def evidence_search(query):
    if not query.strip() or len(query)>500:raise AppError('QUERY_INVALID','请输入文献检索词',422)
    data=await fetch_json('https://www.ebi.ac.uk/europepmc/webservices/rest/search?'+urlencode({'query':query,'format':'json','resultType':'core','pageSize':15}))
    result=[]
    with closing(get_db()) as db:
        for article in data.get('resultList',{}).get('result',[]):
            identifier='epmc_'+article.get('source','MED')+'_'+article['id']
            abstract=re.sub(r'<[^>]*>',' ',article.get('abstractText',''))[:30000]
            value={'id':identifier,'title':article.get('title',''),'year':int(article.get('pubYear') or 0),'abstract':abstract,'source_url':'https://europepmc.org/article/'+article.get('source','MED')+'/'+article['id'],'doi':article.get('doi')}
            db.execute('INSERT OR REPLACE INTO evidence VALUES(?,?,?,?,?,?,?,?)',(identifier,value['title'],value['year'],abstract,value['source_url'],value['doi'],article.get('license'),encode(article)))
            db.execute('DELETE FROM evidence_fts WHERE id=?',(identifier,))
            db.execute('INSERT INTO evidence_fts VALUES(?,?,?)',(identifier,value['title'],abstract))
            result.append(value)
        db.commit()
    return result
