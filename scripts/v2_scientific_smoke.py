"""Real scientific sources + SDK test in a private disposable DB; no GPU call."""
import asyncio
from contextlib import closing
import json,os,sys,tempfile,time
from pathlib import Path
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'apps/api'));sys.path.insert(0,str(root/'scripts'))
from ringavity import settings,science,structures,context,design
from ringavity.db import init_db,get_db,now,uid
from ringavity.agent import store,ring_agent
from merge_domain_data import merge

async def run():
 original=settings.DATA_ROOT;old_db=settings.DATABASE_PATH
 report={'scope':'isolated real scientific sources and OpenAI SDK; no production user records or GPU invocation','steps':[]}
 begin=time.monotonic()
 try:
  with tempfile.TemporaryDirectory(prefix='v2-science-',dir=original/'tmp') as directory:
   settings.DATA_ROOT=Path(directory);settings.DATABASE_PATH=settings.DATA_ROOT/'db/main.sqlite';init_db();design.ensure_schema();store.ensure_schema()
   merge(root/'data/import-ready/kegg-domain.sqlite',settings.DATABASE_PATH)
   owner='isolated_v2_smoke';study=uid()
   with closing(get_db()) as db:db.execute('INSERT INTO users VALUES(?,?,?,?,?)',(owner,'ISOLATED_SCIENTIFIC_TEST','Isolated test',now(),now()));db.commit()
   targets=await science.search_compounds('benzyl alcohol');target=targets[0];assert target['id']=='pubchem:244'
   with closing(get_db()) as db:db.execute('INSERT INTO studies VALUES(?,?,?,?,?,?,?)',(study,owner,target['name'],target['id'],'{}',now(),now()));db.commit()
   found=await science.find_pathways({'id':study,'target_compound_id':target['id']})
   route=next(r for r in found['routes'] if any(s.get('ec') for s in r['steps']));step=next(s for s in route['steps'] if s.get('ec'))
   proteins=await science.enzymes_for(step['reaction_id'])
   with closing(get_db()) as db:
    for p in proteins:db.execute('INSERT OR REPLACE INTO reaction_enzyme_candidates VALUES(?,?,?,?)',(step['reaction_id'],p['id'],p.get('selection_basis','candidate'),now()))
    db.commit()
   loaded=None
   for protein in proteins[:3]:
    choices=await structures.candidates(owner,protein['id'])
    if choices:
     loaded=await structures.fetch_structure(owner,protein['id'],choices[0]['provider'],choices[0]['accession']);break
   assert loaded,'No real structure found'
   state=context.update_context(owner,study,{'selected_route_id':route['id'],'terminal_reaction_id':step['reaction_id'],'enzyme_id':protein['id'],'structure_id':loaded['id']},0)
   assert context.get_context(owner,study)['structure_id']==loaded['id']
   report['steps'].append({'step':'A_real_sources_to_context','status':'passed','target':target['id'],'reaction':step['reaction_id'],'enzyme':protein['accession'],'structure':loaded['accession'],'mapped_residues':sum(len(x) for x in loaded['residue_mapping'].values())})
   dc=await design.get_design_context(owner,study)
   if not dc['hotspots']:
    chain=next(iter(loaded['residue_mapping']));available=loaded['residue_mapping'][chain]
    positions=[m['position_uniprot'] for m in available if m['position_uniprot'] not in dc['protected_positions']][:5]
    state=context.update_context(owner,study,{'selected_residues':[{'chain':chain,'position':p} for p in positions]},state['revision'])
    report['site_selection']='Explicit mapped site selection for engineering smoke; not a biological hotspot claim'
   proposed=await design.propose_candidates(owner,study,'binding_pose')
   assert proposed['candidates']
   report['steps'].append({'step':'B_real_OpenAI_candidates','status':proposed['status'],'model':proposed['model'],'count':len(proposed['candidates']),'candidates':[{'name':c['name'],'position':c['position_uniprot'],'evidence_ids':c['evidence_ids'],'rationale':c['rationale']} for c in proposed['candidates']],'usage':proposed.get('usage')})
   accepted=design.accept_candidate(owner,study,proposed['candidates'][0]['id'])
   assert accepted['variant']['id'] in context.get_context(owner,study)['variant_ids']
   report['steps'].append({'step':'F_persist_and_reopen','status':'passed','revision':accepted['context']['revision'],'saved_variant':accepted['variant']['name']})
   rec,execution,task=await ring_agent.begin(owner,study,'先调用get_study_context读取研究上下文，然后用一句中文说明目标产物和当前酶，不要做其他查询','中文')
   await asyncio.wait_for(task,timeout=190)
   status=store.status(owner,study,rec['run_id']);history=store.history(owner,study,rec['session_id'])
   report['steps'].append({'step':'D_SDK_real_tool_call','status':status['status'],'tool_names':[x['name'] for x in history['cards']],'usage':json.loads(status['usage_json'])})
   diagnostic=settings.DATA_ROOT/'agent-diagnostics'/(rec['run_id']+'.json')
   if diagnostic.exists():report['sdk_error']=json.loads(diagnostic.read_text())
   assert status['status']=='completed' and history['cards']
   report['FC']='not_called; direct-return transport handled in another chat'
 except Exception as exc:
  report['error']={'type':type(exc).__name__,'code':getattr(exc,'code',None)}
 finally:
  settings.DATA_ROOT=original;settings.DATABASE_PATH=old_db;report['elapsed_seconds']=round(time.monotonic()-begin,2)
  output=Path(os.environ.get('V2_SMOKE_REPORT',str(original.parent/'reports/V2_SCIENTIFIC_SMOKE.json')));output.write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)
 return 1 if report.get('error') else 0
if __name__=='__main__':raise SystemExit(asyncio.run(run()))
