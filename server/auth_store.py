"""Explicit registration and compatible login, persisted transactionally in SQLite."""
import hashlib
import re
import secrets
import time
from storage import connection
from account_lifecycle import account_lock, blocked, valid_user


def hash_pw(password, salt):
    return hashlib.sha256((salt+password).encode('utf-8')).hexdigest()


PASSWORD_ITERATIONS = 600_000


def new_password_hash(password, salt):
    digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('ascii'), PASSWORD_ITERATIONS).hex()
    return f'pbkdf2_sha256${PASSWORD_ITERATIONS}${digest}'


def verify_password(password, salt, encoded):
    if encoded.startswith('pbkdf2_sha256$'):
        try:
            _, iterations, expected = encoded.split('$')
            rounds = int(iterations)
            if not 1 <= rounds <= 2_000_000:
                return False
            actual = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('ascii'), rounds).hex()
        except (ValueError, UnicodeError):
            return False
    else:
        expected, actual = encoded, hash_pw(password, salt)
    return secrets.compare_digest(actual, expected)


class Store:
    def __init__(self, path=None):
        self.path = path

    def _mint(self, db, username):
        if not valid_user(db, username):
            return None, None
        token,cookie = secrets.token_hex(16),secrets.token_hex(16)
        db.execute('INSERT INTO sessions VALUES (?,?,?,?)',(token,username,cookie,time.time()+300))
        return token,cookie

    def login(self, username, password):
        username = username.strip()
        # Explicit local test account requested by the owner. It still has a
        # stored salted password and follows the same session/identity checks.
        # Other accounts retain the existing registration/login length policy.
        local_test = username == '1' and len(password) >= 1
        if not local_test and (not 3<=len(username)<=32 or len(password)<6):
            return {'success':False,'message':'Tài khoản 3–32 ký tự, mật khẩu ≥ 6.'}
        with account_lock(username, self.path), connection(self.path,write=True) as db:
            if blocked(db, username):
                return {'success':False,'message':'Tài khoản đã bị xóa. Liên hệ quản trị local.'}
            user = db.execute('SELECT salt,pw FROM users WHERE username=?',(username,)).fetchone()
            if user is None or not verify_password(password, user['salt'], user['pw']):
                return {'success':False,'message':'Sai tài khoản hoặc mật khẩu. Nếu chưa có tài khoản, hãy chọn Đăng ký.'}
            token,cookie = self._mint(db,username)
        return dict(success=True,username=username,loginToken=token,cookie=cookie)

    def register(self, username, password, confirm_password):
        username = username.strip()
        if not re.fullmatch(r'[A-Za-z0-9_]{3,32}', username):
            return {'success':False,'message':'Tài khoản gồm 3–32 chữ cái, số hoặc dấu gạch dưới.'}
        if not 6 <= len(password) <= 128:
            return {'success':False,'message':'Mật khẩu cần từ 6 đến 128 ký tự.'}
        if password != confirm_password:
            return {'success':False,'message':'Mật khẩu nhập lại không khớp.'}
        salt = secrets.token_hex(16)
        encoded = new_password_hash(password, salt)
        with account_lock(username, self.path), connection(self.path, write=True) as db:
            if blocked(db, username) or db.execute('SELECT 1 FROM users WHERE username=?', (username,)).fetchone():
                return {'success':False,'message':'Tên tài khoản đã được sử dụng. Hãy chọn tên khác.'}
            db.execute('INSERT INTO users VALUES (?,?,?,?)', (username, salt, encoded, int(time.time())))
            import characters
            ident = characters.for_username(username, db)
            token, cookie = self._mint(db, username)
        return dict(success=True, username=username, profileId=ident, loginToken=token, cookie=cookie)

    def _session(self, field, value, lifetime, expected_username=None):
        if not value:
            return None
        # Resolve the username first, then re-read under the same account lock
        # as resets/deletion.  Never revive a session revoked between the reads.
        with connection(self.path) as db:
            candidate = db.execute(f'SELECT username FROM sessions WHERE {field}=? LIMIT 1', (value,)).fetchone()
        if candidate is None or expected_username is not None and candidate['username'] != expected_username:
            return None
        with account_lock(candidate['username'], self.path), connection(self.path,write=True) as db:
            row = db.execute(f'SELECT * FROM sessions WHERE {field}=? AND exp>=? LIMIT 1',
                             (value,time.time())).fetchone()
            if row is None or not valid_user(db, row['username']):
                return None
            exp = time.time()+lifetime
            db.execute('UPDATE sessions SET exp=? WHERE token=?',(exp,row['token']))
            return dict(username=row['username'],cookie=row['cookie'],exp=exp)

    def session_from_token(self, token, expected_username=None):
        return self._session('token',token,300,expected_username)

    def session_from_cookie(self, cookie):
        return self._session('cookie',cookie,3600)

    def mint_flash_token(self, username):
        with account_lock(username, self.path), connection(self.path,write=True) as db:
            return self._mint(db,username)[0]

    def refresh_from_cookie(self, cookie):
        """Revalidate the source cookie and mint AUTH atomically with resets.

        A prior session_from_cookie result is not an authorization to mint:
        an administrator may have reset the password since that lookup.
        """
        if not cookie:
            return None
        with connection(self.path) as db:
            candidate = db.execute('SELECT username FROM sessions WHERE cookie=? LIMIT 1', (cookie,)).fetchone()
        if candidate is None:
            return None
        with account_lock(candidate['username'], self.path), connection(self.path,write=True) as db:
            row = db.execute('SELECT username,token FROM sessions WHERE cookie=? AND exp>=? LIMIT 1',
                             (cookie,time.time())).fetchone()
            if row is None or not valid_user(db,row['username']):
                return None
            db.execute('UPDATE sessions SET exp=? WHERE token=?', (time.time()+3600,row['token']))
            token = self._mint(db,row['username'])[0]
            return dict(success=True,username=row['username'],loginToken=token) if token else None

    def logout_cookie(self, cookie):
        if cookie:
            with connection(self.path,write=True) as db:
                db.execute('DELETE FROM sessions WHERE cookie=?',(cookie,))
