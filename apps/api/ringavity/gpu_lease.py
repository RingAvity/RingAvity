"""Persistent cross-application FC GPU slot. No TTL silently releases a job."""
import os,sqlite3
from contextlib import closing
from pathlib import Path

def database():
    path=Path(os.environ['RINGAVITY_GPU_LEASE_PATH'])
    if not path.is_absolute():raise ValueError('GPU_LEASE_PATH_MUST_BE_ABSOLUTE')
    con=sqlite3.connect(path,timeout=3)
    con.execute('PRAGMA busy_timeout=3000')
    con.execute('CREATE TABLE IF NOT EXISTS lease(id INTEGER PRIMARY KEY CHECK(id=1),owner TEXT NOT NULL)')
    return con
def acquire(owner):
    with closing(database()) as con:
        con.execute('BEGIN IMMEDIATE');row=con.execute('SELECT owner FROM lease WHERE id=1').fetchone()
        if row and row[0]!=owner:con.rollback();return False
        con.execute('INSERT OR IGNORE INTO lease VALUES(1,?)',(owner,));con.commit();return True
def release(owner):
    with closing(database()) as con:con.execute('DELETE FROM lease WHERE id=1 AND owner=?',(owner,));con.commit()
