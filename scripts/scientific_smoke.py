"""One real public-data smoke case in an isolated DB, never production user records."""
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import sys
import time
import tempfile

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'apps/api'))
sys.path.insert(0,str(root/'scripts'))
from ringavity import settings
from ringavity.db import init_db,get_db,now,uid
from ringavity import science,structures
from merge_domain_data import merge

async def main():
    initial_root=settings.DATA_ROOT
    output=Path(os.environ.get('SMOKE_REPORT','./reports/SCIENTIFIC_SMOKE_REPORT.json'))
    report={'scope':'isolated real public API and coordinate test, no university identity or FC call','steps':[]}
    started=time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix='science-smoke-',dir=initial_root/'tmp') as temporary:
            settings.DATA_ROOT=Path(temporary);settings.DATABASE_PATH=settings.DATA_ROOT/'db/main.sqlite';init_db()
            merge(root/'data/import-ready/kegg-domain.sqlite',settings.DATABASE_PATH)
            owner='isolated_smoke_owner';study_id=uid()
            with closing(get_db()) as db:
                db.execute('INSERT INTO users VALUES(?,?,?,?,?)',(owner,'ISOLATED_SMOKE','Synthetic smoke identity',now(),now()));db.commit()
            compounds=await science.search_compounds('benzyl alcohol')
            assert compounds and compounds[0]['id']=='pubchem:244'
            report['steps'].append({'step':'compound','state':'passed','id':compounds[0]['id'],'formula':compounds[0]['formula'],'has_smiles':bool(compounds[0]['smiles'])})
            with closing(get_db()) as db:
                db.execute('INSERT INTO studies VALUES(?,?,?,?,?,?,?)',(study_id,owner,'Benzyl alcohol',compounds[0]['id'],'{}',now(),now()));db.commit()
            routes=await asyncio.wait_for(science.find_pathways({'id':study_id,'target_compound_id':compounds[0]['id']}),timeout=180)
            report['steps'].append({'step':'reaction_path','state':'passed' if routes['routes'] else 'unavailable','routes':len(routes['routes']),'reaction_ids':[s['reaction_id'] for r in routes['routes'] for s in r['steps']]})
            if routes['routes']:
                reaction=next((s for r in routes['routes'] for s in r['steps'] if s.get('ec')),None)
                enzymes=await science.enzymes_for(reaction['reaction_id']) if reaction else []
                report['steps'].append({'step':'plant_enzyme_candidates','state':'passed' if enzymes else 'unavailable','count':len(enzymes),'accessions':[e['accession'] for e in enzymes[:3]]})
                for enzyme in enzymes[:3]:
                    choices=await structures.candidates(owner,enzyme['id'])
                    if not choices:continue
                    candidate=choices[0]
                    loaded=await structures.fetch_structure(owner,enzyme['id'],candidate['provider'],candidate['accession'])
                    report['steps'].append({'step':'real_coordinates','state':'passed','protein':enzyme['accession'],'provider':loaded['provider'],'model':loaded['accession'],'chain_ids':[c['id'] for c in loaded['chains']],'mapped_residues':sum(len(v) for v in loaded['residue_mapping'].values()),'scope':loaded['use_scope']})
                    break
    except Exception as exc:
        # Error class/code only, not private paths, credentials or signed URLs.
        report['error']={'type':type(exc).__name__,'code':getattr(exc,'code',None)}
    finally:
        settings.DATA_ROOT=initial_root
        report['elapsed_seconds']=round(time.monotonic()-started,2)
        output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,indent=2))
        print(json.dumps(report,indent=2),flush=True)
    if report.get('error'):raise SystemExit(1)

if __name__=='__main__':asyncio.run(main())
