"""Merge only scientific domain tables; never overwrite users, jobs or records."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

TABLES={
 'compounds':('id','name','formula','smiles','inchi_key','molecular_weight','source_url','payload_json'),
 'compound_xrefs':('compound_id','db_name','accession'),
 'reactions':('id','equation','ec','source','source_url','payload_json'),
 'reaction_participants':('reaction_id','compound_id','side','stoichiometry','is_currency'),
 'pathways':('id','title','source','source_url','species','payload_json'),
 'pathway_steps':('pathway_id','reaction_id','ordinal'),
 'dataset_releases':('id','name','version','source_url','license','sha256','retrieved_at','imported_at','state','counts_json','notes'),
}


def merge(source_path,destination_path,backup_dir=None):
    source_path=source_path.resolve();destination_path=destination_path.resolve()
    if source_path==destination_path:raise ValueError('Source and destination must differ')
    if source_path.is_symlink():raise ValueError('No symlink source')
    sha=hashlib.sha256(source_path.read_bytes()).hexdigest()
    with closing(sqlite3.connect('file:'+source_path.as_posix()+'?mode=ro',uri=True)) as source,closing(sqlite3.connect(destination_path,timeout=15)) as destination:
        source.execute('PRAGMA query_only=ON');source.execute('PRAGMA trusted_schema=OFF')
        destination.execute('PRAGMA foreign_keys=ON');destination.execute('PRAGMA busy_timeout=15000')
        if backup_dir:
            backup_dir.mkdir(parents=True,exist_ok=True)
            backup=backup_dir/('pre-domain-import-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.sqlite')
            with closing(sqlite3.connect(backup)) as copy:destination.backup(copy)
        changes={}
        destination.execute('BEGIN IMMEDIATE')
        try:
            for table,columns in TABLES.items():
                actual={r[1] for r in source.execute('PRAGMA table_info('+table+')')}
                if not set(columns)<=actual:raise ValueError('Unexpected source schema: '+table)
                names=','.join(columns)
                read=source.execute('SELECT '+names+' FROM '+table)
                before=destination.total_changes;count=0
                for_batch=True
                while for_batch:
                    rows=read.fetchmany(500)
                    if not rows:break
                    count+=len(rows)
                    destination.executemany('INSERT OR IGNORE INTO '+table+'('+names+') VALUES('+','.join('?' for _ in columns)+')',rows)
                changes[table]={'source_rows':count,'inserted':destination.total_changes-before}
            destination.commit()
        except Exception:
            destination.rollback();raise
    return {'source_sha256':sha,'tables':changes,'personal_tables_touched':False}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('destination',type=Path)
    p.add_argument('--backup-dir',type=Path)
    a=p.parse_args();print(json.dumps(merge(a.source,a.destination,a.backup_dir),ensure_ascii=False,indent=2))
