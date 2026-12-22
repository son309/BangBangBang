"""Exercise account creation and durable separation on a disposable SQLite copy."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))
import auth_store
import characters
import cosmetic_shop
import inventory
import player_settings
import pve_progress
import storage


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / 'game.sqlite3'
        source, dest = sqlite3.connect(ROOT / 'data/bangbang.sqlite3'), sqlite3.connect(self.db)
        source.backup(dest); source.close(); dest.close()
        self.old = os.environ.get('BB_DATABASE')
        os.environ['BB_DATABASE'] = str(self.db)
        characters.initialize()
        self.store = auth_store.Store()

    def tearDown(self):
        if self.old is None: os.environ.pop('BB_DATABASE', None)
        else: os.environ['BB_DATABASE'] = self.old
        self.temp.cleanup()

    def register(self, name):
        return self.store.register(name, 'test-password-3498', 'test-password-3498')

    def test_registration_validation_duplicate_and_login(self):
        self.assertFalse(self.store.login('reg_missing', 'password-123')['success'])
        with storage.connection() as db:
            self.assertIsNone(db.execute('SELECT 1 FROM users WHERE username=?', ('reg_missing',)).fetchone())
        for name, password, confirmation in [('a!', 'secret12','secret12'), ('valid_name','short','short'),
                                               ('valid_name','secret12','different')]:
            self.assertFalse(self.store.register(name,password,confirmation)['success'])
        result = self.register('reg_alice')
        self.assertTrue(result['success'])
        self.assertEqual(self.store.session_from_cookie(result['cookie'])['username'], 'reg_alice')
        self.assertFalse(self.register('reg_alice')['success'])
        self.assertFalse(self.store.login('reg_alice', 'wrong-password')['success'])
        self.assertTrue(auth_store.Store().login('reg_alice', 'test-password-3498')['success'])
        with storage.connection() as db:
            row = db.execute('SELECT salt,pw FROM users WHERE username=?', ('reg_alice',)).fetchone()
            self.assertTrue(row['pw'].startswith('pbkdf2_sha256$'))
            self.assertNotIn('test-password', row['pw'])
        self.store.logout_cookie(result['cookie'])
        self.assertIsNone(self.store.session_from_cookie(result['cookie']))

    def test_registration_rolls_back_when_character_creation_fails(self):
        with patch('characters.for_username', side_effect=RuntimeError('test setup failure')):
            with self.assertRaises(RuntimeError): self.register('reg_atomic')
        with storage.connection() as db:
            self.assertIsNone(db.execute('SELECT 1 FROM users WHERE username=?', ('reg_atomic',)).fetchone())

    def test_concurrent_duplicate_registration_creates_one_character(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.register('reg_concurrent'), range(2)))
        self.assertEqual(sum(bool(r['success']) for r in results), 1)
        with storage.connection() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM characters WHERE username=?', ('reg_concurrent',)).fetchone()[0], 1)

    def test_existing_password_and_progress_remain_compatible(self):
        name, password, salt = 'reg_legacy', 'existing-password-832', secrets.token_hex(8)
        with storage.connection(write=True) as db:
            db.execute('INSERT INTO users VALUES (?,?,?,?)', (name,salt,auth_store.hash_pw(password,salt),1))
        ident = characters.for_username(name)
        with storage.for_profile(ident), storage.connection(write=True) as db:
            profile = cosmetic_shop._get(db, 'cosmetic_shop_profile');profile['currency'][0] = 54321
            cosmetic_shop._set(db, 'cosmetic_shop_profile', profile)
        self.assertTrue(self.store.login(name, password)['success'])
        self.assertFalse(self.register(name)['success'])
        self.assertEqual(characters.for_username(name), ident)
        with storage.for_profile(ident):
            self.assertEqual(cosmetic_shop.snapshot()['currency'][0], 54321)

    def test_two_accounts_keep_independent_persistent_progress(self):
        a, b = self.register('reg_progress_a'), self.register('reg_progress_b')
        self.assertNotEqual(a['profileId'], b['profileId'])
        self.assertIsNone(self.store.session_from_token(a['loginToken'], expected_username='reg_progress_b'))
        ids = [a['profileId'], b['profileId']]
        original = []
        for ident in ids:
            with storage.for_profile(ident), storage.connection() as db:
                state, arena = storage.load_world()
                original.append(dict(world=state, garage=storage.garage(), currency=cosmetic_shop.snapshot(db)['currency'],
                                     inventory=inventory.load(db), pve=pve_progress.profile(db)))
        self.assertNotEqual(original[0]['world']['char_uuid'], original[1]['world']['char_uuid'])
        self.assertTrue(set(t['uuid'] for t in original[0]['garage']).isdisjoint(t['uuid'] for t in original[1]['garage']))
        with storage.for_profile(ids[0]), storage.connection(write=True) as db:
            wallet=cosmetic_shop._get(db,'cosmetic_shop_profile'); wallet['currency'][0]+=123
            cosmetic_shop._set(db,'cosmetic_shop_profile',wallet)
            bag=inventory.load(db);bag['10'].append({'uuid':'only-account-a','count':7});inventory.save(bag,db)
            progress=pve_progress.profile(db);progress['clears']=3;cosmetic_shop._set(db,'pve_progress',progress)
            state=original[0]['world'];state['exp']=98765
            db.execute('UPDATE worlds SET state=? WHERE profile_id=?',(json.dumps(state),ids[0]))
            tank=original[0]['garage'][0];tank['exp']=87654
            db.execute('UPDATE garage SET data=? WHERE profile_id=? AND uuid=?',(json.dumps(tank),ids[0],tank['uuid']))
        with storage.for_profile(ids[0]):
            player_settings.save(79, (7).to_bytes(4,'little'))
        with storage.for_profile(ids[1]), storage.connection() as db:
            self.assertEqual(storage.load_world()[0],original[1]['world'])
            self.assertEqual(storage.garage(),original[1]['garage'])
            self.assertEqual(cosmetic_shop.snapshot(db)['currency'],original[1]['currency'])
            self.assertEqual(inventory.load(db),original[1]['inventory'])
            self.assertEqual(pve_progress.profile(db),original[1]['pve'])
            self.assertIsNone(db.execute('SELECT value FROM settings WHERE name=?',(player_settings.key(79),)).fetchone())
        # A fresh Python process reads the same account IDs and saved balances.
        script='''import characters,storage,cosmetic_shop,json
ids=[characters.for_username(n) for n in ('reg_progress_a','reg_progress_b')]
values=[]
for ident in ids:
 with storage.for_profile(ident): values.append(cosmetic_shop.snapshot()['currency'][0])
print(json.dumps([ids,values]))'''
        env=os.environ.copy();env['PYTHONPATH']=str(ROOT/'server')
        ids_after, balances=json.loads(subprocess.check_output([sys.executable,'-c',script],env=env))
        self.assertEqual(ids_after,ids)
        self.assertEqual(balances,[original[0]['currency'][0]+123,original[1]['currency'][0]])
        with storage.for_profile(ids[0]), storage.connection() as db:
            self.assertEqual(storage.load_world()[0]['exp'],98765)
            self.assertEqual(storage.garage()[0]['exp'],87654)
            self.assertEqual(pve_progress.profile(db)['clears'],3)
            self.assertEqual(inventory.load(db)['10'][-1]['uuid'],'only-account-a')


if __name__ == '__main__': unittest.main()
