"""Fixed six-skill registry: local files selected by intent and Study stage."""
from pathlib import Path
import os

ROOT = Path(__file__).resolve().parents[4] / 'backend/agent'
SKILLS = {
 'pathway-research': {'folder': 'pathway_research', 'tools': ['search_compounds','get_biosynthesis_routes','get_route_detail','get_terminal_reaction'], 'words': ['路径','合成','产物','pathway','route','synthesis']},
 'enzyme-investigation': {'folder': 'enzyme_investigation', 'tools': ['search_reaction_enzymes','get_protein_sequence','get_protein_structure','get_active_site_evidence','get_structure_predictions','prepare_structure_prediction'], 'words': ['酶','蛋白','结构','残基','预测','enzyme','protein','structure','prediction','boltz']},
 'mutation-design': {'folder': 'mutation_design', 'tools': ['get_active_site_evidence','analyze_mutation_sites','propose_mutation_candidates','validate_mutation','create_variant','get_structure_predictions','prepare_structure_prediction'], 'words': ['突变','变体','改造','位点','mutation','variant','design']},
 'docking-research': {'folder': 'docking_research', 'tools': ['prepare_docking_plan','submit_docking_job','get_docking_status','get_docking_results','compare_docking_results'], 'words': ['对接','打分','评分','pose','docking','score']},
 'literature-evidence': {'folder': 'literature_evidence', 'tools': ['search_literature','get_active_site_evidence'], 'words': ['文献','证据','论文','原文','图号','配图','引文','literature','paper','evidence','figure','citation']},
 'study-synthesis': {'folder': 'study_synthesis', 'tools': ['get_study_context','get_research_records','save_research_note','generate_study_report'], 'words': ['总结','汇总','报告','记录','report','summar','record']},
}

# Workspace actions do not submit paid computation. They stay available when an
# existing conversation changes its target; its audit session remains the origin.
WORKSPACE_TOOLS = {'create_research_study', 'update_research_selection',
    'search_proteins', 'import_protein_attachment', 'fetch_protein_structure',
    'get_docking_readiness', 'propose_docking_box'}

SKILLS['pathway-research']['tools'] += ['create_research_study', 'update_research_selection']
SKILLS['enzyme-investigation']['tools'] += ['search_proteins', 'import_protein_attachment',
    'fetch_protein_structure', 'update_research_selection']
SKILLS['docking-research']['tools'] += ['get_docking_readiness', 'propose_docking_box']

def select_skills(message, context):
    text = message.casefold()
    selected = [name for name, spec in SKILLS.items() if any(word in text for word in spec['words'])]
    if not selected:
        selected = ['mutation-design' if context.get('selected_residues') else 'enzyme-investigation' if context.get('enzyme_id') else 'pathway-research']
    # Synthesis/context is always available; load only the relevant workflow text.
    return list(dict.fromkeys(selected))[:4]

def load_skill(name):
    if name not in SKILLS:
        raise ValueError('Unknown registered skill')
    root = Path(os.environ.get('RINGAGENT_INSTRUCTIONS_ROOT', str(ROOT))).resolve()
    path = root / 'skills' / SKILLS[name]['folder'] / 'SKILL.md'
    if path.is_symlink() or not path.resolve().is_relative_to(root) or path.stat().st_size > 20000:
        raise ValueError('Invalid registered instruction file')
    return path.read_text(encoding='utf-8')

def system_prompt():
    root = Path(os.environ.get('RINGAGENT_INSTRUCTIONS_ROOT', str(ROOT))).resolve()
    path = root / 'prompts/ringagent_system.md'
    if path.is_symlink() or not path.resolve().is_relative_to(root) or path.stat().st_size > 30000:
        raise ValueError('Invalid system instruction file')
    return path.read_text(encoding='utf-8')
