"""Atomic physical account removal. No archive, tombstone or deletion receipt.

Only confirmation signatures travel to the browser. Existing administrative
receipts containing this identity are removed in the same transaction.
"""
import json
from contextlib import ExitStack

import account_lifecycle as lifecycle
import characters
import storage


WARNING = ('Xóa vĩnh viễn tài khoản, nhân vật, tank, tiền, vật phẩm, thư và lịch sử liên quan. '
           'Không chuyển sang bảng lưu trữ và không thể khôi phục từ game.')
IDENTITY_KEYS = frozenset(('profile_id', 'profileId', 'profile', 'char_id', 'account_id',
                          'accountId', 'acct_id', 'owner_id', 'ownerId', 'rank_owner_id',
                          'from_id', 'to_id', 'starter', 'leader', 'vice', 'char_oid'))


def references(value, username, ident, uuid=None):
    """Match typed identities, never arbitrary numbers or username substrings."""
    if isinstance(value, dict):
        for key, item in value.items():
            if ident is not None and (key == str(ident) or key in IDENTITY_KEYS and item in (ident, str(ident))):
                return True
            if key == 'username' and item == username or uuid and key == 'char_uuid' and item == uuid:
                return True
            if references(item, username, ident, uuid):
                return True
    elif isinstance(value, list):
        return any(references(item, username, ident, uuid) for item in value)
    return False


def _decode(value):
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return None


def _scrub(value, username, ident, uuid):
    if isinstance(value, dict):
        return {k: _scrub(v, username, ident, uuid) for k, v in value.items()
                if k != str(ident) and not (isinstance(v, dict) and _identity(v, username, ident, uuid))}
    if isinstance(value, list):
        return [_scrub(v, username, ident, uuid) for v in value
                if not (isinstance(v, dict) and _identity(v, username, ident, uuid))]
    return value


def _identity(value, username, ident, uuid):
    return any((ident is not None and k in IDENTITY_KEYS and v in (ident, str(ident)))
               or k == 'username' and v == username or uuid and k == 'char_uuid' and v == uuid
               for k, v in value.items())


def _remove_json_rows(db, table, keys, columns, username, ident, uuid):
    if not db.has_table(table):
        return
    # Table/column identifiers below are static, never supplied by a client.
    for row in db.direct('SELECT * FROM `' + table + '`').fetchall():
        if any(references(_decode(row[col]), username, ident, uuid) for col in columns):
            db.direct('DELETE FROM `' + table + '` WHERE ' + ' AND '.join('`'+k+'`=%s' for k in keys),
                      tuple(row[k] for k in keys))


