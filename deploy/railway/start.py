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
# Railway stops the previous volume-mounted game before this process starts.
# Take an online-safe snapshot; never replace it with the repository seed when
# live data exists. The source and this backup remain on the old volume.
from mysql_store import Connection
probe=Connection(check_schema=False)
try:
    imported=probe.has_table('_bb_schema') and probe.direct('SELECT 1 FROM _bb_schema WHERE id=1').fetchone() is not None
finally:probe.close()
if not imported:
    source=Path(os.environ.get('BB_SQLITE_IMPORT_SOURCE','/persist/bangbang.sqlite3'))
    if not source.is_file():
        raise RuntimeError('Missing live SQLite source; refusing to seed over production users.')
    backup=source.with_name('bangbang-before-mysql.sqlite3')
    if not backup.exists():
        temporary=backup.with_suffix('.sqlite3.tmp')
        src=sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)
        dest=sqlite3.connect(temporary)
        try:src.backup(dest)
        finally:dest.close();src.close()
        temporary.replace(backup)
    os.environ['BB_SQLITE_IMPORT_SOURCE']=str(source)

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
