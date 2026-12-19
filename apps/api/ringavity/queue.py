"""Persistent, owner-scoped FIFO and verified result collection.

The scheduler never performs scientific computation. A configured provider must
implement the asynchronous FC/OSS boundary. Disabled is the production default.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime
import hashlib
import json
import mimetypes
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
from typing import Protocol

from jsonschema import Draft202012Validator, FormatChecker

from . import settings
from .db import encode, get_db, now, uid

ACTIVE = ('preparing', 'submitted', 'running', 'collecting', 'reconciling', 'cancel_requested')
TERMINAL = ('succeeded', 'failed', 'cancelled')
MAX_ARTIFACTS = 512
MAX_ARTIFACT_BYTES = 100_000_000
MAX_RESULT_BYTES = 500_000_000
RESULT_FORMATS=frozenset(('pdb','cif','pdbqt','sdf','mol2','json','jsonl','log','txt','csv'))
CONTRACTS = Path(__file__).resolve().parents[3] / 'packages/contracts'
JOB_SCHEMA = json.loads((CONTRACTS / 'docking_job.schema.json').read_text(encoding='utf-8'))
RESULT_SCHEMA = json.loads((CONTRACTS / 'docking_result.schema.json').read_text(encoding='utf-8'))
PROTOCOL_VALIDATOR = Draft202012Validator(JOB_SCHEMA['properties']['protocol'])
JOB_VALIDATOR = Draft202012Validator(JOB_SCHEMA, format_checker=FormatChecker())
RESULT_VALIDATOR = Draft202012Validator(RESULT_SCHEMA, format_checker=FormatChecker())
DEFAULT_PROTOCOL = {
    'name': 'rigid_receptor_docking_v1', 'engine': 'gnina', 'seed': 42,
    'exhaustiveness': 8, 'max_poses': 9, 'box_center_A': [0.0, 0.0, 0.0],
    'box_size_A': [20.0, 20.0, 20.0], 'ph': 7.4, 'gnina_cnn_mode': 'rescore',
    'timeout_seconds': 3300, 'preparation_version': 'pending_worker_validation',
}


class QueueError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


class SubmissionRejected(Exception):
    """Provider has definitive evidence that FC did not accept this invocation."""


class Provider(Protocol):
    ready: bool

    def submit(self, task: dict) -> None:
        """Upload validated inputs, Async-invoke using task's deterministic ID.

        Return after FC acceptance, never after a background local computation.
        A timeout is ambiguous and must NOT raise SubmissionRejected.
        """

    def inspect(self, task: dict, fc_task_id: str) -> str:
        """Return submitted/running/succeeded/failed/cancelled/unknown/not_found.

        Terminal statuses must describe the whole cloud invocation, not one pose.
        """

    def cancel(self, task: dict, fc_task_id: str) -> None:
        """Request cloud cancellation; this call alone is not proof of stopping."""

    def sealed_result(self, task: dict) -> dict | None:
        """Read only output_prefix/result.sealed.json; bounded to 2 MB."""

    def download(self, task: dict, object_key: str, destination: Path, max_bytes: int) -> None:
        """Stream a single bounded OSS object to destination, not via user URLs."""


class DisabledProvider:
    ready = False

    def submit(self, task):
        raise SubmissionRejected('FC_NOT_CONFIGURED')

    def inspect(self, task, fc_task_id):
        return 'unknown'

    def cancel(self, task, fc_task_id):
        raise QueueError('FC_NOT_CONFIGURED', 'Compute connection is not configured.', 503)

    def sealed_result(self, task):
        return None

    def download(self, task, object_key, destination, max_bytes):
        raise QueueError('FC_NOT_CONFIGURED', 'Compute connection is not configured.', 503)


def provider_ready() -> bool:
    """An explicit flag AND an installed adapter are required, never client input."""
    return bool(settings.FC_ENABLED and os.environ.get('RINGAVITY_FC_PROVIDER'))


def load_provider() -> Provider:
    """Load only a server-configured adapter. No cloud resources are created here."""
    if not provider_ready():
        return DisabledProvider()
    import importlib
    value = os.environ['RINGAVITY_FC_PROVIDER']
    if not re.fullmatch(r'ringavity\.[a-z_]+:[a-z_]+', value):
        raise QueueError('PROVIDER_CONFIG_INVALID', 'Compute adapter configuration is invalid.', 503)
    module_name, factory_name = value.split(':', 1)
    provider = getattr(importlib.import_module(module_name), factory_name)()
    return provider


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _event(db, job_id, attempt_id, phase, message):
    # Only fixed application messages enter public events; never provider errors.
    db.execute('INSERT INTO job_events(job_id,attempt_id,phase,message,created_at) VALUES(?,?,?,?,?)',
               (job_id, attempt_id, phase, message, now()))


def _owned(db, owner_id, job_id):
    row = db.execute('SELECT * FROM jobs WHERE id=? AND owner_id=?', (job_id, owner_id)).fetchone()
    if not row:
        raise QueueError('JOB_NOT_FOUND', 'Research task not found.', 404)
    return row


def _task(job_id: str, attempt_id: str, study_id: str, draft: dict) -> dict | None:
    """Build cloud input from server-resolved receptor/ligand file records.

    Drafts are allowed without FC, but incomplete inputs can never enter queued.
    The API must resolve the receptor/ligand records with owner checks first.
    """
    direct = draft.get('transport') == 'direct'
    if not all(draft.get(k) for k in (('receptors', 'ligand') if direct else ('receptors', 'ligand', 'storage'))):
        return None
    if direct:
        base = json.loads(encode({'schema_version':'direct-1.0','job_id':job_id,'attempt_id':attempt_id,
            'study_id':study_id,'protocol':draft['protocol'],'receptors':draft['receptors'],'ligand':draft['ligand']}))
        for item in [*base['receptors'],base['ligand']]:
            file=item['file'];file.pop('object_key',None)
            file['path']='inputs/'+file['artifact_id']+'.'+file['format']
            if item.get('provider')=='boltz':item['provider']='independent_model'
        base['input_sha256']=hashlib.sha256(json.dumps(base,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
        if not valid_task(base):raise QueueError('TASK_INPUT_INVALID','Check receptor, ligand and protocol inputs.',422)
        return base
    base = {
        'schema_version': '1.0', 'job_id': job_id, 'attempt_id': attempt_id,
        'study_id': study_id, 'protocol': draft['protocol'],
        'receptors': draft['receptors'], 'ligand': draft['ligand'],
        'storage': {
            'bucket': draft['storage']['bucket'],
            'input_prefix': f'ringavity/jobs/{job_id}/{attempt_id}/input/',
            'output_prefix': f'ringavity/jobs/{job_id}/{attempt_id}/output/',
        },
    }
    # Input digest definition: canonical task JSON excluding input_sha256.
    # File keys are remapped into this attempt before hashing.
    base = json.loads(encode(base))
    for item in [*base['receptors'], base['ligand']]:
        file = item['file']
        file['object_key'] = base['storage']['input_prefix'] + file['artifact_id'] + '.' + file['format']
    base['input_sha256'] = _digest(base)
    if not JOB_VALIDATOR.is_valid(base):
        raise QueueError('TASK_INPUT_INVALID', 'Complete valid receptor, ligand and protocol inputs first.', 422)
    return base


def valid_task(task):
    """Validate the new transport against the same scientific contract as v1."""
    if task.get('schema_version')!='direct-1.0':return JOB_VALIDATOR.is_valid(task)
    legacy=json.loads(encode(task));legacy['schema_version']='1.0'
    legacy['storage']={'bucket':'direct-local','input_prefix':f"ringavity/jobs/{task['job_id']}/{task['attempt_id']}/input/",'output_prefix':output_prefix(task)}
    for item in [*legacy.get('receptors',[]),legacy.get('ligand',{})]:
        file=item.get('file',{});path=file.pop('path',None)
        if path!=f"inputs/{file.get('artifact_id')}.{file.get('format')}":return False
        file['object_key']=path
    return JOB_VALIDATOR.is_valid(legacy)


def output_prefix(task):
    return f"ringavity/jobs/{task['job_id']}/{task['attempt_id']}/output/" if task.get('schema_version')=='direct-1.0' else task['storage']['output_prefix']


def create_job(owner_id: str, study_id: str, payload: dict, idempotency_key: str) -> dict:
    """Persist a private task; repeated same owner/key+payload returns the same task."""
    if not isinstance(idempotency_key, str) or not 8 <= len(idempotency_key) <= 160:
        raise QueueError('IDEMPOTENCY_KEY_REQUIRED', 'Provide an 8–160 character Idempotency-Key.', 422)
    if not isinstance(payload, dict):
        raise QueueError('TASK_INPUT_INVALID', 'Task input must be an object.', 422)
    draft = json.loads(encode(payload))
    draft['protocol'] = {**DEFAULT_PROTOCOL, **draft.get('protocol', {})}
    if not PROTOCOL_VALIDATOR.is_valid(draft['protocol']):
        raise QueueError('PROTOCOL_INVALID', 'Check search box and docking parameter limits.', 422)
    if len(draft.get('receptors', draft.get('receptor_ids', []))) > 4:
        raise QueueError('RECEPTOR_LIMIT', 'Select at most one wild type and three variants.', 422)
    request_hash = _digest({'study_id': study_id, 'payload': draft})
    private_key = hashlib.sha256((owner_id + '\0' + idempotency_key).encode()).hexdigest()
    with closing(get_db()) as db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('SELECT 1 FROM studies WHERE id=? AND owner_id=?', (study_id, owner_id)).fetchone():
            raise QueueError('STUDY_NOT_FOUND', 'Research not found.', 404)
        existing = db.execute('SELECT * FROM jobs WHERE idempotency_key=? AND owner_id=?', (private_key, owner_id)).fetchone()
        if existing:
            stored = json.loads(existing['payload_json'])
            if stored['request_sha256'] != request_hash:
                raise QueueError('IDEMPOTENCY_CONFLICT', 'This request key already belongs to different inputs.', 409)
            job_id = existing['id']
        else:
            job_id, attempt_id = uid(), uid()
            task = _task(job_id, attempt_id, study_id, draft)
            enabled = provider_ready()
            state = 'queued' if task and enabled else 'awaiting_input'
            reason = None if state == 'queued' else ('FC_NOT_CONFIGURED' if not enabled else 'AWAITING_INPUT')
            input_hash = task['input_sha256'] if task else request_hash
            task_id = 'rg-' + job_id + '-' + attempt_id
            stamp = now()
            db.execute('''INSERT INTO jobs(id,owner_id,study_id,status,idempotency_key,input_sha256,payload_json,
                current_attempt_id,fc_task_id,error_code,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
                       (job_id, owner_id, study_id, state, private_key, input_hash,
                        encode({'request': draft, 'request_sha256': request_hash, 'task': task}),
                        attempt_id, task_id, reason, stamp, stamp))
            db.execute('''INSERT INTO job_attempts(id,job_id,ordinal,fc_task_id,state,input_sha256)
                          VALUES(?,?,?,?,?,?)''', (attempt_id, job_id, 1, task_id, state, input_hash))
            _event(db, job_id, attempt_id, state, 'Task queued.' if state == 'queued' else 'Task saved; complete compute setup and inputs.')
        db.commit()
    return get_job(owner_id, job_id)


def create_selectivity_jobs(owner_id: str, study_id: str, primary_payload: dict, counter_payloads: list[dict], batch_key: str) -> dict:
    """Create linked same-box docking jobs for primary substrate + comparative counter ligands.

    Each task preserves the strict single-ligand FC wire schema while sharing the exact
    receptor/box/protocol configuration and a deterministic selectivity_batch_id.
    """
    if not isinstance(batch_key, str) or not 8 <= len(batch_key) <= 120:
        raise QueueError('IDEMPOTENCY_KEY_REQUIRED', 'Provide an 8–120 character selectivity batch key.', 422)
    if not isinstance(counter_payloads, list) or len(counter_payloads) > 5:
        raise QueueError('COUNTER_LIGAND_INVALID', 'At most 5 comparative counter ligands are supported per batch.', 422)
    batch_id = 'sel_' + hashlib.sha256((owner_id + '\0' + study_id + '\0' + batch_key).encode()).hexdigest()[:24]
    primary_draft = {**primary_payload, 'selectivity_batch_id': batch_id, 'selectivity_role': 'primary_substrate'}
    primary_job = create_job(owner_id, study_id, primary_draft, batch_key + ':primary')
    counter_jobs = []
    for idx, c_payload in enumerate(counter_payloads):
        c_draft = {**c_payload, 'protocol': primary_payload.get('protocol', DEFAULT_PROTOCOL),
                   'receptors': primary_payload.get('receptors', c_payload.get('receptors')),
                   'receptor_ids': primary_payload.get('receptor_ids', c_payload.get('receptor_ids')),
                   'selectivity_batch_id': batch_id, 'selectivity_role': c_payload.get('selectivity_role', 'counter_substrate')}
        if c_draft.get('receptors') is None:
            c_draft.pop('receptors', None)
        if c_draft.get('receptor_ids') is None:
            c_draft.pop('receptor_ids', None)
        counter_jobs.append(create_job(owner_id, study_id, c_draft, f'{batch_key}:counter:{idx+1}'))
    return {'selectivity_batch_id': batch_id, 'primary_job': primary_job, 'counter_jobs': counter_jobs,
            'total_jobs': 1 + len(counter_jobs), 'shared_box': True}



def _clean_progress_text(val):
    if not isinstance(val, str):
        return val
    return ' '.join(val.split())

def _sanitize_progress_dict(obj):
    if not isinstance(obj, dict):
        return obj
    out = dict(obj)
    for k in ('stage_label', 'detail', 'message'):
        if isinstance(out.get(k), str):
            out[k] = _clean_progress_text(out[k])
    return out

def _public(db, row) -> dict:
    result = {k: row[k] for k in ('id', 'study_id', 'status', 'current_attempt_id', 'error_code',
                                  'created_at', 'updated_at', 'started_at', 'finished_at')}
    try:
        req = json.loads(row['payload_json']).get('request') or {}
    except (ValueError, TypeError):
        req = {}
    if req.get('selectivity_batch_id'):
        result['selectivity_batch_id'] = req['selectivity_batch_id']
        result['selectivity_role'] = req.get('selectivity_role', 'primary_substrate')
    if req.get('counter_ligands'):
        result['counter_ligands'] = req['counter_ligands']
    # Global queue count reveals no other user's titles, molecules or identity.
    result['queue_position'] = None
    if row['status'] == 'queued':
        result['queue_position'] = db.execute('''SELECT count(*) FROM jobs WHERE status='queued'
            AND (created_at<? OR (created_at=? AND id<=?))''',
            (row['created_at'], row['created_at'], row['id'])).fetchone()[0]
    event = db.execute('SELECT phase,message FROM job_events WHERE job_id=? ORDER BY id DESC LIMIT 1', (row['id'],)).fetchone()
    result['phase'] = event['phase'] if event else row['status']
    result['message'] = event['message'] if event else ''
    try:
        prog = json.loads(row['progress_json']) if 'progress_json' in row.keys() and row['progress_json'] else {}
    except (ValueError, TypeError):
        prog = {}
    result['progress'] = prog or None
    result['elapsed_seconds'] = None
    if row['started_at']:
        end = datetime.fromisoformat(row['finished_at'] or now())
        result['elapsed_seconds'] = max(0, round((end - datetime.fromisoformat(row['started_at'])).total_seconds(), 1))
    return result


def record_job_progress(raw_body: bytes, signature: str) -> dict:
    """Verify HMAC-SHA256 progress callback from FC worker and persist latest stage/metrics."""
    import hmac
    if not raw_body or len(raw_body) > 16_384 or not signature or not re.fullmatch(r'[a-f0-9]{64}', signature):
        raise QueueError('PROGRESS_AUTH_REQUIRED', 'Invalid progress signature.', 401)
    try:
        body = json.loads(raw_body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise QueueError('PROGRESS_INVALID', 'Invalid progress JSON.', 422) from None
    job_id = str(body.get('job_id') or '')
    job_kind = str(body.get('job_kind') or 'docking')
    if not re.fullmatch(r'[A-Za-z0-9_-]{4,80}', job_id):
        raise QueueError('PROGRESS_AUTH_REQUIRED', 'Invalid job identifier.', 401)
    table = 'md_nac_jobs' if job_kind == 'md_nac' else 'jobs'
    with closing(get_db()) as db:
        row = db.execute(f'SELECT id,status,progress_key,progress_json FROM {table} WHERE id=?', (job_id,)).fetchone()
        if not row or not row['progress_key']:
            raise QueueError('PROGRESS_AUTH_REQUIRED', 'Unknown progress channel.', 401)
        expected = hmac.new(row['progress_key'].encode('utf-8'), raw_body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise QueueError('PROGRESS_AUTH_REQUIRED', 'Invalid progress signature.', 401)
        if row['status'] in TERMINAL:
            return {'received': True, 'ignored_terminal': True}
        try:
            prev = json.loads(row['progress_json'] or '{}')
        except (ValueError, TypeError):
            prev = {}
        history = list(prev.get('history') or [])
        stage = str(body.get('stage') or '')[:64]
        stage_label = str(body.get('stage_label') or stage)[:120]
        detail = str(body.get('detail') or '')[:240]
        percent = body.get('percent')
        if percent is not None:
            try:
                percent = round(max(0.0, min(100.0, float(percent))), 1)
            except (ValueError, TypeError):
                percent = None
        stamp = str(body.get('updated_at') or now())[:40]
        if stage and (not history or history[-1].get('stage') != stage):
            history.append({'stage': stage, 'stage_label': stage_label, 'at': stamp})
            history = history[-20:]
        metrics = body.get('metrics') if isinstance(body.get('metrics'), dict) else {}
        clean_metrics = {str(k)[:40]: v for k, v in list(metrics.items())[:12] if isinstance(v, (int, float, str, bool)) or v is None}
        stored = {
            'stage': stage,
            'stage_label': stage_label,
            'percent': percent,
            'step_current': body.get('step_current') if isinstance(body.get('step_current'), int) else None,
            'step_total': body.get('step_total') if isinstance(body.get('step_total'), int) else None,
            'detail': detail,
            'metrics': clean_metrics,
            'updated_at': stamp,
            'history': history,
        }
        db.execute(f'UPDATE {table} SET progress_json=?,updated_at=? WHERE id=?', (encode(stored), now(), job_id))
        db.commit()
    return {'received': True, 'job_id': job_id, 'stage': stage}


def get_job(owner_id: str, job_id: str) -> dict:
    with closing(get_db()) as db:
        return _public(db, _owned(db, owner_id, job_id))


def list_jobs(owner_id: str, limit: int = 100) -> list[dict]:
    with closing(get_db()) as db:
        rows = db.execute('SELECT * FROM jobs WHERE owner_id=? ORDER BY created_at DESC LIMIT ?', (owner_id, max(1, min(limit, 100)))).fetchall()
        return [_public(db, r) for r in rows]


def get_events(owner_id: str, job_id: str, after: int = 0) -> list[dict]:
    with closing(get_db()) as db:
        _owned(db, owner_id, job_id)
        return [dict(r) for r in db.execute('''SELECT id,attempt_id,phase,message,created_at FROM job_events
            WHERE job_id=? AND id>? ORDER BY id LIMIT 100''', (job_id, after)).fetchall()]


def cancel_job(owner_id: str, job_id: str) -> dict:
    with closing(get_db()) as db:
        db.execute('BEGIN IMMEDIATE')
        row = _owned(db, owner_id, job_id)
        if row['status'] not in TERMINAL and row['status'] != 'cancel_requested':
            active = row['status'] in ACTIVE
            state = 'cancel_requested' if active else 'cancelled'
            db.execute('UPDATE jobs SET status=?,updated_at=?,finished_at=? WHERE id=? AND owner_id=?',
                       (state, now(), None if active else now(), job_id, owner_id))
            db.execute('UPDATE job_attempts SET state=?,finished_at=? WHERE id=?',
                       (state, None if active else now(), row['current_attempt_id']))
            _event(db, job_id, row['current_attempt_id'], state,
                   'Cancellation requested; waiting for compute termination.' if active else 'Task cancelled.')
        db.commit()
    return get_job(owner_id, job_id)


def retry_job(owner_id: str, job_id: str) -> dict:
    """Explicit user action; old attempts/artifacts remain independently addressable."""
    with closing(get_db()) as db:
        db.execute('BEGIN IMMEDIATE')
        row = _owned(db, owner_id, job_id)
        if row['status'] not in ('failed', 'cancelled', 'awaiting_input'):
            raise QueueError('TASK_NOT_RETRYABLE', 'Wait for this task to finish before retrying.', 409)
        saved = json.loads(row['payload_json'])
        attempt_id = uid()
        task = _task(job_id, attempt_id, row['study_id'], saved['request'])
        state = 'queued' if task and provider_ready() else 'awaiting_input'
        reason = None if state == 'queued' else ('FC_NOT_CONFIGURED' if not provider_ready() else 'AWAITING_INPUT')
        input_hash = task['input_sha256'] if task else saved['request_sha256']
        ordinal = db.execute('SELECT coalesce(max(ordinal),0)+1 FROM job_attempts WHERE job_id=?', (job_id,)).fetchone()[0]
        task_id = 'rg-' + job_id + '-' + attempt_id
        saved['task'] = task
        db.execute('''UPDATE jobs SET status=?,current_attempt_id=?,fc_task_id=?,input_sha256=?,
            payload_json=?,error_code=?,started_at=NULL,finished_at=NULL,updated_at=? WHERE id=? AND owner_id=?''',
                   (state, attempt_id, task_id, input_hash, encode(saved), reason, now(), job_id, owner_id))
        db.execute('''INSERT INTO job_attempts(id,job_id,ordinal,fc_task_id,state,input_sha256)
                      VALUES(?,?,?,?,?,?)''', (attempt_id, job_id, ordinal, task_id, state, input_hash))
        _event(db, job_id, attempt_id, state, 'New attempt queued.' if state == 'queued' else 'New attempt saved; compute setup is required.')
        db.commit()
    return get_job(owner_id, job_id)


def _set_state(job_id: str, state: str, message: str, error: str | None = None):
    with closing(get_db()) as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if not row or row['status'] in TERMINAL:
            return
        # Cancellation cannot be undone by a late submit/inspect response.
        if row['status'] == 'cancel_requested' and state not in TERMINAL and state != 'collecting':
            return
        if row['status'] == state and row['error_code'] == error:
            return
        finished = now() if state in TERMINAL else None
        db.execute('UPDATE jobs SET status=?,updated_at=?,error_code=?,finished_at=? WHERE id=?',
                   (state, now(), error, finished, job_id))
        db.execute('UPDATE job_attempts SET state=?,finished_at=? WHERE id=?',
                   (state, finished, row['current_attempt_id']))
        _event(db, job_id, row['current_attempt_id'], state, message)
        db.commit()


def _claim(provider: Provider) -> dict | None:
    if not provider.ready:
        return None
    if shutil.disk_usage(settings.DATA_ROOT).free < settings.DISK_HARD_FLOOR_GB * 1024**3:
        return None
    with closing(get_db()) as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT 1 FROM jobs WHERE status IN (?,?,?,?,?,?) LIMIT 1', ACTIVE).fetchone():
            db.rollback()
            return None
        row = db.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created_at,id LIMIT 1").fetchone()
        if not row:
            db.rollback()
            return None
        task = json.loads(row['payload_json']).get('task')
        if not task or not valid_task(task):
            db.execute("UPDATE jobs SET status='awaiting_input',error_code='TASK_INPUT_INVALID',updated_at=? WHERE id=?", (now(), row['id']))
            _event(db, row['id'], row['current_attempt_id'], 'awaiting_input', 'Complete receptor and ligand inputs.')
            db.commit()
            return None
        stamp = now()
        db.execute("UPDATE jobs SET status='preparing',started_at=?,updated_at=? WHERE id=?", (stamp, stamp, row['id']))
        db.execute("UPDATE job_attempts SET state='preparing' WHERE id=?", (row['current_attempt_id'],))
        _event(db, row['id'], row['current_attempt_id'], 'preparing', 'Preparing compute transfer.')
        db.commit()
        return {'id': row['id'], 'task': task, 'fc_task_id': row['fc_task_id']}


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_key(key: str, prefix: str):
    if not re.fullmatch(r'[A-Za-z0-9_./-]+', key) or not key.startswith(prefix):
        raise QueueError('RESULT_OBJECT_INVALID', 'Result object is outside this task.', 502)
    if any(part in ('.', '..') for part in key.split('/')) or '//' in key:
        raise QueueError('RESULT_OBJECT_INVALID', 'Result object path is invalid.', 502)


def _sealed_path(job_id: str, attempt_id: str) -> Path:
    return settings.DATA_ROOT / 'runs' / job_id / attempt_id / 'result.sealed.json'


def scoped_artifact_id(job_id,attempt_id,source_id):
    """Worker IDs are unique inside a manifest, not across all users/jobs."""
    return 'artifact_'+hashlib.sha256((job_id+'\0'+attempt_id+'\0'+source_id).encode()).hexdigest()[:32]


def collect_result(job_id: str, provider: Provider) -> bool:
    """Verify each sealed output, atomically archive, then publish success in SQLite.

    Interrupted downloads remain nonterminal and can be retried without starting
    another FC invocation. A crash after rename is recovered by re-verifying the
    same local files before the database commit.
    """
    with closing(get_db()) as db:
        row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if not row or row['status'] not in ACTIVE:
            return False
        row = dict(row)
    task = json.loads(row['payload_json'])['task']
    seal = provider.sealed_result(task)
    if seal is None:
        return False
    if len(encode(seal).encode()) > 2_000_000 or not RESULT_VALIDATOR.is_valid(seal):
        raise QueueError('RESULT_MANIFEST_INVALID', 'Result manifest is invalid.', 502)
    if any(seal[k] != task[k] for k in ('job_id', 'attempt_id', 'input_sha256')):
        raise QueueError('RESULT_IDENTITY_MISMATCH', 'Result does not match this compute attempt.', 502)
    artifacts = seal['artifacts']
    if len(artifacts) > MAX_ARTIFACTS or sum(a['bytes'] for a in artifacts) > MAX_RESULT_BYTES:
        raise QueueError('RESULT_TOO_LARGE', 'Result exceeds collection limits.', 502)
    if any(a['bytes'] > MAX_ARTIFACT_BYTES for a in artifacts):
        raise QueueError('RESULT_TOO_LARGE', 'A result file exceeds collection limits.', 502)
    if len({a['artifact_id'] for a in artifacts}) != len(artifacts) or len({a['object_key'] for a in artifacts}) != len(artifacts):
        raise QueueError('RESULT_DUPLICATE', 'Result manifest contains duplicate files.', 502)
    artifact_ids = {a['artifact_id'] for a in artifacts}
    receptor_ids = {r['id'] for r in task['receptors']}
    if any(p['artifact_id'] not in artifact_ids or p['receptor_id'] not in receptor_ids for p in seal['pose_summaries']):
        raise QueueError('RESULT_REFERENCE_INVALID', 'Pose references do not match the task.', 502)
    prefix = output_prefix(task)
    for item in artifacts:
        _safe_key(item['object_key'], prefix)
        if item['format'] not in RESULT_FORMATS:
            raise QueueError('RESULT_FORMAT_INVALID', 'Result file format is not enabled.', 502)
    required_bytes = sum(a['bytes'] for a in artifacts)
    if shutil.disk_usage(settings.DATA_ROOT).free < required_bytes + settings.DISK_HARD_FLOOR_GB * 1024**3:
        raise QueueError('RESULT_DISK_LOW', 'Free local storage before collecting results.', 503)
    _set_state(job_id, 'collecting', 'Downloading and verifying compute results.')
    destination = _sealed_path(job_id, task['attempt_id']).parent
    staging = settings.DATA_ROOT / 'tmp' / (job_id + '-' + task['attempt_id'] + '-collect')
    staging.mkdir(parents=True, exist_ok=True)
    folder = destination if destination.is_dir() else staging
    local = []
    for item in artifacts:
        filename = item['artifact_id'] + '.' + item['format']
        path = folder / filename
        valid = path.is_file() and not path.is_symlink() and path.stat().st_size == item['bytes'] and _file_hash(path) == item['sha256']
        if not valid:
            if folder == destination:
                raise QueueError('RESULT_LOCAL_CONFLICT', 'Archived result checksum differs.', 502)
            partial = staging / (filename + '.part')
            provider.download(task, item['object_key'], partial, item['bytes'])
            if partial.is_symlink() or not partial.is_file() or partial.stat().st_size != item['bytes'] or _file_hash(partial) != item['sha256']:
                raise QueueError('RESULT_CHECKSUM_MISMATCH', 'Downloaded result checksum differs.', 502)
            os.replace(partial, path)
        local.append((item, filename))
    encoded_seal = encode(seal).encode()
    if folder == staging:
        (staging / 'result.sealed.json').write_bytes(encoded_seal)
        destination.parent.mkdir(parents=True, exist_ok=True)
        # No overwrite: an existing completed attempt must be reconciled instead.
        staging.rename(destination)
    elif (destination / 'result.sealed.json').read_bytes() != encoded_seal:
        raise QueueError('RESULT_LOCAL_CONFLICT', 'Archived manifest differs.', 502)
    with closing(get_db()) as db:
        db.execute('BEGIN IMMEDIATE')
        current = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if current['current_attempt_id'] != task['attempt_id']:
            raise QueueError('RESULT_ATTEMPT_CHANGED', 'Compute attempt changed while collecting.', 409)
        for item, filename in local:
            relative = (destination / filename).relative_to(settings.DATA_ROOT).as_posix()
            identifier=item['artifact_id']
            existing = db.execute('SELECT * FROM artifacts WHERE id=?', (identifier,)).fetchone()
            if existing and (existing['job_id']!=job_id or existing['attempt_id']!=task['attempt_id']):
                identifier=scoped_artifact_id(job_id,task['attempt_id'],item['artifact_id'])
                existing=db.execute('SELECT * FROM artifacts WHERE id=?',(identifier,)).fetchone()
            if existing and (existing['job_id'] != job_id or existing['attempt_id'] != task['attempt_id'] or existing['sha256'] != item['sha256']):
                raise QueueError('ARTIFACT_ID_CONFLICT', 'Result artifact identity conflicts.', 502)
            media = 'text/plain' if item['format'] in ('log', 'pdb', 'cif', 'pdbqt', 'mol2', 'jsonl') else (mimetypes.guess_type(filename)[0] or 'application/octet-stream')
            db.execute('''INSERT OR IGNORE INTO artifacts(id,job_id,attempt_id,relative_path,sha256,byte_count,media_type,role,created_at)
                VALUES(?,?,?,?,?,?,?,?,?)''', (identifier, job_id, task['attempt_id'], relative, item['sha256'], item['bytes'], media, item['role'], now()))
        stamp = now()
        db.execute("UPDATE jobs SET status='succeeded',error_code=NULL,finished_at=?,updated_at=? WHERE id=?", (stamp, stamp, job_id))
        db.execute("UPDATE job_attempts SET state='succeeded',finished_at=?,image_digest=?,result_manifest_sha256=? WHERE id=?",
                   (stamp, seal['image_digest'], hashlib.sha256(encoded_seal).hexdigest(), task['attempt_id']))
        _event(db, job_id, task['attempt_id'], 'succeeded', 'Results verified and saved locally.')
        db.commit()
    # Cloud temporary deletion is intentionally a separate adapter operation. It
    # must only run after this committed local archive, never in a finally block.
    return True


def scheduler_tick(provider: Provider) -> str:
    """Share the one FC GPU slot with Plan B, when explicitly configured."""
    if not os.getenv('RINGAVITY_GPU_LEASE_PATH'):return _scheduler_tick(provider)
    if not provider.ready:return 'disabled'
    from . import gpu_lease
    if not gpu_lease.acquire('gnina'):return 'external_gpu_busy'
    try:return _scheduler_tick(provider)
    finally:
        with closing(get_db()) as db:
            active=db.execute('SELECT 1 FROM jobs WHERE status IN (?,?,?,?,?,?) LIMIT 1',ACTIVE).fetchone()
        if not active:gpu_lease.release('gnina')

def _scheduler_tick(provider: Provider) -> str:
    """One bounded network step; never resubmit an ambiguous/restarted attempt."""
    if not provider.ready:
        return 'disabled'
    with closing(get_db()) as db:
        active = db.execute('SELECT * FROM jobs WHERE status IN (?,?,?,?,?,?) LIMIT 1', ACTIVE).fetchone()
        active = dict(active) if active else None
    if active:
        task = json.loads(active['payload_json']).get('task')
        if not task:
            _set_state(active['id'], 'reconciling', 'Checking the original compute task.', 'TASK_INPUT_MISSING')
            return 'reconciling'
        try:
            if active['status'] == 'cancel_requested':
                provider.cancel(task, active['fc_task_id'])
            remote = provider.inspect(task, active['fc_task_id'])
            if remote == 'succeeded':
                collect_result(active['id'], provider)
            elif remote == 'failed' and active['status'] != 'cancel_requested':
                auto_retried = False
                with closing(get_db()) as db:
                    att_count = db.execute('SELECT count(*) AS n FROM job_attempts WHERE job_id=?', (active['id'],)).fetchone()['n']
                    if att_count < 2:
                        saved = json.loads(active['payload_json'])
                        new_att_id = uid()
                        new_task = _task(active['id'], new_att_id, active['study_id'], saved['request'])
                        if new_task:
                            new_task_id = 'rg-' + active['id'] + '-' + new_att_id
                            saved['task'] = new_task
                            db.execute('BEGIN IMMEDIATE')
                            db.execute("UPDATE job_attempts SET state='failed',finished_at=? WHERE id=?", (now(), active['current_attempt_id']))
                            db.execute('INSERT INTO job_attempts VALUES(?,?,?,?,?,?,?,?,?)',
                                       (new_att_id, active['id'], att_count + 1, new_task_id, 'queued', new_task['input_sha256'], None, None, None))
                            db.execute('''UPDATE jobs SET status='queued',current_attempt_id=?,fc_task_id=?,input_sha256=?,
                                payload_json=?,error_code=NULL,started_at=NULL,finished_at=NULL,updated_at=? WHERE id=?''',
                                (new_att_id, new_task_id, new_task['input_sha256'], encode(saved), now(), active['id']))
                            _event(db, active['id'], new_att_id, 'queued', f'First compute attempt failed; automatically retrying (attempt {att_count + 1}/2).')
                            db.commit()
                            auto_retried = True
                if not auto_retried:
                    _set_state(active['id'], 'failed', 'Compute task finished with status: failed.', 'FC_TASK_FAILED')
            elif remote in ('failed', 'cancelled'):
                _set_state(active['id'], remote, 'Compute task finished with status: ' + remote + '.', 'FC_TASK_FAILED' if remote == 'failed' else None)
            elif remote in ('running', 'submitted'):
                if active['status'] != remote:
                    _set_state(active['id'], remote, 'Docking compute is running.' if remote == 'running' else 'Compute task accepted.')
            else:
                # not_found is not sufficient proof after an ambiguous submission;
                # adapters must reconcile the authoritative task API and OSS seal.
                if active['status'] != 'reconciling':
                    _set_state(active['id'], 'reconciling', 'Checking the original compute task.', 'FC_TASK_UNCONFIRMED')
        except Exception as failure:
            # Provider exception text may contain signed URLs/credentials.
            with closing(get_db()) as db:
                current = db.execute('SELECT status FROM jobs WHERE id=?', (active['id'],)).fetchone()
            if current and current['status'] == 'collecting':
                code = failure.code if isinstance(failure, QueueError) else 'RESULT_TRANSFER_INTERRUPTED'
                _set_state(active['id'], 'collecting', 'Result collection is waiting for a verified transfer.', code)
            elif current and current['status'] not in ('reconciling', 'cancel_requested'):
                _set_state(active['id'], 'reconciling', 'Checking the original compute task.', 'FC_CONNECTION_UNCONFIRMED')
        return 'active'
    claimed = _claim(provider)
    if not claimed:
        return 'idle'
    try:
        provider.submit(claimed['task'])
        with closing(get_db()) as db:
            db.execute('UPDATE job_attempts SET submitted_at=? WHERE id=?', (now(), claimed['task']['attempt_id']))
            db.commit()
        _set_state(claimed['id'], 'submitted', 'Compute task accepted.')
    except SubmissionRejected:
        _set_state(claimed['id'], 'failed', 'Compute submission was rejected.', 'FC_SUBMISSION_REJECTED')
    except Exception:
        _set_state(claimed['id'], 'reconciling', 'Checking whether compute accepted the task.', 'FC_SUBMISSION_UNCONFIRMED')
    return 'claimed'


def get_artifact(owner_id: str, artifact_id: str) -> dict:
    with closing(get_db()) as db:
        row = db.execute('''SELECT a.* FROM artifacts a JOIN jobs j ON j.id=a.job_id
            WHERE a.id=? AND j.owner_id=?''', (artifact_id, owner_id)).fetchone()
        if not row:
            raise QueueError('ARTIFACT_NOT_FOUND', 'Result file not found.', 404)
        item = dict(row)
    root = settings.DATA_ROOT.resolve()
    path = (root / item['relative_path']).resolve()
    if not path.is_relative_to(root / 'runs') or not path.is_file() or path.is_symlink():
        raise QueueError('ARTIFACT_UNAVAILABLE', 'Result file is unavailable.', 404)
    item['path'] = path
    return item


def get_poses(owner_id: str, job_id: str) -> list[dict]:
    with closing(get_db()) as db:
        row = _owned(db, owner_id, job_id)
        if row['status'] != 'succeeded':
            return []
        path = _sealed_path(row['id'], row['current_attempt_id'])
    manifest = json.loads(path.read_text(encoding='utf-8'))
    poses=[]
    with closing(get_db()) as db:
        for pose in manifest['pose_summaries']:
            source_id=pose['artifact_id'];scoped=scoped_artifact_id(row['id'],row['current_attempt_id'],source_id)
            found=db.execute('SELECT id FROM artifacts WHERE id=? AND job_id=? AND attempt_id=?',(scoped,row['id'],row['current_attempt_id'])).fetchone()
            poses.append({**pose,'artifact_id':found['id'],'source_artifact_id':source_id} if found else pose)
    return poses
