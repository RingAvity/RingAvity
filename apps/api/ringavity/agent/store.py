"""Private Study-bound Agent sessions, tool audit and bounded recovery state."""
from contextlib import closing
import json
from ..db import get_db, now, uid, encode, one, all_rows
from ..context import require_study
from ..errors import AppError
from ..science import display_name

SCHEMA = '''
CREATE TABLE IF NOT EXISTS ringagent_sessions(id TEXT PRIMARY KEY,owner_id TEXT NOT NULL REFERENCES users(id),study_id TEXT NOT NULL REFERENCES studies(id),title TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ringagent_sessions_by_owner ON ringagent_sessions(owner_id,study_id,updated_at);
CREATE TABLE IF NOT EXISTS ringagent_runs(id TEXT PRIMARY KEY,session_id TEXT NOT NULL REFERENCES ringagent_sessions(id),owner_id TEXT NOT NULL,study_id TEXT NOT NULL,status TEXT NOT NULL,skill_ids_json TEXT NOT NULL,model TEXT NOT NULL,usage_json TEXT NOT NULL DEFAULT '{}',error_code TEXT,created_at TEXT NOT NULL,finished_at TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS ringagent_one_session_run ON ringagent_runs(session_id) WHERE status IN ('queued','running','cancelling');
CREATE TABLE IF NOT EXISTS ringagent_messages(id INTEGER PRIMARY KEY,session_id TEXT NOT NULL REFERENCES ringagent_sessions(id),run_id TEXT NOT NULL,role TEXT NOT NULL,content TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ringagent_tool_logs(id TEXT PRIMARY KEY,run_id TEXT NOT NULL REFERENCES ringagent_runs(id),study_id TEXT NOT NULL,owner_id TEXT NOT NULL,tool_name TEXT NOT NULL,input_json TEXT NOT NULL,status TEXT NOT NULL,output_json TEXT,error_code TEXT,created_at TEXT NOT NULL,finished_at TEXT);
'''

def ensure_schema(recover=False):
    with closing(get_db()) as db:
        db.executescript(SCHEMA)
        columns={row['name'] for row in db.execute('PRAGMA table_info(ringagent_runs)')}
        if 'reasoning_summary' not in columns:db.execute("ALTER TABLE ringagent_runs ADD COLUMN reasoning_summary TEXT NOT NULL DEFAULT ''")
        if recover:
            db.execute("UPDATE ringagent_runs SET status='interrupted',error_code='SERVER_RESTARTED',finished_at=? WHERE status IN ('queued','running','cancelling')", (now(),))
            db.execute("UPDATE ringagent_tool_logs SET status='interrupted',error_code='SERVER_RESTARTED',finished_at=? WHERE status='running'", (now(),))
        db.commit()

def own_session(owner_id, study_id, session_id):
    require_study(owner_id, study_id)
    row = one('SELECT * FROM ringagent_sessions WHERE id=? AND owner_id=? AND study_id=?', (session_id, owner_id, study_id))
    if not row:
        raise AppError('AGENT_SESSION_NOT_FOUND', '未找到研究会话', 404)
    return row

def begin(owner_id, study_id, message, skill_ids, model, session_id=None):
    require_study(owner_id, study_id)
    if not isinstance(message, str) or not 1 <= len(message.strip()) <= 8000:
        raise AppError('INPUT_INVALID', '请输入研究问题，最多8000字', 422)
    ensure_schema()
    if session_id:
        own_session(owner_id, study_id, session_id)
    run_id, stamp = uid(), now()
    with closing(get_db()) as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute("SELECT count(*) FROM ringagent_runs WHERE owner_id=? AND created_at>=?", (owner_id, stamp[:10])).fetchone()[0] >= 60:
            raise AppError('AGENT_DAILY_LIMIT', '已达到今日研究对话次数', 429)
        if not session_id:
            session_id = uid()
            db.execute('INSERT INTO ringagent_sessions VALUES(?,?,?,?,?,?)', (session_id, owner_id, study_id, message.strip()[:90], stamp, stamp))
        if db.execute("SELECT 1 FROM ringagent_runs WHERE session_id=? AND status IN ('queued','running','cancelling')", (session_id,)).fetchone():
            raise AppError('AGENT_RUN_ACTIVE', '当前会话仍在研究中，请先中断或等待完成', 409)
        db.execute('INSERT INTO ringagent_runs(id,session_id,owner_id,study_id,status,skill_ids_json,model,created_at) VALUES(?,?,?,?,?,?,?,?)',
                   (run_id, session_id, owner_id, study_id, 'queued', encode(skill_ids), model, stamp))
        db.execute('INSERT INTO ringagent_messages(session_id,run_id,role,content,created_at) VALUES(?,?,?,?,?)', (session_id, run_id, 'user', message.strip(), stamp))
        db.execute('UPDATE ringagent_sessions SET updated_at=? WHERE id=?', (stamp, session_id))
        db.commit()
    return {'run_id': run_id, 'session_id': session_id, 'status': 'queued', 'skill_ids': skill_ids}

