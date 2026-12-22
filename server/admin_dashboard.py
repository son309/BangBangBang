"""Operator dashboard with isolated authentication and confirmed account deletion."""
from collections import deque
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import time
from urllib.parse import parse_qs, urlsplit

from auth_store import verify_password
import storage
import admin_accounts
import account_lifecycle as lifecycle

COOKIE = 'bb_dashboard_session'
COOKIE_PATH = '/api/management/'
SESSION_SECONDS = 1800
ASSETS = {'/admin/': ('index.html','text/html; charset=utf-8'),
          '/admin/dashboard.js': ('dashboard.js','text/javascript; charset=utf-8'),
          '/admin/dashboard.css': ('dashboard.css','text/css; charset=utf-8')}
_sessions = {}
_failures = deque()
_lock = threading.RLock()


def _config():
    return (os.environ.get('BB_DASHBOARD_USERNAME',''), os.environ.get('BB_DASHBOARD_PASSWORD_SALT',''),
            os.environ.get('BB_DASHBOARD_PASSWORD_HASH',''))


def _reply(h, status, value, cookie=None):
    body=json.dumps(value,ensure_ascii=False).encode()
    h.send_response(status);h.send_header('Content-Type','application/json; charset=utf-8')
    h.send_header('Cache-Control','private, no-store');h.send_header('Content-Length',str(len(body)))
    h.send_header('X-Content-Type-Options','nosniff')
    if cookie is not None:
        age=SESSION_SECONDS if cookie else 0
        h.send_header('Set-Cookie',f'{COOKIE}={cookie}; Path={COOKIE_PATH}; Max-Age={age}; HttpOnly; Secure; SameSite=Strict')
    h.end_headers()
    if h.command!='HEAD':h.wfile.write(body)


def _cookie(h):
    for part in h.headers.get('Cookie','').split(';'):
        name,sep,value=part.strip().partition('=')
        if sep and name==COOKIE:return value
    return ''


def _prune():
    now=time.time()
    for key in list(_sessions):
        if _sessions[key][1] <= now:del _sessions[key]
    while _failures and _failures[0] < now-60:_failures.popleft()


def _session(h):
    token=_cookie(h)
    if len(token)!=64:return None
    with _lock:
        _prune();rec=_sessions.get(hashlib.sha256(token.encode()).digest())
        if rec and rec[2]==_config():return rec[0]
    return None


def _origin_ok(h):
    origin=h.headers.get('Origin','')
    expected=os.environ.get('BB_PUBLIC_ORIGIN') or 'http://'+h.headers.get('Host','')
    return origin==expected.rstrip('/')


def _open():
    db=sqlite3.connect(storage.database_path().as_uri()+'?mode=ro',uri=True,timeout=10)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    return db


def _seed_users():
    path=storage.ROOT/'data/bangbang.sqlite3'
    if not path.is_file():return set()
    db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
    try:return {r[0] for r in db.execute('SELECT username FROM users')}
    finally:db.close()


def _category(username, seeds):
    return 'seed' if username in seeds else 'test' if username.startswith('qa_') else 'player'


def _wallet(db, ident):
    key=storage.setting_key('cosmetic_shop_profile',ident)
    r=db.execute('SELECT value FROM settings WHERE name=?',(key,)).fetchone()
    if not r:return []
    raw=json.loads(r[0]).get('currency',[])
    # Native order is cash / golden / silver; UI is Xu / Xu khoa / Bac.
    return [raw[i] if len(raw)>i else 0 for i in (0,2,1)]


def _account(db,row,seeds):
    ident=row['profile_id'];state=json.loads(row['state']) if row['state'] else {}
    return dict(username=row['username'],created=row['created'],profileId=ident,
                category=_category(row['username'],seeds),name=state.get('name',row['username']),
                level=state.get('level'),vip=state.get('vip_level'),tankId=state.get('tank_id'),
                militaryStars=state.get('military_star',0),elo=state.get('elo'),
                tankCount=db.execute('SELECT COUNT(*) FROM garage WHERE profile_id=?',(ident,)).fetchone()[0] if ident else 0,
                currency=_wallet(db,ident) if ident else [])


def _summary(db,seeds):
    names=[r[0] for r in db.execute('SELECT username FROM users') if not lifecycle.blocked(db,r[0])]
    groups={kind:sum(_category(name,seeds)==kind for name in names) for kind in ('player','test','seed')}
    return dict(total=len(names),withCharacter=sum(not lifecycle.blocked(db,r[0]) for r in db.execute('SELECT username FROM characters')),
                categories=groups,generatedAt=int(time.time()))


_SELECT='SELECT u.username,u.created,c.profile_id,w.state FROM users u LEFT JOIN characters c ON c.username=u.username LEFT JOIN worlds w ON w.profile_id=c.profile_id'


