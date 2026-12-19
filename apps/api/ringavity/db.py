"""Small SQLite connections, WAL, explicit ownership on all personal entities."""
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
import json
import uuid
from . import settings

def now():
    return datetime.now(timezone.utc).isoformat()

def uid():
    return uuid.uuid4().hex

def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)

def get_db():
    connection = sqlite3.connect(settings.DATABASE_PATH, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys=ON')
    connection.execute('PRAGMA busy_timeout=5000')
    return connection

SCHEMA = '''
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, identifier TEXT NOT NULL UNIQUE, name TEXT NOT NULL, created_at TEXT NOT NULL, last_login_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(digest TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), csrf_digest TEXT NOT NULL, expires_at REAL NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS login_events(id INTEGER PRIMARY KEY, user_id TEXT REFERENCES users(id), identifier TEXT, name TEXT, occurred_at TEXT NOT NULL, ip TEXT NOT NULL, method TEXT NOT NULL, outcome TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS auth_states(digest TEXT PRIMARY KEY, browser_digest TEXT NOT NULL, expires_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS auth_flows(digest TEXT PRIMARY KEY,login_id TEXT NOT NULL,expires_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS compounds(id TEXT PRIMARY KEY,name TEXT NOT NULL,formula TEXT,smiles TEXT,inchi_key TEXT,molecular_weight REAL,source_url TEXT,payload_json TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS compounds_by_inchikey ON compounds(inchi_key);
CREATE INDEX IF NOT EXISTS compounds_by_name ON compounds(name COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS compound_xrefs(compound_id TEXT NOT NULL REFERENCES compounds(id),db_name TEXT NOT NULL,accession TEXT NOT NULL,UNIQUE(compound_id,db_name,accession));
CREATE INDEX IF NOT EXISTS compound_xref_lookup ON compound_xrefs(db_name,accession);
CREATE TABLE IF NOT EXISTS reactions(id TEXT PRIMARY KEY,equation TEXT NOT NULL,ec TEXT,source TEXT NOT NULL,source_url TEXT,payload_json TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS reaction_participants(reaction_id TEXT NOT NULL REFERENCES reactions(id),compound_id TEXT NOT NULL REFERENCES compounds(id),side TEXT NOT NULL,stoichiometry REAL NOT NULL DEFAULT 1,is_currency INTEGER NOT NULL DEFAULT 0,UNIQUE(reaction_id,compound_id,side));
CREATE INDEX IF NOT EXISTS participants_by_compound_side ON reaction_participants(compound_id,side,reaction_id);
CREATE TABLE IF NOT EXISTS pathways(id TEXT PRIMARY KEY,title TEXT NOT NULL,source TEXT NOT NULL,source_url TEXT,species TEXT,payload_json TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS pathway_steps(pathway_id TEXT NOT NULL REFERENCES pathways(id),reaction_id TEXT NOT NULL REFERENCES reactions(id),ordinal INTEGER NOT NULL,UNIQUE(pathway_id,reaction_id));
CREATE INDEX IF NOT EXISTS pathways_by_reaction ON pathway_steps(reaction_id,pathway_id);
CREATE TABLE IF NOT EXISTS enzymes(id TEXT PRIMARY KEY,accession TEXT NOT NULL UNIQUE,name TEXT NOT NULL,organism TEXT,sequence TEXT NOT NULL,source_url TEXT,payload_json TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS studies(id TEXT PRIMARY KEY,owner_id TEXT NOT NULL REFERENCES users(id),title TEXT NOT NULL,target_compound_id TEXT REFERENCES compounds(id),plant_context_json TEXT NOT NULL DEFAULT '{}',created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS studies_by_owner ON studies(owner_id,updated_at);
CREATE TABLE IF NOT EXISTS study_routes(study_id TEXT NOT NULL REFERENCES studies(id),route_id TEXT NOT NULL,payload_json TEXT NOT NULL,UNIQUE(study_id,route_id));
CREATE TABLE IF NOT EXISTS study_contexts(study_id TEXT PRIMARY KEY REFERENCES studies(id),revision INTEGER NOT NULL,payload_json TEXT NOT NULL,updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS study_context_versions(study_id TEXT NOT NULL REFERENCES studies(id),revision INTEGER NOT NULL,payload_json TEXT NOT NULL,reason TEXT NOT NULL,created_at TEXT NOT NULL,PRIMARY KEY(study_id,revision));
CREATE TABLE IF NOT EXISTS study_variants(study_id TEXT NOT NULL REFERENCES studies(id),variant_id TEXT NOT NULL REFERENCES variants(id),context_revision INTEGER NOT NULL,created_at TEXT NOT NULL,PRIMARY KEY(study_id,variant_id));
CREATE TABLE IF NOT EXISTS study_structures(study_id TEXT NOT NULL REFERENCES studies(id),structure_id TEXT NOT NULL REFERENCES structures(id),created_at TEXT NOT NULL,PRIMARY KEY(study_id,structure_id));
CREATE TABLE IF NOT EXISTS reaction_enzyme_candidates(reaction_id TEXT NOT NULL,enzyme_id TEXT NOT NULL REFERENCES enzymes(id),basis TEXT NOT NULL,created_at TEXT NOT NULL,PRIMARY KEY(reaction_id,enzyme_id));
CREATE TABLE IF NOT EXISTS docking_plans(id TEXT PRIMARY KEY,study_id TEXT NOT NULL REFERENCES studies(id),owner_id TEXT NOT NULL REFERENCES users(id),context_revision INTEGER NOT NULL,payload_json TEXT NOT NULL,sha256 TEXT NOT NULL,status TEXT NOT NULL,job_id TEXT,created_at TEXT NOT NULL,confirmed_at TEXT);
CREATE TABLE IF NOT EXISTS study_notes(id TEXT PRIMARY KEY,study_id TEXT NOT NULL REFERENCES studies(id),owner_id TEXT NOT NULL REFERENCES users(id),content TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,owner_id TEXT NOT NULL REFERENCES users(id),study_id TEXT NOT NULL REFERENCES studies(id),status TEXT NOT NULL CHECK(status IN ('draft','awaiting_input','queued','preparing','submitted','running','collecting','reconciling','cancel_requested','succeeded','failed','cancelled')),idempotency_key TEXT NOT NULL UNIQUE,input_sha256 TEXT NOT NULL,payload_json TEXT NOT NULL,current_attempt_id TEXT,fc_task_id TEXT UNIQUE,cancel_capability_digest TEXT,error_code TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,started_at TEXT,finished_at TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_compute_job ON jobs((1)) WHERE status IN ('preparing','submitted','running','collecting','reconciling','cancel_requested');
CREATE INDEX IF NOT EXISTS queued_jobs_by_time ON jobs(status,created_at);
CREATE TABLE IF NOT EXISTS job_attempts(id TEXT PRIMARY KEY,job_id TEXT NOT NULL REFERENCES jobs(id),ordinal INTEGER NOT NULL,fc_task_id TEXT NOT NULL UNIQUE,state TEXT NOT NULL,input_sha256 TEXT NOT NULL,image_digest TEXT,submitted_at TEXT,finished_at TEXT,result_manifest_sha256 TEXT,UNIQUE(job_id,ordinal));
CREATE TABLE IF NOT EXISTS job_events(id INTEGER PRIMARY KEY AUTOINCREMENT,job_id TEXT NOT NULL REFERENCES jobs(id),attempt_id TEXT REFERENCES job_attempts(id),phase TEXT NOT NULL,message TEXT NOT NULL,detail_json TEXT NOT NULL DEFAULT '{}',created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS artifacts(id TEXT PRIMARY KEY,job_id TEXT NOT NULL REFERENCES jobs(id),attempt_id TEXT NOT NULL REFERENCES job_attempts(id),relative_path TEXT NOT NULL,sha256 TEXT NOT NULL,byte_count INTEGER NOT NULL CHECK(byte_count>=0),media_type TEXT NOT NULL,role TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(attempt_id,relative_path));
CREATE TABLE IF NOT EXISTS dataset_releases(id TEXT PRIMARY KEY,name TEXT NOT NULL,version TEXT NOT NULL,source_url TEXT NOT NULL,license TEXT,sha256 TEXT,retrieved_at TEXT,imported_at TEXT,state TEXT NOT NULL,counts_json TEXT NOT NULL DEFAULT '{}',notes TEXT);
CREATE TABLE IF NOT EXISTS structures(id TEXT PRIMARY KEY,owner_id TEXT NOT NULL REFERENCES users(id),enzyme_id TEXT REFERENCES enzymes(id),variant_id TEXT,provider TEXT NOT NULL,source_url TEXT,accession TEXT,model_version TEXT,sequence_sha256 TEXT NOT NULL,use_scope TEXT NOT NULL CHECK(use_scope IN ('structural_view','docking_eligible','pending_review')),local_path TEXT NOT NULL,sha256 TEXT NOT NULL,chain_mapping_json TEXT NOT NULL DEFAULT '{}',created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY,owner_id TEXT NOT NULL REFERENCES users(id),structure_id TEXT REFERENCES structures(id),relative_path TEXT NOT NULL,sha256 TEXT NOT NULL,byte_count INTEGER NOT NULL,format TEXT NOT NULL,provider TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS variants(id TEXT PRIMARY KEY,owner_id TEXT NOT NULL REFERENCES users(id),enzyme_id TEXT NOT NULL REFERENCES enzymes(id),sequence TEXT NOT NULL,sequence_sha256 TEXT NOT NULL,mutations_json TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evidence(id TEXT PRIMARY KEY,title TEXT NOT NULL,year INTEGER,abstract TEXT,source_url TEXT,doi TEXT,license TEXT,payload_json TEXT NOT NULL DEFAULT '{}');
CREATE VIRTUAL TABLE IF NOT EXISTS evidence_fts USING fts5(id UNINDEXED,title,abstract);
CREATE TABLE IF NOT EXISTS ai_usage(id INTEGER PRIMARY KEY,owner_id TEXT NOT NULL REFERENCES users(id),occurred_at TEXT NOT NULL,model TEXT NOT NULL,request_kind TEXT NOT NULL,status TEXT NOT NULL);
'''

def init_db():
    settings.prepare_directories()
    with closing(get_db()) as db:
        db.executescript(SCHEMA)
        cols = {r['name'] for r in db.execute('PRAGMA table_info(jobs)').fetchall()}
        if 'progress_json' not in cols:
            db.execute("ALTER TABLE jobs ADD COLUMN progress_json TEXT NOT NULL DEFAULT '{}'")
        if 'progress_key' not in cols:
            db.execute('ALTER TABLE jobs ADD COLUMN progress_key TEXT')
        db.commit()

def one(sql, parameters=()):
    with closing(get_db()) as db:
        row=db.execute(sql, parameters).fetchone()
        return dict(row) if row else None

def all_rows(sql, parameters=()):
    with closing(get_db()) as db:
        return [dict(r) for r in db.execute(sql, parameters).fetchall()]

def write(sql, parameters=()):
    with closing(get_db()) as db:
        db.execute(sql, parameters)
        db.commit()
