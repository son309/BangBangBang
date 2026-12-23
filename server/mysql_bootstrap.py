"""Verified, one-time MySQL bootstrap from a native MySQL seed package."""
import base64
import hashlib
import json
from pathlib import Path
import time

from mysql_store import Connection, SCHEMA_VERSION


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


def load_seed(directory=None):
    import gzip
    directory=Path(directory or Path(__file__).resolve().parents[1]/'data/mysql_seed')
    manifest=json.loads((directory/'manifest.json').read_text())
    if manifest.get('version')!=1:raise RuntimeError('Unsupported MySQL seed package')
    packed=base64.b64decode(''.join((directory/name).read_text() for name in manifest['parts']),validate=True)
    raw=gzip.decompress(packed)
    if hashlib.sha256(raw).hexdigest()!=manifest['sha256']:raise RuntimeError('MySQL seed checksum mismatch')
    return json.loads(raw)


def initialize(directory=None,*,url=None):
    db=Connection(check_schema=False,url=url)
    try:
        if db.direct("SELECT GET_LOCK('bb-mysql-bootstrap-v1',60)").fetchone()[0]!=1:raise RuntimeError('Another database bootstrap is running')
        db.direct('CREATE TABLE IF NOT EXISTS _bb_schema (id INT PRIMARY KEY,version INT NOT NULL,imported_at BIGINT NOT NULL,manifest LONGTEXT NOT NULL) ENGINE=InnoDB')
        marker=db.direct('SELECT version,manifest FROM _bb_schema WHERE id=1').fetchone()
        if marker:
            if marker[0]!=SCHEMA_VERSION:raise RuntimeError('Unsupported MySQL schema version')
            metadata_trigger(db)
            return json.loads(marker[1])
        package=load_seed(directory)
        tables=package['tables']
        db.direct('SET FOREIGN_KEY_CHECKS=0')
        for table in tables:
            name=table['name']
            if db.has_table(name):
                if db.direct('SELECT COUNT(*) FROM '+quote(name)).fetchone()[0]:raise RuntimeError('Bootstrap target is not empty: '+name)
            else:db.direct(table['ddl'])
            db.tables[name]=True
        for index in package['indexes']:
            if not db.direct('SELECT 1 FROM information_schema.statistics WHERE table_schema=DATABASE() AND table_name=%s AND index_name=%s',(index['table'],index['name'])).fetchone():
                db.direct(index['ddl'])
        db.direct('CREATE TABLE IF NOT EXISTS _bb_seed_users (username VARCHAR(191) PRIMARY KEY) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin')
        db.begin();manifest={}
        for table in tables:
            name=table['name']
            rows=[[base64.b64decode(v['binary']) if isinstance(v,dict) and set(v)=={'binary'} else v for v in row] for row in table['rows']]
            if rows:
                cursor=db.raw.cursor();command='INSERT INTO '+quote(name)+' VALUES ('+','.join(['%s']*len(rows[0]))+')'
                for at in range(0,len(rows),200):cursor.executemany(command,rows[at:at+200])
            saved=db.direct('SELECT * FROM '+quote(name)).fetchall()
            if len(saved)!=table['count'] or digest(saved)!=table['sha256']:raise RuntimeError('MySQL seed verification mismatch: '+name)
            manifest[name]={'rows':table['count'],'sha256':table['sha256']}
        for table in tables:
            for fk in table['foreign_keys']:
                missing=db.direct('SELECT COUNT(*) FROM '+quote(table['name'])+' c LEFT JOIN '+quote(fk['table'])+' p ON c.'+quote(fk['column'])+'=p.'+quote(fk['parent_column'])+' WHERE c.'+quote(fk['column'])+' IS NOT NULL AND p.'+quote(fk['parent_column'])+' IS NULL').fetchone()[0]
                if missing:raise RuntimeError('MySQL foreign key verification failed: '+table['name'])
        for username in package['seed_users']:db.direct('INSERT INTO _bb_seed_users VALUES (%s)',(username,))
        db.direct('INSERT INTO _bb_schema VALUES(1,%s,%s,%s)',(SCHEMA_VERSION,int(time.time()),json.dumps(manifest,separators=(',',':'))))
        db.direct('SET FOREIGN_KEY_CHECKS=1');db.commit();metadata_trigger(db)
        print(f'[mysql] Verified bootstrap: {len(tables)} tables, {sum(v["rows"] for v in manifest.values())} rows',flush=True)
        return manifest
    except BaseException:
        db.rollback();raise
    finally:
        try:db.direct("SELECT RELEASE_LOCK('bb-mysql-bootstrap-v1')")
        finally:db.close()


if __name__=='__main__':initialize()