def purge(db, record, request_id):
    """Caller holds username/profile/hub locks and a MySQL write transaction."""
    username, ident = record['username'], record['profile_id']
    uuid = (record['world'] or {}).get('char_uuid')
    membership = db.execute('SELECT guild FROM guild_members WHERE profile=?', (ident,)).fetchone() if ident is not None and db.has_table('guild_members') else None
    if db.has_table('guild_applications'):
        db.execute('DELETE FROM guild_applications WHERE inviter=?', (username,))
    if ident is not None:
        # An allocation counter is aggregate metadata, not an account copy.
        # Keep it across deletion even on engines caching TABLE STATUS results.
        sequence = db.execute('SELECT value FROM settings WHERE name=?', ('account_profile_sequence_v1',)).fetchone()
        db.execute('INSERT INTO settings(name,value) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value',
                   ('account_profile_sequence_v1', str(max(ident, int(sequence[0]) if sequence else 0))))
        for table, where in (
            ('offline_mail_send_v1', 'profile_id=?'), ('offline_mail_v1', 'profile_id=?'),
            ('guild_applications', 'profile=?'), ('guild_invites', 'profile=? OR starter=?'),
            ('guild_members', 'profile=?'),
            ('world_boss_runs', 'profile_id=?'), ('world_boss_scores', 'profile_id=?'),
            ('world_boss_rewards', 'profile_id=?'), ('rank_entries', 'profile_id=? OR owner_id=?'),
            ('match_history', 'profile_id=?'), ('garage', 'profile_id=?')):
            if db.has_table(table):
                db.execute('DELETE FROM ' + table + ' WHERE ' + where, (ident,) * where.count('?'))

        # Remove leadership references too; surviving members retain their guild
        # and balances. Empty guilds have no owner and can be removed completely.
        if db.has_table('guilds'):
            for row in db.execute('SELECT id,data FROM guilds').fetchall():
                data = json.loads(row['data'])
                if not (membership and membership[0] == row['id'] or ident in (data.get('leader'), data.get('vice'))):
                    continue
                members = [r[0] for r in db.execute('SELECT profile FROM guild_members WHERE guild=? ORDER BY profile', (row['id'],))]
                if not members:
                    db.execute('DELETE FROM guilds WHERE id=?', (row['id'],))
                    continue
                if data.get('leader') == ident:
                    data['leader'] = members[0]
                if data.get('vice') == ident or data.get('vice') == data.get('leader'):
                    data['vice'] = 0
                db.execute('UPDATE guilds SET data=? WHERE id=?', (json.dumps(data), row['id']))
            for row in db.execute('SELECT id,data FROM guild_teams').fetchall():
                data = json.loads(row['data'])
                if data.get('leader') == ident:
                    member = db.execute('SELECT profile FROM guild_members WHERE team=? ORDER BY profile LIMIT 1', (row['id'],)).fetchone()
                    data['leader'] = member[0] if member else 0
                    db.execute('UPDATE guild_teams SET data=? WHERE id=?', (json.dumps(data), row['id']))

    # Receipts/shared match records can contain an embedded copy of identity.
    for table, keys, columns in (
        ('admin_account_operations_v1', ('request_id',), ('public_json', 'result_json')),
        ('offline_mail_send_v1', ('request_id',), ('recipient',)),
        ('offline_mail_v1', ('id',), ('recipient', 'claim_receipt')),
        ('rank_entries', ('season_id', 'entry_key'), ('data',)),
        ('match_history', ('profile_id', 'match_uuid'), ('summary',)),
        ('multiplayer_matches', ('room_id',), ('state', 'arena'))):
        _remove_json_rows(db, table, keys, columns, username, ident, uuid)

    for row in db.execute('SELECT name,value FROM settings').fetchall():
        name = row['name']
        owned = ident is not None and str(ident) in name.split(':')
        if name == 'character_seed_v1':
            if references(_decode(row['value']), username, ident, uuid):
                # Use the checked anonymous factory template, never a fresh
                # snapshot of the account being removed.
                from mysql_bootstrap import load_seed
                settings = next(t for t in load_seed()['tables'] if t['name'] == 'settings')
                factory = next(r[1] for r in settings['rows'] if r[0] == name)
                db.execute('UPDATE settings SET value=? WHERE name=?', (factory, name))
            continue
        if owned or ident == storage.PROFILE_ID and name in storage.PERSONAL_SETTINGS or references(_decode(row['value']), username, ident, uuid):
            db.execute('DELETE FROM settings WHERE name=?', (name,))
    if db.has_table('admin_account_operations_v1'):
        db.execute('DELETE FROM admin_account_operations_v1 WHERE request_id=?', (request_id,))
    if db.has_table('admin_account_deleted_v1'):
        db.execute('DELETE FROM admin_account_deleted_v1 WHERE username=?', (username,))
    if db.has_table('_bb_seed_users'):
        db.execute('DELETE FROM _bb_seed_users WHERE username=?', (username,))
    db.execute('DELETE FROM sessions WHERE username=?', (username,))
    db.execute('DELETE FROM characters WHERE username=?', (username,))
    if ident is not None:
        db.execute('DELETE FROM worlds WHERE profile_id=?', (ident,))
    db.execute('DELETE FROM users WHERE username=?', (username,))


