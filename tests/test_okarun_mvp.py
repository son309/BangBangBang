"""Exercise the authored kit, purchase transaction and unchanged legacy templates."""
import json
import secrets
import struct
import unittest
from auth_store import Store
import characters
import cosmetic_shop
import economy_actions
import normal_shop
import storage
from battle_runtime import BattleArena
from combat_data import table_row
from mysql_support import MySQLFixture
from okarun_data import TANK_ID

class OkarunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = MySQLFixture()
        characters.initialize()

    @classmethod
    def tearDownClass(cls):
        cls.fixture.close()

    def create(self):
        reply = Store().register('okarun_' + secrets.token_hex(5), 'fixture-secret-123', 'fixture-secret-123')
        self.assertTrue(reply['success'])
        with storage.for_profile(reply['profileId']):
            state, _ = storage.load_world()
        return state

    def arena(self):
        state = self.create()
        state.update(tank_id=TANK_ID, tank_level=1, tank_strength=0, tank_ext=9901)
        state['battle'] = {'scene_id':1}
        state['room'] = dict(map_id=101, camp=1)
        state['bot'] = dict(acct_id=999, name='Training', tank_id=10000001, tank_level=1, tank_ext=123, human=False)
        arena = BattleArena(state, clock=lambda:100000)
        arena.pending.clear()
        arena.player.position = (444, 612)
        arena.bot.position = (524, 612)
        return arena

    def test_catalog_is_additive_and_never_grants_a_tank_on_registration(self):
        from sixcube_server import load_tank_database
        from battle_entry import self_snapshot_packets
        self.assertEqual(load_tank_database()[str(TANK_ID)]['external_id'],9901)
        self.assertEqual(table_row('TankUpTemplate_table.xml', nTankId=10000001, nLevel=1)['iHp'], '2325')
        self.assertEqual(table_row('TankUpTemplate_table.xml', nTankId=TANK_ID, nLevel=1)['nExternal'], '9901')
        for level in range(1,7):
            self.assertEqual(table_row('TankUpTemplate_table.xml',nTankId=TANK_ID,nLevel=level)['iSpeed'],'205')
        state = self.create()
        with storage.for_profile(state['char_id']):
            self.assertEqual([t['tank_id'] for t in storage.garage()], [10000001])
            state.update(tank_id=TANK_ID,tank_level=1,tank_strength=0,tank_ext=9901)
            state['room']=dict(map_id=101,camp=1)
            state['battle']=dict(scene_id=1)
            self.assertTrue(self_snapshot_packets(state))

    def test_melee_range_cooldown_and_server_owned_origin(self):
        arena=self.arena();actor,target=arena.player,arena.bot
        before=target.hp
        self.assertTrue(actor.cast(0,(9999,9999),(600,612),0,100000))
        self.assertLess(target.hp,before)
        after=target.hp
        self.assertEqual(actor.cast(0,actor.position,(600,612),0,100001),[])
        self.assertEqual(target.hp,after)
        target.position=(900,612)
        actor.cast(0,target.position,(1000,612),0,101000)
        self.assertEqual(target.hp,after)

    def test_dash_is_bounded_clipped_and_does_not_hit_allies(self):
        arena=self.arena();actor,target=arena.player,arena.bot
        before=target.hp
        actor.cast(1,(0,0),(10000,612),0,100000)
        motion=actor.motion
        self.assertLessEqual(((motion[1][0]-motion[0][0])**2+(motion[1][1]-motion[0][1])**2)**.5,341)
        self.assertTrue(arena.geometry.can_walk_to(motion[1]))
        target.camp=actor.camp
        actor._event(100240,'okarun_dash',(dict(generation=actor.generation,motion=motion,power=actor.combat_stat('iAttack',100000)),))
        self.assertEqual(target.hp,before)

    def test_shield_and_transformation_expire(self):
        arena=self.arena();actor=arena.player
        speed,interval=actor._speed(100000),actor.fire_interval(100000)
        actor.cast(2,actor.position,actor.position,0,100000)
        self.assertTrue(actor.shields)
        self.assertTrue(all(s.expires_ms==104000 for s in actor.shields))
        actor.cast(10,actor.position,actor.position,0,100000)
        self.assertGreater(actor._speed(100001),speed)
        self.assertLess(actor.fire_interval(100001),interval)
        self.assertEqual(actor._speed(106001),speed)
        self.assertEqual(actor.fire_interval(106001),interval)
        self.assertEqual(actor.cast(10,actor.position,actor.position,0,106001),[])

    def test_dash_and_burst_restore_after_reconnect(self):
        from battle_persistence import dump_arena,restore_arena
        arena=self.arena();actor=arena.player
        actor.cast(10,actor.position,actor.position,0,100000)
        actor.cast(1,actor.position,(600,612),0,100000)
        before=arena.bot.hp
        saved=dump_arena(arena,100000)
        restored=restore_arena(arena.state,saved,clock=lambda:200000)
        self.assertTrue(restored.player.has_buff(990402,200001))
        self.assertEqual(restored.player.motion[3],200240)
        restored.tick(200240)
        self.assertIsNone(restored.player.motion)
        self.assertLess(restored.bot.hp,before)
        after=restored.bot.hp
        restored.tick(200241)
        self.assertEqual(restored.bot.hp,after)
        self.assertFalse(restored.player.has_buff(990402,206001))

    def test_shop_debits_once_and_garage_survives_reconnect(self):
        state=self.create();context=economy_actions.session()
        intent=dict(kind='buy',goods_id=99000901,payment='primary',quantity=1)
        def call(action,proof=None):
            request=dict(v=1,request_id=secrets.token_hex(8),operation_id='okarun-purchase',action=action,intent=intent)
            if proof:request['proof']=proof
            raw=json.dumps(request).encode()
            packets,error=normal_shop.apply(state,struct.pack('<H',len(raw))+raw,db,context)
            self.assertIsNone(error)
            response=json.loads(packets[-1][1][2:])
            self.assertTrue(response['ok'],response)
            return response
        with storage.for_profile(state['char_id']),storage.connection(write=True) as db:
            wallet=cosmetic_shop.snapshot(db);wallet['currency'][1]=1500
            cosmetic_shop._set(db,cosmetic_shop.PROFILE,wallet);db.commit()
            preview=call('preview')
            call('apply',preview['proof'])
            call('apply',preview['proof'])
            self.assertEqual(cosmetic_shop.snapshot(db)['currency'][1],500)
        with storage.for_profile(state['char_id']):
            tanks=[t for t in storage.garage() if t['tank_id']==TANK_ID]
            self.assertEqual(len(tanks),1)
            self.assertEqual(tanks[0]['level'],1)

if __name__=='__main__':unittest.main()
