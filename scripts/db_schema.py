SCHEMA = '''
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
PRAGMA busy_timeout=5000;
CREATE TABLE IF NOT EXISTS compounds(id TEXT PRIMARY KEY,name TEXT NOT NULL,formula TEXT,smiles TEXT,inchi_key TEXT,molecular_weight REAL,source_url TEXT,payload_json TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS compound_xrefs(compound_id TEXT NOT NULL REFERENCES compounds(id),db_name TEXT NOT NULL,accession TEXT NOT NULL,UNIQUE(compound_id,db_name,accession));
CREATE TABLE IF NOT EXISTS reactions(id TEXT PRIMARY KEY,equation TEXT NOT NULL,ec TEXT,source TEXT NOT NULL,source_url TEXT,payload_json TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS reaction_participants(reaction_id TEXT NOT NULL REFERENCES reactions(id),compound_id TEXT NOT NULL REFERENCES compounds(id),side TEXT NOT NULL,stoichiometry REAL NOT NULL DEFAULT 1,is_currency INTEGER NOT NULL DEFAULT 0,UNIQUE(reaction_id,compound_id,side));
CREATE TABLE IF NOT EXISTS pathways(id TEXT PRIMARY KEY,title TEXT NOT NULL,source TEXT NOT NULL,source_url TEXT,species TEXT,payload_json TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS pathway_steps(pathway_id TEXT NOT NULL REFERENCES pathways(id),reaction_id TEXT NOT NULL REFERENCES reactions(id),ordinal INTEGER NOT NULL,UNIQUE(pathway_id,reaction_id));
CREATE TABLE IF NOT EXISTS dataset_releases(id TEXT PRIMARY KEY,name TEXT NOT NULL,version TEXT NOT NULL,source_url TEXT NOT NULL,license TEXT,sha256 TEXT,retrieved_at TEXT,imported_at TEXT,state TEXT NOT NULL,counts_json TEXT NOT NULL DEFAULT '{}',notes TEXT);
'''
