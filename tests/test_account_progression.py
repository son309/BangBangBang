"""Beginner ownership and atomic, replay-safe progress on disposable MySQL."""
import json
import secrets
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import account_progression as progression
from auth_store import Store
import characters
import cosmetic_shop
import inventory
import pve_progress
import ranked_matches
import storage
from mysql_support import MySQLFixture, dump


class BeginnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = MySQLFixture()
        characters.initialize()

    @classmethod
    def tearDownClass(cls):
        cls.fixture.close()

    def create(self):
        name = 'beginner_' + secrets.token_hex(5)
        password = secrets.token_urlsafe(16)
        reply = Store().register(name, password, password)
        self.assertTrue(reply['success'])
        with storage.for_profile(reply['profileId']):
            state, _ = storage.load_world()
        return state

    def arena(self, map_id=19, won=True):
        return SimpleNamespace(geometry=SimpleNamespace(id=map_id), pk=dict(finished=True, winner=1 if won else 2))

    def battle(self, state, *, solo=False):
        state['battle'] = {'pve_run' if solo else 'match_uuid': secrets.token_hex(12)}
        state['room'] = dict(mode=1 if solo else 3, map_id=201 if solo else 19)

    def test_new_account_has_only_native_level_one_starter_and_no_demo_benefits(self):
        state = self.create()
        ident = state['char_id']
        self.assertEqual((state['level'], state['exp'], state['vip_level'], state['tank_level'], state['tank_strength']), (1, 0, 0, 1, 0))
        with storage.for_profile(ident), storage.connection() as db:
            tanks = storage.garage()
            self.assertEqual(len(tanks), 1)
            self.assertEqual((tanks[0]['tank_id'], tanks[0]['level'], tanks[0]['external_id']), (10000001, 1, 123))
            self.assertEqual(cosmetic_shop.snapshot(db)['currency'], [0]*6)
            self.assertFalse(inventory.load(db)['6'])
            self.assertEqual(pve_progress.profile(db)['clears'], 0)
            self.assertTrue(pve_progress.unlocked(pve_progress.profile(db), 201))
            self.assertFalse(pve_progress.unlocked(pve_progress.profile(db), 204))
            packets = progression.packets(db, state)
            body = packets[0][1]
            self.assertEqual(packets[0][0], 1016)
            self.assertEqual(body[5], 1)
            self.assertEqual(struct.unpack_from('<I', body, 6)[0], 0)
            self.assertEqual(struct.unpack_from('<i', body, 10)[0], 0)
            self.assertEqual(struct.unpack_from('<h', body, 76)[0], 20)
            self.assertEqual(body[120], 0)

    def test_native_exp_thresholds_rewards_relogin_and_duplicate_settlement(self):
        state = self.create()
        ident = state['char_id']
        for _ in range(6):
            self.battle(state)
            with storage.for_profile(ident), storage.connection() as db:
                result = storage.save_world(state, None, db=db, before_write=lambda connection: progression.award(connection, state, self.arena()))
                self.assertEqual(result['exp'], 60)
        self.assertEqual((state['level'], state['exp']), (2, 10))
        with storage.for_profile(ident), storage.connection() as db:
            stored, _ = storage.load_world()
            self.assertEqual((stored['level'], stored['exp']), (2, 10))
            before = dump(db)
            self.assertIsNone(storage.save_world(state, None, db=db, before_write=lambda connection: progression.award(connection, state, self.arena())))
            self.assertEqual(cosmetic_shop.snapshot(db)['currency'][1], 6*181)
            after = dump(db)
            before.pop('worlds');after.pop('worlds')  # A normal checkpoint refreshes updated_ms.
            self.assertEqual(after, before)
            packet = progression.packets(db, state)[0][1]
            self.assertEqual(packet[5], 2)
            self.assertEqual(struct.unpack_from('<i', packet, 10)[0], 10)

    def test_pve_award_rolls_back_state_wallet_and_receipt_together(self):
        state = self.create()
        self.battle(state, solo=True)
        ident = state['char_id']
        with storage.for_profile(ident), storage.connection() as db:
            before = dump(db)
            commit = db.commit
            with patch.object(db, 'commit', side_effect=RuntimeError('simulated commit failure')):
                with self.assertRaises(RuntimeError):
                    storage.save_world(state, None, db=db, before_write=lambda connection: progression.award(connection, state, self.arena(201), solo=True))
            self.assertEqual((state['level'], state['exp']), (1, 0))
            self.assertEqual(dump(db), before)
            result = storage.save_world(state, None, db=db, before_write=lambda connection: progression.award(connection, state, self.arena(201), solo=True))
            self.assertEqual((result['exp'], result['golden']), (165, 500))
            self.assertEqual(storage.load_world()[0]['exp'], 165)

    def test_old_son_world_and_training_and_losses_are_not_reset_or_granted(self):
        state = self.create()
        ident = state['char_id']
        self.battle(state)
        state.pop('progression_version')
        state.update(name='son', level=36, tank_level=5)
        with storage.for_profile(ident), storage.connection(write=True) as db:
            before = dump(db)
            self.assertIsNone(progression.award(db, state, self.arena()))
            self.assertEqual(dump(db), before)
            self.assertEqual((state['name'], state['level'], state['tank_level']), ('son', 36, 5))
            state['progression_version'] = 1
            state['room']['tank_test'] = True
            self.assertIsNone(progression.award(db, state, self.arena()))
            self.battle(state, solo=True)
            self.assertIsNone(progression.award(db, state, self.arena(201, won=False), solo=True))
            state['battle']['forfeit'] = True
            self.assertIsNone(progression.award(db, state, self.arena()))
            self.assertEqual(dump(db), before)

    def test_level_cap_and_multiple_levels_follow_installed_data(self):
        state = self.create()
        state.update(level=39, exp=1983790)
        self.battle(state)
        with storage.for_profile(state['char_id']), storage.connection(write=True) as db:
            progression.award(db, state, self.arena())
            self.assertEqual((state['level'], state['exp']), (40, 0))

    def test_pvp_settlement_persists_reward_with_history_and_retries_once(self):
        state = self.create()
        self.battle(state)
        state['battle']['match_started_at'] = 1
        arena = self.arena()
        actor = SimpleNamespace(id=1, camp=1, info=dict(acct_id=state['char_id'], name=state['name'], tank_id=state['tank_id'], human=True))
        arena.player = actor
        arena.actors = {1: actor}
        arena.pk.update(stats={1: [0]*21}, scores={1: 25, 2: 0}, elapsed=240)
        with storage.for_profile(state['char_id']), storage.connection() as db:
            ranked_matches.checkpoint(state, arena, None, db)
            self.assertEqual(state['exp'], 60)
            self.assertTrue(state['battle']['completed_recorded'])
            self.assertEqual(storage.load_world()[0]['exp'], 60)
            ranked_matches.checkpoint(state, arena, None, db)
            self.assertEqual(state['exp'], 60)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM match_history WHERE profile_id=?', (state['char_id'],)).fetchone()[0], 1)
            self.assertEqual(cosmetic_shop.snapshot(db)['currency'][1], 181)

    def test_shared_worker_projects_committed_level_back_to_gate(self):
        from multiplayer_battle import BattleService
        service = BattleService()
        service.membership[123] = 9
        service.matches[9] = SimpleNamespace(states={123: dict(level=2, exp=10, room=None, battle=None)})
        projected = service._snapshot_state(123)
        self.assertEqual((projected['level'], projected['exp']), (2, 10))


if __name__ == '__main__':
    unittest.main()