def status(owner_id, study_id, run_id):
    require_study(owner_id, study_id)
    row = one('SELECT * FROM ringagent_runs WHERE id=? AND owner_id=? AND study_id=?', (run_id, owner_id, study_id))
    if not row:
        raise AppError('AGENT_RUN_NOT_FOUND', '未找到研究运行记录', 404)
    return row

def update(run_id, state, usage=None, error=None, text=None,reasoning_summary=None):
    with closing(get_db()) as db:
        row = db.execute('SELECT session_id,status,usage_json FROM ringagent_runs WHERE id=?', (run_id,)).fetchone()
        if not row or row['status'] not in ('queued', 'running', 'cancelling'):
            return False  # Terminal state and assistant text are written at most once.
        terminal = state not in ('queued', 'running', 'cancelling')
        db.execute('UPDATE ringagent_runs SET status=?,usage_json=?,error_code=?,finished_at=? WHERE id=?',
                   (state, encode(usage) if usage is not None else row['usage_json'], error, now() if terminal else None, run_id))
        if text:
            db.execute('INSERT INTO ringagent_messages(session_id,run_id,role,content,created_at) VALUES(?,?,?,?,?)',
                       (row['session_id'], run_id, 'assistant', text[:50000], now()))
        if reasoning_summary is not None:db.execute('UPDATE ringagent_runs SET reasoning_summary=? WHERE id=?',(reasoning_summary[:30000],run_id))
        if terminal:
            db.execute("UPDATE ringagent_tool_logs SET status='interrupted',error_code='RUN_INTERRUPTED',finished_at=? WHERE run_id=? AND status='running'", (now(), run_id))
        db.commit()
    return True


def recovery_summary(owner_id, study_id, session_id):
    """Only audited status/identifiers, never a replay or an entire conversation."""
    if not session_id:
        return None
    own_session(owner_id, study_id, session_id)
    run = one('SELECT id,status,error_code FROM ringagent_runs WHERE session_id=? ORDER BY created_at DESC LIMIT 1', (session_id,))
    if not run or run['status'] not in ('failed', 'cancelled', 'interrupted'):
        return None
    tools = all_rows('SELECT tool_name,status,error_code FROM ringagent_tool_logs WHERE run_id=? ORDER BY created_at LIMIT 16', (run['id'],))
    return {'previous_run_id': run['id'], 'status': run['status'], 'error_code': run['error_code'], 'tools': tools,
            'policy': '已保存工具卡与研究对象。先读取当前事实，仅继续未完成工作；不得自动重放写入、估价或付费确认。'}


def public_status(owner_id, study_id, run_id):
    row = status(owner_id, study_id, run_id)
    return {key: row[key] for key in ('id', 'session_id', 'status', 'error_code', 'created_at', 'finished_at')} | {'usage': json.loads(row['usage_json'])}

def sessions(owner_id, study_id):
    require_study(owner_id, study_id)
    return all_rows('SELECT id,title,created_at,updated_at FROM ringagent_sessions WHERE owner_id=? AND study_id=? ORDER BY updated_at DESC LIMIT 50', (owner_id, study_id))

def history(owner_id, study_id, session_id):
    row = own_session(owner_id, study_id, session_id)
    messages = all_rows('SELECT role,content,created_at,run_id FROM ringagent_messages WHERE session_id=? ORDER BY id LIMIT 300', (session_id,))
    runs = all_rows('SELECT id,status,skill_ids_json,usage_json,error_code,reasoning_summary,created_at,finished_at FROM ringagent_runs WHERE session_id=? ORDER BY created_at DESC LIMIT 60', (session_id,))
    cards = []
    for item in all_rows("SELECT l.run_id,l.tool_name,l.status,l.output_json FROM ringagent_tool_logs l JOIN ringagent_runs r ON r.id=l.run_id WHERE r.session_id=? AND l.output_json IS NOT NULL ORDER BY l.created_at LIMIT 150", (session_id,)):
        card = json.loads(item['output_json'])
        if card.get('kind') == 'evidence':
            for entry in card.get('data', {}).get('evidence', []):
                if isinstance(entry, dict) and 'title' in entry:
                    entry['title'] = display_name(entry['title'])
        cards.append({'run_id': item['run_id'], 'name': item['tool_name'], 'status': item['status'], 'card': card})
    steps=all_rows('SELECT l.id AS call_id,l.run_id,l.tool_name AS name,l.status FROM ringagent_tool_logs l JOIN ringagent_runs r ON r.id=l.run_id WHERE r.session_id=? ORDER BY l.created_at LIMIT 300',(session_id,))
    return {'id': row['id'], 'title': row['title'], 'messages': messages, 'runs': runs, 'cards': cards,'tool_steps':steps}
