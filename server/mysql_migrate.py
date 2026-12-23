"""One-way, checked SQLite snapshot import. SQLite is only an import format.

All table rows and the completed marker commit together. Failed imports leave
no committed player rows; the original SQLite file is never modified.
"""
import base64
import hashlib
import json
from pathlib import Path
import sqlite3
import time

from mysql_store import Connection, ddl, SCHEMA_VERSION


def quote(name):return '`'+name.replace('`','``')+'`'


def digest(rows):
    def encode(value):
        if isinstance(value,bytes):return {'binary':base64.b64encode(value).decode()}
        return value
    records=[json.dumps([encode(v) for v in row],ensure_ascii=False,separators=(',',':')) for row in rows]
    return hashlib.sha256('\n'.join(sorted(records)).encode()).hexdigest()


def metadata_trigger(db):
    if db.direct("SELECT 1 FROM information_schema.triggers WHERE trigger_schema=DATABASE() AND trigger_name='offline_mail_send_v1_metadata'").fetchone():return
    if not db.has_table('offline_mail_send_v1'):return
    db.direct('CREATE TRIGGER offline_mail_send_v1_metadata BEFORE INSERT ON offline_mail_send_v1 FOR EACH ROW SET '
              'NEW.profile_id=(SELECT profile_id FROM offline_mail_v1 WHERE id=NEW.mail_id),'
              'NEW.recipient=(SELECT recipient FROM offline_mail_v1 WHERE id=NEW.mail_id),'
              'NEW.claimed_at=(SELECT claimed_at FROM offline_mail_v1 WHERE id=NEW.mail_id)')


def migrate(source,*,url=None):
    db=Connection(check_schema=False,url=url)
    try:
        if db.direct("SELECT GET_LOCK('bb-sqlite-import-v1',60)").fetchone()[0]!=1:raise RuntimeError('Another database import is running')
        db.direct('CREATE TABLE IF NOT EXISTS _bb_schema (id INT PRIMARY KEY,version INT NOT NULL,imported_at BIGINT NOT NULL,manifest LONGTEXT NOT NULL) ENGINE=InnoDB')
        marker=db.direct('SELECT version,manifest FROM _bb_schema WHERE id=1').fetchone()
        if marker:
            if marker[0]!=SCHEMA_VERSION:raise RuntimeError('Unsupported MySQL schema version')
            metadata_trigger(db)
            return json.loads(marker[1])
        source=Path(source).resolve()
        if not source.is_file():raise RuntimeError('Missing SQLite import snapshot; refusing to start an empty game')
        src=sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)
        try:
            src.execute('BEGIN')
            if src.execute('PRAGMA user_version').fetchone()[0]!=SCHEMA_VERSION:raise RuntimeError('Unsupported SQLite source')
            if src.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or src.execute('PRAGMA foreign_key_check').fetchone():raise RuntimeError('SQLite source integrity check failed')
            tables=src.execute("SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid").fetchall()
            db.direct('SET FOREIGN_KEY_CHECKS=0')
            for name,sql in tables:
                if db.has_table(name):
                    if db.direct('SELECT COUNT(*) FROM '+quote(name)).fetchone()[0]:raise RuntimeError('Import target is not empty: '+name)
                else:db.direct(ddl(sql))
                db.tables[name]=True
            for name,sql in src.execute("SELECT name,sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"):
                command=sql.replace('CREATE INDEX ','CREATE INDEX IF NOT EXISTS ',1)
                db.execute(command)
            # Record the bundled seed classification without reading SQLite at runtime.
            db.direct('CREATE TABLE IF NOT EXISTS _bb_seed_users (username VARCHAR(191) PRIMARY KEY) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin')
            db.begin();manifest={}
            for name,_ in tables:
                rows=src.execute('SELECT * FROM "'+name.replace('"','""')+'"').fetchall()
                if rows:
                    cursor=db.raw.cursor()
                    command='INSERT INTO '+quote(name)+' VALUES ('+','.join(['%s']*len(rows[0]))+')'
                    for at in range(0,len(rows),200):cursor.executemany(command,rows[at:at+200])
                saved=db.direct('SELECT * FROM '+quote(name)).fetchall()
                checksum=digest(rows)
                if len(saved)!=len(rows) or digest(saved)!=checksum:raise RuntimeError('Import verification mismatch: '+name)
                manifest[name]={'rows':len(rows),'sha256':checksum}
            # Check every SQLite-declared relation after insertion, including FKs
            # which may point to rows copied later in the import order.
            for name,_ in tables:
                for fk in src.execute('PRAGMA foreign_key_list("'+name.replace('"','""')+'")'):
                    _,_,parent,column,parent_column,*_=fk
                    missing=db.direct('SELECT COUNT(*) FROM '+quote(name)+' c LEFT JOIN '+quote(parent)+' p ON c.'+quote(column)+'=p.'+quote(parent_column)+' WHERE c.'+quote(column)+' IS NOT NULL AND p.'+quote(parent_column)+' IS NULL').fetchone()[0]
                    if missing:raise RuntimeError('MySQL foreign key verification failed: '+name)
            bundled=Path(__file__).resolve().parents[1]/'data/bangbang.sqlite3'
            seed=sqlite3.connect(bundled.as_uri()+'?mode=ro',uri=True)
            try:
                for (username,) in seed.execute('SELECT username FROM users'):
                    db.direct('INSERT INTO _bb_seed_users VALUES (%s)',(username,))
            finally:seed.close()
            db.direct('INSERT INTO _bb_schema VALUES(1,%s,%s,%s)',(SCHEMA_VERSION,int(time.time()),json.dumps(manifest,separators=(',',':'))))
            db.direct('SET FOREIGN_KEY_CHECKS=1');db.commit()
            metadata_trigger(db)
            print(f'[mysql] Verified import: {len(tables)} tables, {sum(v["rows"] for v in manifest.values())} rows; users={manifest["users"]["rows"]}',flush=True)
            return manifest
        except BaseException:
            db.rollback();raise
        finally:src.close()
    finally:
        try:db.direct("SELECT RELEASE_LOCK('bb-sqlite-import-v1')")
        finally:db.close()


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--source',required=True,type=Path)
    args=parser.parse_args();migrate(args.source)
