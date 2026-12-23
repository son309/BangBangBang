"""Permanent removal against disposable MySQL schemas, never real accounts."""
import json
import secrets
import unittest
from unittest.mock import patch

import admin_accounts as admin
import account_purge
import characters
import storage
from auth_store import Store
from mysql_support import MySQLFixture, dump
from multiplayer_rooms import HUB


class PurgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = MySQLFixture()
        characters.initialize()
        admin.initialize()

    @classmethod
    def tearDownClass(cls):
        cls.fixture.close()

    def create(self):
        name = 'purge_' + secrets.token_hex(6)
        result = Store().register(name, 'fixture-password', 'fixture-password')
        self.assertTrue(result['success'])
        return name, result['profileId']

    def prepare(self, name):
        key = b'fixture-admin-session'
        with storage.connection() as db:
            account = admin._public(admin._record(db, name), key)
        intent = dict(action='delete', request_id=secrets.token_hex(16),
                      target={k: account[k] for k in ('username', 'profile_id', 'revision')})
        _, digest = admin.preview(intent, key)
        body = dict(intent=intent, preview_token=digest, confirmation='XOA ' + name)
        return key, body

    def execute(self, key, body):
        return admin.execute(body, key, lambda token, digest: token == digest)

    def test_all_owned_records_receipts_and_shared_references_removed(self):
        name, ident = self.create()
        other, other_id = self.create()
        with storage.connection(write=True) as db:
            uuid = json.loads(db.execute('SELECT state FROM worlds WHERE profile_id=?', (ident,)).fetchone()[0])['char_uuid']
            target = json.dumps(dict(username=name, profile_id=ident, char_uuid=uuid))
            db.execute('INSERT INTO guilds(name,data) VALUES(?,?)', (name, json.dumps(dict(leader=ident, vice=0, coin=500))))
            gid = db.execute('SELECT id FROM guilds WHERE name=?', (name,)).fetchone()[0]
            db.execute('INSERT INTO guild_teams(guild,name,data) VALUES(?,?,?)', (gid, name, json.dumps(dict(leader=ident))))
            tid = db.execute('SELECT id FROM guild_teams WHERE name=?', (name,)).fetchone()[0]
            for pid in (ident, other_id):
                db.execute('INSERT INTO guild_members VALUES(?,?,?,?)', (pid, gid, tid, '{}'))
            db.execute('INSERT INTO guild_applications VALUES(?,?,?)', (gid, other_id, name))
            db.execute('INSERT INTO guild_invites VALUES(?,?,?,?,?)', (other_id, gid, tid, ident, 9999999999))
            db.execute('INSERT INTO offline_mail_v1 VALUES(?,?,?,?,?,?,?,NULL,NULL,NULL)', ('purge-mail', ident, target, 'test', 'test', '{}', 1))
            db.execute('INSERT INTO offline_mail_send_v1(request_id,payload_hash,mail_id,created_at) VALUES(?,?,?,?)', ('purge-send', 'test', 'purge-mail', 1))
            db.execute('INSERT INTO world_boss_runs VALUES(?,?,?,?)', ('purge-run', 1, ident, 5))
            db.execute('INSERT INTO world_boss_scores VALUES(?,?,?,?,?,?)', (1, ident, uuid, name, 5, 1))
            db.execute('INSERT INTO world_boss_rewards VALUES(?,?,?)', (1, ident, 0))
            db.execute('INSERT INTO rank_seasons VALUES(?,?,?)', (999, 1, 2))
            db.execute('INSERT INTO rank_entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)', (999, name, ident, ident, 0, ident, 1000, 1, 1, 0, 0, 1, target))
            for pid in (ident, other_id):
                db.execute('INSERT INTO match_history VALUES(?,?,?,?,?,?)', (pid, 'purge-match', 999, 1, 1, json.dumps(dict(roster=[json.loads(target)]))))
            db.execute('INSERT INTO multiplayer_matches(match_uuid,phase,state,arena,updated_ms) VALUES(?,?,?,?,?)', ('purge-match', 'finished', target, '{}', 1))
            db.execute('INSERT INTO admin_account_deleted_v1 VALUES(?,?,?,?,?)', (name, ident, 1, 1, 'old-soft-delete'))
            db.execute('INSERT INTO admin_account_operations_v1 VALUES(?,?,?,?,?,?,?,?)', ('old-op', 'test', 'delete', target, 'completed', target, 1, 1))
            db.execute('INSERT INTO _bb_seed_users VALUES(?)', (name,))
            db.execute('INSERT INTO settings VALUES(?,?)', (f'economy_v1:{ident}:receipt', target))
            db.execute('INSERT INTO settings VALUES(?,?)', ('unscoped-old-receipt', target))
            db.execute('INSERT INTO settings VALUES(?,?)', ('unrelated-currency', json.dumps(dict(currency=ident, note='prefix'+name+'suffix'))))
            other_state = db.execute('SELECT state FROM worlds WHERE profile_id=?', (other_id,)).fetchone()[0]
            state = json.loads(other_state)
            state['old_roster'] = [json.loads(target), dict(account_id=other_id, name=other)]
            db.execute('UPDATE worlds SET state=? WHERE profile_id=?', (json.dumps(state), other_id))
        key, body = self.prepare(name)
        with storage.connection() as db:
            self.assertIsNone(db.execute('SELECT 1 FROM admin_account_operations_v1 WHERE request_id=?', (body['intent']['request_id'],)).fetchone())
        self.execute(key, body)
        self.execute(key, body)  # same signed retry is safe without a persisted receipt
        with storage.connection() as db:
            for table, column in [('users', 'username'), ('sessions', 'username'), ('characters', 'username'), ('admin_account_deleted_v1', 'username'), ('_bb_seed_users', 'username')]:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM '+table+' WHERE '+column+'=?', (name,)).fetchone()[0], 0, table)
            for table in ('worlds', 'garage', 'rank_entries', 'world_boss_runs', 'world_boss_scores', 'world_boss_rewards', 'offline_mail_v1', 'offline_mail_send_v1'):
                self.assertEqual(db.execute('SELECT COUNT(*) FROM '+table+' WHERE profile_id=?', (ident,)).fetchone()[0], 0, table)
            for table in ('match_history', 'multiplayer_matches', 'admin_account_operations_v1', 'guild_applications', 'guild_invites'):
                self.assertEqual(db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0], 0, table)
            self.assertEqual(json.loads(db.execute('SELECT data FROM guilds WHERE id=?', (gid,)).fetchone()[0])['leader'], other_id)
            self.assertEqual(json.loads(db.execute('SELECT data FROM guild_teams WHERE id=?', (tid,)).fetchone()[0])['leader'], other_id)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM guild_members WHERE profile=?', (other_id,)).fetchone()[0], 1)
            state = json.loads(db.execute('SELECT state FROM worlds WHERE profile_id=?', (other_id,)).fetchone()[0])
            self.assertEqual(state.pop('old_roster'), [dict(account_id=other_id, name=other)])
            self.assertEqual(state, json.loads(other_state))
            self.assertIsNotNone(db.execute('SELECT 1 FROM settings WHERE name=?', ('unrelated-currency',)).fetchone())
            self.assertIsNone(db.execute('SELECT 1 FROM settings WHERE name=?', ('unscoped-old-receipt',)).fetchone())
        self.assertFalse(Store().login(name, 'fixture-password')['success'])
        new = Store().register(name, 'fixture-password', 'fixture-password')
        self.assertTrue(new['success'])
        self.assertGreater(new['profileId'], ident)
        with self.assertRaises(admin.AccountError):
            self.execute(key, body)  # old approval cannot delete the recreated name

    def test_rollback_and_online_guard_leave_every_record_unchanged(self):
        name, ident = self.create()
        key, body = self.prepare(name)
        with storage.connection() as db:
            before = dump(db)
        original = account_purge.purge
        def fail_after_deletes(*args):
            original(*args)
            raise RuntimeError('simulated failed transaction')
        with patch.object(account_purge, 'purge', side_effect=fail_after_deletes):
            with self.assertRaises(RuntimeError):
                self.execute(key, body)
        with storage.connection() as db:
            self.assertEqual(dump(db), before)
        lock = characters.acquire(ident)
        try:
            with self.assertRaises(admin.AccountError):
                self.execute(key, body)
        finally:
            lock.release()
        with patch('multiplayer_battle.service.contains_account', return_value=True):
            with self.assertRaises(admin.AccountError):
                self.execute(key, body)
        with storage.connection() as db:
            self.assertEqual(dump(db), before)

    def test_cancellation_and_missing_character_and_legacy_owner(self):
        name, ident = self.create()
        key, body = self.prepare(name)
        admin.cancel(body['intent']['request_id'])
        with self.assertRaises(admin.AccountError):
            self.execute(key, body)
        key, body = self.prepare(name)
        self.execute(key, body)
        with storage.connection(write=True) as db:
            db.execute('INSERT INTO users VALUES(?,?,?,?)', ('purge_empty', 'salt', 'invalid-hash', 1))
        key, body = self.prepare('purge_empty')
        self.execute(key, body)
        name, ident = self.create()
        # Emulate the old migration owner without touching the real local DB.
        with storage.connection(write=True) as db:
            db.execute('DELETE FROM garage WHERE profile_id=?', (ident,))
            db.execute('DELETE FROM characters WHERE profile_id=?', (ident,))
            db.execute('UPDATE worlds SET profile_id=? WHERE profile_id=?', (storage.PROFILE_ID, ident))
            state = json.loads(db.execute('SELECT state FROM worlds WHERE profile_id=?', (storage.PROFILE_ID,)).fetchone()[0])
            state['char_id'] = storage.PROFILE_ID
            db.execute('UPDATE worlds SET state=? WHERE profile_id=?', (json.dumps(state), storage.PROFILE_ID))
            db.execute('INSERT INTO characters VALUES(?,?)', (storage.PROFILE_ID, name))
            db.execute('UPDATE settings SET value=? WHERE name=?', (json.dumps(dict(state=state)), 'character_seed_v1'))
        key, body = self.prepare(name)
        self.execute(key, body)
        characters.initialize()  # anonymous starter survives removal of legacy owner
        self.create()


if __name__ == '__main__':
    unittest.main()
