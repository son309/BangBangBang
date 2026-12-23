"""Small account lifecycle guards shared by HTTP auth and local administration.

No database writes at import/login.  Administration creates its own tables only
when explicitly enabled.  Old installations without those tables retain their
existing login semantics.  Account locks never replace MySQL transactions.
"""
from contextlib import contextmanager
import threading

import storage

_guard = threading.Lock()
_locks = {}


@contextmanager
def account_lock(username, path=None):
    key = (str(path or storage.database_path()), str(username))
    with _guard:
        lock = _locks.setdefault(key, threading.RLock())
    with lock:
        yield


def has_table(db, name):
    return db.has_table(name)


def blocked(db, username):
    if not has_table(db, 'admin_account_deleted_v1'):
        return False
    return db.execute('SELECT 1 FROM admin_account_deleted_v1 WHERE username=? AND deleted=1',
                      (username,)).fetchone() is not None


def valid_user(db, username):
    return not blocked(db, username) and db.execute('SELECT 1 FROM users WHERE username=?',
                                                   (username,)).fetchone() is not None


def next_profile_id(db):
    greatest = max(storage.PROFILE_ID, int(db.execute('SELECT COALESCE(MAX(profile_id),0) FROM worlds').fetchone()[0]))
    # DELETE must not make the last player's ID reusable: old packets/links
    # must never address a newly registered account with that same ID.
    row = db.direct("SHOW TABLE STATUS LIKE 'worlds'").fetchone()
    greatest = max(greatest, int(row['Auto_increment'] or 1) - 1)
    sequence = db.execute('SELECT value FROM settings WHERE name=?', ('account_profile_sequence_v1',)).fetchone()
    if sequence:
        greatest = max(greatest, int(sequence[0]))
    if has_table(db, 'admin_account_deleted_v1'):
        greatest = max(greatest, int(db.execute(
            'SELECT COALESCE(MAX(profile_id),0) FROM admin_account_deleted_v1').fetchone()[0]))
    if greatest >= 0xffffffff:
        raise ValueError('Đã đạt giới hạn mã nhân vật; chưa tạo nhân vật mới.')
    db.execute('INSERT INTO settings(name,value) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value',
               ('account_profile_sequence_v1', str(greatest + 1)))
    return greatest + 1
