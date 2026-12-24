"""New-player progression using installed native level, tank and reward tables.

Only newly created characters carry VERSION. Existing worlds are never reset.
Reward receipts, wallet and world changes share the settlement transaction.
"""
import json
import struct
import time
from decimal import Decimal

import storage

VERSION = 1
STARTER_TANK = 10000001  # Native Iron Man, minimum tank level 1.
MAX_LEVEL = 40


def rows(db, filename):
    source = db.execute('SELECT sql_table FROM template_sources WHERE filename=?', (filename,)).fetchone()
    if source is None:
        raise ValueError('Missing progression table: ' + filename)
    return [dict(r) for r in db.execute('SELECT * FROM ' + storage.quote(source[0]) + ' ORDER BY _ordinal')]


def level_row(db, level):
    return next(r for r in rows(db, 'CharLevelTemplate_table.xml') if int(r.get('nLevel') or 0) == level)


def starter(db, seed):
    """Build ownership from native templates; no demo VIP/skins/currency."""
    from copy import deepcopy
    tank = deepcopy(next(t for t in seed['tanks'] if t['tank_id'] == STARTER_TANK))
    source = next(r for r in rows(db, 'TankUpTemplate_table.xml')
                  if int(r.get('nTankId') or 0) == STARTER_TANK and int(r.get('nLevel') or 0) == 1)
    tank.update(level=1, n_exp=0, ext_flag=2, stth_level=0, stth_count=0,
                external_id=int(source['nExternal']), halo_id=0, skin_frame_type=0,
                cont_type=0, cash_hire=0, coin_hire=0, exist_time=0,
                own_time=int(time.time()), com_skill_id=0, crystal_scheme_id=0,
                tal_page_uuid='', prof_val=0, battle_gains=0, war_count=0, week_war_count=0)
    state = deepcopy(seed['state'])
    state.update(progression_version=VERSION, level=1, exp=0, vip_level=0,
                 tank_id=STARTER_TANK, tank_level=1, tank_ext=int(source['nExternal']),
                 tank_strength=0, halo_id=0, skin_frame_type=0,
                 bots=[], created_at=int(time.time()), char_vip_time=0,
                 char_vippoint=0, char_super_vip_time=0)
    tank_rows = rows(db, 'TankUpTemplate_table.xml')
    for key in ('bot', 'ally_bot'):
        bot = state.get(key)
        if bot:
            native = next(r for r in tank_rows if int(r.get('nTankId') or 0) == bot['tank_id'] and int(r.get('nLevel') or 0) == 1)
            bot.update(tank_level=1, tank_ext=int(native['nExternal']), hp=int(native['iHp']), max_hp=int(native['iHp']))
    return dict(state=state, tanks=[tank], skins=[], currency=[0]*6)


def award(db, state, arena, *, solo=False):
    if state.get('progression_version') != VERSION or not arena.pk.get('finished'):
        return None
    if not db.in_transaction:
        raise RuntimeError('Account rewards require the settlement transaction')
    battle = state.get('battle') or {}
    room = state.get('room') or {}
    if battle.get('forfeit') or room.get('tank_test') or arena.geometry.id == 101:
        return None
    if solo and arena.pk.get('winner') != 1:
        return None
    run = battle.get('pve_run' if solo else 'match_uuid')
    if not isinstance(run, str) or not run or len(run) > 128:
        raise ValueError('Missing trusted settlement identity')
    ident = state['char_id']
    receipt_key = f'account_xp:{ident}:{"pve" if solo else "pvp"}:{run}'
    if db.execute('SELECT 1 FROM settings WHERE name=?', (receipt_key,)).fetchone():
        return None
    if solo:
        # The installed solo-settlement row supplies the baseline clear reward.
        reward = next(r for r in rows(db, 'DailyBattleSettleTemplate_table.xml')
                      if int(r.get('nSettleType') or 0) == 1 and int(r.get('nCount') or 0) == 1)
        exp, golden = int(reward['nExp']), int(reward['nGolden'])
    else:
        reward = next(r for r in rows(db, 'MapTemplate_table.xml') if int(r.get('nMapId') or 0) == arena.geometry.id)
        exp, golden = int(Decimal(reward.get('fExp') or '0')), int(reward.get('iGolden') or 0)
    if exp <= 0 and golden <= 0:
        return None  # Training/test maps with no native rewards grant nothing.
    level, current = int(state['level']), int(state.get('exp', 0)) + max(0, exp)
    before = level
    while level < MAX_LEVEL:
        needed = int(level_row(db, level)['iNeedExp'])
        if needed <= 0 or current < needed:
            break
        current -= needed
        level += 1
    if level == MAX_LEVEL:
        current = 0
    wallet_key = storage.setting_key('cosmetic_shop_profile', ident)
    wallet = json.loads(db.execute('SELECT value FROM settings WHERE name=?', (wallet_key,)).fetchone()[0])
    wallet['currency'][1] = min(0x7fffffff, wallet['currency'][1] + max(0, golden))
    db.execute('UPDATE settings SET value=? WHERE name=?', (json.dumps(wallet), wallet_key))
    if level != before:
        stamina_key = storage.setting_key('pve_stamina', ident)
        stamina = json.loads(db.execute('SELECT value FROM settings WHERE name=?', (stamina_key,)).fetchone()[0])
        stamina['thew'] = max(stamina['thew'], int(level_row(db, level)['iThew']))
        db.execute('UPDATE settings SET value=? WHERE name=?', (json.dumps(stamina), stamina_key))
    state.update(level=level, exp=current)
    result = dict(exp=max(0, exp), golden=max(0, golden), old_level=before, level=level, remaining_exp=current)
    db.execute('INSERT INTO settings(name,value) VALUES(?,?)', (receipt_key, json.dumps(result)))
    return result


def packets(db, state):
    """Refresh the existing native character model after a committed reward."""
    if state.get('progression_version') != VERSION:
        return []
    import characters
    import cosmetic_shop
    import military_rank
    import pve_stamina
    with storage.for_profile(state['char_id']):
        for row in db.execute('SELECT frame FROM lobby_frames ORDER BY ordinal'):
            frame = bytes(row[0])
            if struct.unpack_from('<H', frame, 2)[0] == 1016:
                body = cosmetic_shop.login_payload(1016, frame[8:], cosmetic_shop.snapshot(db))
                body = military_rank.login_payload(body, military_rank.stars(db))
                body = pve_stamina.login_payload(body, pve_stamina.snapshot(db))
                return [(1016, characters.login_payload(1016, body, state))]
    raise ValueError('Missing native character packet')
