"""Private, consistent SQLite backup. No session or identity exports to the web."""
from contextlib import closing
from pathlib import Path
from datetime import datetime,timezone
import sqlite3
import argparse

p=argparse.ArgumentParser();p.add_argument('database',type=Path);p.add_argument('backup_directory',type=Path)
a=p.parse_args();a.backup_directory.mkdir(parents=True,exist_ok=True)
destination=a.backup_directory/('main-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.sqlite')
with closing(sqlite3.connect(a.database)) as source,closing(sqlite3.connect(destination)) as target:source.backup(target)
destination.chmod(0o600)
print(destination)