def _players(db,query,seeds):
    page=max(1,int(query.get('page',['1'])[0]));limit=min(50,max(1,int(query.get('limit',['20'])[0])))
    search=query.get('search',[''])[0][:64].strip()
    category=query.get('category',['all'])[0]
    if category not in ('all','player','test','seed'):raise ValueError('Bộ lọc không hợp lệ.')
    names=[r[0] for r in db.execute('SELECT username FROM users ORDER BY created DESC,username')
           if not lifecycle.blocked(db,r[0]) and search.casefold() in r[0].casefold() and (category=='all' or _category(r[0],seeds)==category)]
    total=len(names);page=min(page,max(1,(total+limit-1)//limit))
    rows=[]
    for name in names[(page-1)*limit:page*limit]:
        row=db.execute(_SELECT+' WHERE u.username=?',(name,)).fetchone()
        rows.append(_account(db,row,seeds))
    return dict(accounts=rows,total=total,page=page,pages=max(1,(total+limit-1)//limit))


def _detail(db,ident,seeds):
    row=db.execute(_SELECT+' WHERE c.profile_id=?',(ident,)).fetchone()
    if row is None or lifecycle.blocked(db,row['username']):return None
    result=_account(db,row,seeds)
    result['tanks']=[]
    for record, in db.execute('SELECT data FROM garage WHERE profile_id=? ORDER BY ordinal',(ident,)):
        tank=json.loads(record)
        item={k:tank.get(k) for k in ('tank_id','level','war_count','battle_gains')}
        item['exp']=tank.get('n_exp',tank.get('exp'))
        result['tanks'].append(item)
    r=db.execute('SELECT value FROM settings WHERE name=?',(storage.setting_key('pve_progress',ident),)).fetchone()
    progress=json.loads(r[0]) if r else {}
    result['pve']={k:progress.get(k,0) for k in ('clears','best_grade','pending')}
    result['pve']['maps']={str(k):{f:v.get(f,0) for f in ('clears','best_grade')} for k,v in progress.get('maps',{}).items() if isinstance(v,dict)}
    r=db.execute('SELECT value FROM settings WHERE name=?',(storage.setting_key('inventory',ident),)).fetchone()
    inventory=json.loads(r[0]) if r else {}
    result['inventory']={str(k):len(v) for k,v in inventory.items() if isinstance(v,list)}
    return result


def _login(h,username,password,game=False):
    if not isinstance(username,str) or not isinstance(password,str) or len(password)>128:
        _reply(h,400,{"success":False,"error":"Thông tin đăng nhập không hợp lệ."});return True
    if not _origin_ok(h):
        _reply(h,403,{'success':False,'error':'Nguồn truy cập không hợp lệ.'});return True
    with _lock:
        _prune()
        if len(_failures)>=5:
            _reply(h,429,{'success':False,'error':'Đã nhập sai nhiều lần. Chờ một phút rồi thử lại.'});return True
        expected,salt,encoded=_config()
        if not expected or not salt or not encoded:
            _reply(h,503,{'success':False,'error':'Chưa cấu hình tài khoản quản trị.'});return True
        if username!=expected or not verify_password(password,salt,encoded):
            _failures.append(time.time())
            _reply(h,401,{'success':False,'error':'Sai tài khoản hoặc mật khẩu quản trị.'});return True
        token=secrets.token_hex(32)
        if len(_sessions)>=16:del _sessions[next(iter(_sessions))]
        _sessions[hashlib.sha256(token.encode()).digest()]=(username,time.time()+SESSION_SECONDS,_config())
    value={'success':True,'username':username}
    if game:value['redirect']='/admin/'
    _reply(h,200,value,cookie=token);return True


def game_login(h,payload):
    expected,_,_=_config()
    if expected and str(payload.get('username') or '').strip()==expected:
        return _login(h,expected,str(payload.get('password') or ''),game=True)
    return False


def _delete(h,path):
    try:
        size=int(h.headers.get('Content-Length','0'))
        if not 0<size<=8192:raise ValueError()
        body=json.loads(h.rfile.read(size))
        if not isinstance(body,dict):raise ValueError()
        # Bind preview signatures to this exact dashboard session. Nothing from
        # player authentication can authorize an account mutation.
        key=hashlib.sha256((_cookie(h)+_config()[2]).encode()).digest()
        if path.endswith('delete-preview'):
            username=body.get('username')
            if not isinstance(username,str):raise ValueError()
            db=_open()
            try:record=admin_accounts._record(db,username)
            finally:db.close()
            if record is None:_reply(h,404,{'error':'Không tìm thấy tài khoản.'});return True
            target=admin_accounts._public(record,key)
            intent={'action':'delete','request_id':secrets.token_hex(16),'target':{k:target[k] for k in ('username','profile_id','revision')}}
            admin_accounts.initialize()
            preview,digest=admin_accounts.preview(intent,key)
            expires=int(time.time())+180
            proof=str(expires)+'.'+hmac.new(key,(str(expires)+':'+digest).encode(),hashlib.sha256).hexdigest()
            _reply(h,200,{'intent':intent,'previewToken':proof,'warnings':preview['warnings']});return True
        intent=body.get('intent')
        if not isinstance(intent,dict) or intent.get('action')!='delete':raise ValueError()
        _,salt,encoded=_config()
        with _lock:
            _prune()
            if len(_failures)>=5:
                _reply(h,429,{'error':'Chờ một phút rồi thử lại.'});return True
            if not isinstance(body.get('password'),str) or len(body['password'])>128 or not verify_password(body['password'],salt,encoded):
                _failures.append(time.time());_reply(h,403,{'error':'Mật khẩu quản trị không đúng.'});return True
        def proof_check(token,digest):
            if not isinstance(token,str):return False
            exp,sep,signature=token.partition('.')
            return (sep and exp.isdigit() and time.time()<int(exp)<=time.time()+180
                    and hmac.compare_digest(signature,hmac.new(key,(exp+':'+digest).encode(),hashlib.sha256).hexdigest()))
        result=admin_accounts.execute({'intent':body.get('intent'),'preview_token':body.get('previewToken'),
                                      'confirmation':body.get('confirmation')},key,proof_check)
        _reply(h,200,{'message':result['result']['message']})
    except admin_accounts.AccountError as exc:_reply(h,exc.status,{'error':str(exc)})
    except (ValueError,TypeError,KeyError):_reply(h,400,{'error':'Thông tin xác nhận không hợp lệ. Chọn lại tài khoản.'})
    return True


def handle(h):
    parsed=urlsplit(h.path);path=parsed.path
    if path=='/admin':
        h.send_response(302);h.send_header('Location','/admin/');h.send_header('Content-Length','0');h.end_headers();return True
    if path in ASSETS:
        if h.command not in ('GET','HEAD'):_reply(h,405,{'error':'Phương thức không hợp lệ.'});return True
        filename,ctype=ASSETS[path];body=(storage.ROOT/'www/management'/filename).read_bytes()
        h.send_response(200);h.send_header('Content-Type',ctype);h.send_header('Content-Length',str(len(body)))
        h.send_header('Cache-Control','no-store');h.send_header('X-Content-Type-Options','nosniff')
        h.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        h.send_header('Referrer-Policy','no-referrer');h.end_headers()
        if h.command!='HEAD':h.wfile.write(body)
        return True
    if not path.startswith(COOKIE_PATH):return False
    if h.command=='POST' and not _origin_ok(h):_reply(h,403,{'error':'Nguồn truy cập không hợp lệ.'});return True
    if path==COOKIE_PATH+'login' and h.command=='POST':
        try:
            size=int(h.headers.get('Content-Length','0'))
            if not 0<size<=4096:raise ValueError()
            payload=json.loads(h.rfile.read(size))
            username,password=payload.get('username',''),payload.get('password','')
            if not isinstance(username,str) or not isinstance(password,str) or len(password)>128:raise ValueError()
        except (ValueError,AttributeError):_reply(h,400,{'error':'Thông tin đăng nhập không hợp lệ.'});return True
        return _login(h,username,password)
    username=_session(h)
    if username is None:_reply(h,401,{'error':'Hãy đăng nhập tài khoản quản trị.'});return True
    if path==COOKIE_PATH+'logout' and h.command=='POST':
        with _lock:_sessions.pop(hashlib.sha256(_cookie(h).encode()).digest(),None)
        _reply(h,200,{'ok':True},cookie='');return True
    if h.command=='POST' and path in (COOKIE_PATH+'delete-preview',COOKIE_PATH+'delete'):
        return _delete(h,path)
    if h.command!='GET':_reply(h,405,{'error':'Phương thức không hợp lệ.'});return True
    if path==COOKIE_PATH+'session':_reply(h,200,{'username':username});return True
    db=None
    try:
        db=_open();seeds=_seed_users()
        if path==COOKIE_PATH+'summary':result=_summary(db,seeds)
        elif path==COOKIE_PATH+'players':result=_players(db,parse_qs(parsed.query),seeds)
        elif path.startswith(COOKIE_PATH+'players/'):
            result=_detail(db,int(path.rsplit('/',1)[1]),seeds)
            if result is None:_reply(h,404,{'error':'Không tìm thấy nhân vật.'});return True
        else:_reply(h,404,{'error':'Không tìm thấy chức năng.'});return True
        _reply(h,200,result)
    except (ValueError,TypeError):_reply(h,400,{'error':'Tham số không hợp lệ.'})
    finally:
        if db is not None:db.close()
    return True
