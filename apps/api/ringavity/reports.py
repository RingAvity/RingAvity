"""Deterministic research synthesis from verified Study objects and artifacts."""
import hashlib,json
from . import context,queue,boltz_prediction
from .db import one,all_rows

def compare_results(owner_id,study_id):
    ctx=context.get_context(owner_id,study_id);results=[]
    for job in ctx['jobs']:
        if job['status']!='succeeded':continue
        payload=json.loads(one('SELECT payload_json FROM jobs WHERE id=? AND owner_id=?',(job['id'],owner_id))['payload_json'])
        # Only compare scores within the same prepared protocol / ligand group.
        scientific_input=payload.get('task') or payload.get('request') or payload
        protocol=scientific_input.get('protocol',{})
        group=hashlib.sha256(json.dumps({'protocol':protocol,'ligand':scientific_input.get('ligand',{}).get('compound_id')},sort_keys=True).encode()).hexdigest()[:16]
        for pose in queue.get_poses(owner_id,job['id']):results.append({'job_id':job['id'],'comparison_group':group,**pose})
    return {'study_id':study_id,'poses':results,'status':'ready' if results else 'awaiting_results','score_units':{'vina_affinity_kcal_mol':'kcal/mol','cnn_score':'model score','cnn_affinity':'model affinity'},'comparison_basis':'identical preparation, ligand, box and scoring protocol'}

def study_report(owner_id,study_id):
    ctx=context.get_context(owner_id,study_id)
    notes=all_rows('SELECT content,created_at FROM study_notes WHERE study_id=? AND owner_id=? ORDER BY created_at',(study_id,owner_id))
    return {'study_id':study_id,'revision':ctx['revision'],'target':ctx['target_compound'],'organism':ctx['plant_organism'],'route_id':ctx['selected_route_id'],
            'reaction_id':ctx['terminal_reaction_id'],'enzyme':ctx['enzyme'],'structure':ctx['structure'],'variants':ctx['variants'],
            'jobs':ctx['jobs'],'structure_predictions':boltz_prediction.listing(owner_id,study_id),
            'comparison':compare_results(owner_id,study_id),'notes':notes,'history':ctx['history']}