def preview(payload, key):
    import admin_accounts as admin
    with lifecycle.account_lock(payload['target']['username']), storage.connection() as db:
        _not_cancelled(db, payload['request_id'])
        record = admin._target(db, key, payload)
        admin._conditions(db, payload, record)
        summary = dict(request_id=payload['request_id'], status='prepared', action='delete',
                       label=admin.LABELS['delete'], account=admin._public(record, key), warnings=[WARNING])
    return summary, admin.fingerprint(key, payload)


def _not_cancelled(db, request_id):
    import admin_accounts as admin
    prior = admin._operation(db, request_id)
    if prior and prior['status'] == 'cancelled':
        raise admin.AccountError('account_operation_cancelled', 'Thao tác đã được hủy; chọn lại tài khoản.')


def execute(body, payload, key, proof_check):
    import admin_accounts as admin
    from multiplayer_rooms import HUB
    from multiplayer_battle import service
    username, ident = payload['target']['username'], payload['target']['profile_id']
    if not proof_check(body['preview_token'], admin.fingerprint(key, payload)):
        raise admin.AccountError('account_preview_required', 'Xác nhận hết hạn hoặc không thuộc phiên này. Chọn lại tài khoản.')
    if body.get('confirmation') != 'XOA ' + username:
        raise admin.AccountError('account_confirmation_required', 'Gõ đúng XOA và tên đăng nhập để xác nhận xóa vĩnh viễn.', status=400)
    with lifecycle.account_lock(username), ExitStack() as locks:
        if ident is not None:
            try:
                lock = characters.acquire(ident)
            except ValueError as exc:
                raise admin.AccountError('account_online', 'Đóng phiên game trước khi xóa tài khoản.') from exc
            locks.callback(lock.release)
            # Wait for the battle worker before taking HUB's lock: the worker
            # can call HUB while processing its last committed checkpoint.
            if service.contains_account(ident):
                raise admin.AccountError('account_in_progress', 'Trận chơi chung vẫn đang chạy. Kết thúc trận trước khi xóa.')
        with HUB._guard, storage.connection(write=True) as db:
            _not_cancelled(db, payload['request_id'])
            record = admin._record(db, username)
            if record is not None:
                record = admin._target(db, key, payload)  # stale/recreated identity must never be removed
                admin._conditions(db, payload, record, held=True)
                room = HUB._rooms.get(HUB._membership.get(ident))
                if room and room['phase'] != 'waiting':
                    raise admin.AccountError('account_in_progress', 'Rời phòng/chọn tank và kết thúc trận trước khi xóa.')
                uuid = (record['world'] or {}).get('char_uuid')
                # Finished snapshots in another player's world can embed this
                # identity. Lock those profiles too so a stale save cannot undo
                # the scrub. Nonblocking acquisition preserves profile→DB order.
                for row in db.execute('SELECT profile_id,state,arena FROM worlds WHERE profile_id<>?', (ident or 0,)).fetchall():
                    state, arena = _decode(row['state']), _decode(row['arena'])
                    if references(state, username, ident, uuid) or references(arena, username, ident, uuid):
                        try:
                            other_lock = characters.acquire(row['profile_id'])
                        except ValueError as exc:
                            raise admin.AccountError('account_related_online', 'Người chơi cùng trận còn mở game. Đóng phiên đó rồi thử xóa lại.') from exc
                        locks.callback(other_lock.release)
                        db.execute('UPDATE worlds SET state=?,arena=? WHERE profile_id=?',
                                   (json.dumps(_scrub(state, username, ident, uuid)),
                                    json.dumps(_scrub(arena, username, ident, uuid)) if arena is not None else None, row['profile_id']))
                purge(db, record, payload['request_id'])
            # Commit before changing memory; failed writes leave the room intact.
        if ident is not None:
            characters.invalidate_profile_sessions(ident)
            HUB.forget_account(ident)
    # Response only, never written back to a receipt/archive table.
    return dict(request_id=payload['request_id'], status='completed', action='delete',
                result=dict(operation='delete', account=dict(username=username, profile_id=ident),
                            message='Đã xóa vĩnh viễn tài khoản và dữ liệu liên quan.'))
