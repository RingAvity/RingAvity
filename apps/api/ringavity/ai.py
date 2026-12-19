"""Compatibility facade: candidate design uses the persisted Study context."""
from .db import one
from .errors import AppError
from .design import propose_candidates

async def suggest_variants(owner_id, enzyme_id, language='zh', study_id=None):
    if study_id is None:
        selected = one('''SELECT s.id FROM studies s JOIN study_contexts c ON c.study_id=s.id
            WHERE s.owner_id=? AND json_extract(c.payload_json,'$.enzyme_id')=?
            ORDER BY s.updated_at DESC LIMIT 1''', (owner_id, enzyme_id))
        if not selected:
            raise AppError('STUDY_REQUIRED', '请在研究项目中选择反应和酶后生成候选', 422)
        study_id = selected['id']
    result = await propose_candidates(owner_id, study_id, language=language)
    return {**result, 'suggestions': result['candidates']}
