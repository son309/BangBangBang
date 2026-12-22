"""Railway entry point. Keeps the original Windows launcher unchanged."""
import hashlib
import os
from pathlib import Path
import secrets
import sqlite3
import sys
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'server'))
target = Path(os.environ.get('BB_DATABASE', '/persist/bangbang.sqlite3'))
target.parent.mkdir(parents=True, exist_ok=True)
if not target.exists():
    temporary = target.with_suffix('.initializing')
    with sqlite3.connect(ROOT / 'data/bangbang.sqlite3') as source, sqlite3.connect(temporary) as dest:
        source.backup(dest)
        dest.execute('PRAGMA journal_mode=DELETE')
        dest.execute('DELETE FROM sessions')
        # Do not publish the repo's bundled demo passwords or active sessions.
        for username, in dest.execute('SELECT username FROM users').fetchall():
            salt = secrets.token_hex(16)
            password = secrets.token_urlsafe(48)
            dest.execute('UPDATE users SET salt=?,pw=? WHERE username=?',
                         (salt, hashlib.sha256((salt + password).encode()).hexdigest(), username))
        dest.commit()
    source.close()
    dest.close()
    temporary.replace(target)

import app
import html5_bridge

public_origin = os.environ['BB_PUBLIC_ORIGIN'].rstrip('/')
public_host = urlsplit(public_origin).netloc.lower()
def same_origin(handler):
    return (handler.headers.get('Origin', '').rstrip('/') == public_origin
            and handler.headers.get('Host', '').lower() == public_host)
html5_bridge._same_origin = same_origin

old_get, old_post, old_head = app.Handler.do_GET, app.Handler.do_POST, app.Handler.do_HEAD
old_send_header = app.Handler.send_header

def send_header(self, name, value):
    if name.lower() == 'set-cookie' and 'bb_web_session=' in value and '; secure' not in value.lower():
        value += '; Secure'
    return old_send_header(self, name, value)
app.Handler.send_header = send_header

def guard(original):
    def wrapped(self):
        path = unquote(urlsplit(self.path).path)
        if any(part in ('.', '..') for part in path.split('/')) or '\\' in path:
            return self.send_error(400)
        dashboard_paths={'/admin','/admin/','/admin/dashboard.js','/admin/dashboard.css'}
        if (path.startswith('/admin') and path not in dashboard_paths) or path.startswith('/api/admin/'):
            return self.send_error(404)
        origin = self.headers.get('Origin')
        if self.command == 'POST' and origin and origin.rstrip('/') != public_origin:
            return self.send_error(403)
        if path in ('/', '/index.html'):
            self.send_response(302)
            self.send_header('Location', '/html5/')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        return original(self)
    return wrapped
app.Handler.do_GET = guard(old_get)
app.Handler.do_POST = guard(old_post)
app.Handler.do_HEAD = guard(old_head)
app.Handler.list_directory = lambda self, path: self.send_error(404)
sys.argv = ['app.py', '--html5-local', '--bind', '0.0.0.0', '--port', os.environ.get('PORT', '3000')]
app.main()
