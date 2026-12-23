"""Exercise MySQL transactions, relations, receipts and game startup paths."""
import json
import os
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
import storage
from mysql_store import Connection,IntegrityError,Error
from mysql_bootstrap import initialize
from mysql_support import MySQLFixture

class MySQLStorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.fixture=MySQLFixture()
    @classmethod
    def tearDownClass(cls):cls.fixture.close()
    def test_import_is_idempotent_and_native_catalogs_load(self):
        manifest=initialize()
        self.assertEqual(manifest['users']['rows'],0)
        import sixcube_server
        sixcube_server.load_tank_database()
        with storage.connection() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM users WHERE username IN ('1','123456','danchoi36','danchoi37','html5_m5_xayda','html5_seed_local')").fetchone()[0],0)
    def test_rollback_bound_values_and_upsert(self):
        try:
            with storage.connection(write=True) as db:
                db.execute('INSERT INTO settings VALUES(?,?)',('mysql_rollback','not persisted'))
                raise ValueError('rollback fixture')
        except ValueError:pass
        with storage.connection() as db:self.assertIsNone(db.execute('SELECT value FROM settings WHERE name=?',('mysql_rollback',)).fetchone())
        with storage.connection(write=True) as db:
            value="Tiếng Việt ' OR 1=1 -- 100% ?"
            db.execute('INSERT INTO settings VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value',('mysql_bound',value))
            self.assertEqual(db.execute('SELECT value FROM settings WHERE name=?',('mysql_bound',)).fetchone()[0],value)
            self.assertEqual(db.execute('INSERT OR IGNORE INTO settings VALUES(?,?)',('mysql_bound','wrong')).rowcount,0)
            db.execute('INSERT INTO settings VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value',('mysql_bound','updated'))
            self.assertEqual(db.execute('SELECT value FROM settings WHERE name=?',('mysql_bound',)).fetchone()[0],'updated')
        readonly=Connection(readonly=True)
        try:
            with self.assertRaises(Error):readonly.execute('UPDATE settings SET value=? WHERE name=?',('wrong','mysql_bound'))
        finally:readonly.close()
    def test_foreign_keys_auto_ids_mail_trigger_and_game_ledgers(self):
        from auth_store import Store
        import characters
        characters.initialize()
        created=Store().register('mail_fixture','fixture-password','fixture-password')
        with storage.connection(write=True) as db:
            with self.assertRaises(IntegrityError):
                db.execute('INSERT INTO garage VALUES(?,?,?,?,?)',(999999999,1,'orphan',1,'{}'))
            ident=db.execute('INSERT INTO guilds(name,data) VALUES(?,?)',('MYSQL Guild','{}')).lastrowid
            self.assertGreater(ident,0)
            with self.assertRaises(IntegrityError):db.execute('INSERT INTO guilds(name,data) VALUES(?,?)',('mysql guild','{}'))
            profile=created['profileId'];recipient=json.dumps({'id':profile,'username':'fixture'})
            db.execute('INSERT INTO offline_mail_v1(id,profile_id,recipient,subject,body,rewards,created_at) VALUES(?,?,?,?,?,?,?)',('mysql-mail',profile,recipient,'test','test','[]',1))
            db.execute('INSERT INTO offline_mail_send_v1(request_id,payload_hash,mail_id,created_at) VALUES(?,?,?,?)',('mysql-mail-request','hash','mysql-mail',1))
            receipt=db.execute('SELECT profile_id,recipient FROM offline_mail_send_v1 WHERE request_id=?',('mysql-mail-request',)).fetchone()
            self.assertEqual(tuple(receipt),(profile,recipient))
            import ranked_matches,world_boss_store
            self.assertGreater(ranked_matches.maintain(db),0)
            self.assertIsNotNone(world_boss_store.advance(db))

if __name__=='__main__':unittest.main()
