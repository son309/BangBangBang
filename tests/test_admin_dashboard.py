"""Prove admin isolation and read-only database access through actual HTTP."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'server'))
import app
import admin_dashboard as dashboard
from auth_store import new_password_hash, Store
import characters
import storage
import account_lifecycle
import admin_accounts
from mysql_support import MySQLFixture,dump

class QuietHandler(app.Handler):
    def log_request(self,*args):pass
    def log_error(self,*args):pass

class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture=MySQLFixture()
        characters.initialize()
        Store().register('test_owner','fixture-password','fixture-password')
        cls.original={k:os.environ.get(k) for k in ('BB_DATABASE','BB_DASHBOARD_USERNAME','BB_DASHBOARD_PASSWORD_SALT','BB_DASHBOARD_PASSWORD_HASH','BB_PUBLIC_ORIGIN')}
        salt=secrets.token_hex(16)
        os.environ.update(BB_DASHBOARD_USERNAME='operator_test',BB_DASHBOARD_PASSWORD_SALT=salt,
                          BB_DASHBOARD_PASSWORD_HASH=new_password_hash('operator-test-secret',salt))
        cls.server=app.Server(('127.0.0.1',0),QuietHandler);cls.host='127.0.0.1:'+str(cls.server.server_port)
        os.environ['BB_PUBLIC_ORIGIN']='http://'+cls.host
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close()
        for k,v in cls.original.items():
            if v is None:os.environ.pop(k,None)
            else:os.environ[k]=v
        cls.fixture.close()
    def setUp(self):
        dashboard._sessions.clear();dashboard._failures.clear()
    def call(self,path,method='GET',data=None,cookie='',origin=None):
        conn=http.client.HTTPConnection(self.host,timeout=10);headers={}
        if data is not None:headers['Content-Type']='application/json'
        if cookie:headers['Cookie']=cookie
        if method=='POST':headers['Origin']=origin or 'http://'+self.host
        conn.request(method,path,json.dumps(data).encode() if data is not None else None,headers)
        r=conn.getresponse();body=r.read();out=(r.status,dict(r.getheaders()),body);conn.close();return out
    def login(self):
        status,headers,body=self.call('/api/management/login','POST',{'username':'operator_test','password':'operator-test-secret'})
        self.assertEqual(status,200);return headers['Set-Cookie'].split(';')[0],headers
    def test_anonymous_and_player_sessions_cannot_read_accounts(self):
        for path in ['/api/management/summary','/api/management/players','/api/management/players/30000791']:
            status,headers,body=self.call(path,cookie='bb_web_session=not-admin')
            self.assertEqual(status,401);self.assertNotIn(b'danchoi36',body)
        self.assertEqual(self.call('/api/management/login','POST',{'username':'ordinary_player','password':'wrong'})[0],401)
    def test_login_origin_cookie_expiry_and_logout(self):
        data={'username':'operator_test','password':'operator-test-secret'}
        self.assertEqual(self.call('/api/management/login','POST',data,origin='https://evil.invalid')[0],403)
        cookie,headers=self.login()
        for part in ['HttpOnly','Secure','SameSite=Strict','Path=/api/management/']:self.assertIn(part,headers['Set-Cookie'])
        self.assertIn('no-store',headers['Cache-Control'])
        self.assertEqual(self.call('/api/management/session',cookie=cookie)[0],200)
        self.assertEqual(self.call('/api/management/logout','POST',{},cookie=cookie)[0],200)
        self.assertEqual(self.call('/api/management/summary',cookie=cookie)[0],401)
        cookie,_=self.login();key=next(iter(dashboard._sessions));user,_,cfg=dashboard._sessions[key];dashboard._sessions[key]=(user,0,cfg)
        self.assertEqual(self.call('/api/management/session',cookie=cookie)[0],401)
    def test_readonly_counts_search_pages_details_and_no_secrets(self):
        cookie,_=self.login()
        with storage.connection() as db:
            expected=sum(not account_lifecycle.blocked(db,r[0]) for r in db.execute('SELECT username FROM users'))
            before=dump(db)
        status,_,body=self.call('/api/management/summary',cookie=cookie);self.assertEqual(status,200)
        self.assertEqual(json.loads(body)['total'],expected)
        status,_,body=self.call('/api/management/players?search=test_owner&limit=1',cookie=cookie)
        self.assertEqual(status,200);data=json.loads(body);self.assertEqual(len(data['accounts']),1)
        user=data['accounts'][0];self.assertEqual(user['username'],'test_owner')
        ident=user['profileId']
        with storage.connection() as db:
            raw=json.loads(db.execute('SELECT value FROM settings WHERE name=?',(f'profile:{ident}:cosmetic_shop_profile' if ident!=30000791 else 'cosmetic_shop_profile',)).fetchone()[0])['currency']
        self.assertEqual(user['currency'],[raw[0],raw[2],raw[1]])
        status,_,body=self.call('/api/management/players/'+str(ident),cookie=cookie)
        self.assertEqual(status,200);detail=json.loads(body);self.assertIn('tanks',detail);self.assertIn('pve',detail)
        with storage.connection() as db:
            original=json.loads(db.execute('SELECT data FROM garage WHERE profile_id=? ORDER BY ordinal LIMIT 1',(ident,)).fetchone()[0])
        self.assertEqual(detail['tanks'][0]['exp'],original['n_exp'])
        for key in ['pw','salt','password','cookie','loginToken','sessions','game_token']:self.assertNotIn(key,detail)
        self.assertEqual(self.call('/api/management/players?category=bad',cookie=cookie)[0],400)
        self.assertEqual(self.call('/api/management/players?search=%27%20OR%201=1--',cookie=cookie)[0],200)
        self.assertEqual(self.call('/api/management/players/0',cookie=cookie)[0],404)
        self.assertEqual(self.call('/api/management/delete','POST',{},cookie=cookie)[0],400)
        with storage.connection() as db:self.assertEqual(dump(db),before)
    def test_game_entry_redirects_admin_without_creating_player_session(self):
        salt=secrets.token_hex(16)
        with patch.dict(os.environ,BB_DASHBOARD_PASSWORD_HASH=new_password_hash('admin',salt),BB_DASHBOARD_PASSWORD_SALT=salt):
            with storage.connection() as db:before=dump(db)
            status,headers,body=self.call('/api/login','POST',{'username':'operator_test','password':'admin'})
            self.assertEqual(status,200);value=json.loads(body)
            self.assertTrue(value['success']);self.assertEqual(value['redirect'],'/admin/')
            self.assertNotIn('loginToken',value)
            cookie=headers['Set-Cookie'].split(';')[0]
            self.assertTrue(cookie.startswith(dashboard.COOKIE+'='))
            self.assertEqual(self.call('/api/management/summary',cookie=cookie)[0],200)
            self.assertEqual(self.call('/api/login','POST',{'username':'operator_test','password':'bad'})[0],401)
            self.assertEqual(self.call('/api/login','POST',{'username':'operator_test','password':'admin'},origin='https://evil.invalid')[0],403)
            self.assertFalse(json.loads(self.call('/api/register','POST',{'username':'operator_test','password':'secret123','confirmPassword':'secret123'})[2])['success'])
            self.assertFalse(json.loads(self.call('/api/login','POST',{'username':'missing_player','password':'secret123'})[2])['success'])
            with storage.connection() as db:self.assertEqual(dump(db),before)

    def test_permanent_deletion_removes_progress_and_is_session_bound(self):
        characters.initialize();admin_accounts.initialize()
        store=Store();created=store.register('qa_delete_fixture','fixture-password','fixture-password')
        self.assertTrue(created['success']);ident=created['profileId']
        cookie,_=self.login()
        def preview():
            status,_,raw=self.call('/api/management/delete-preview','POST',{'username':'qa_delete_fixture'},cookie=cookie)
            self.assertEqual(status,200,raw);return json.loads(raw)
        with storage.connection() as db:before=db.execute('SELECT state FROM worlds WHERE profile_id=?',(ident,)).fetchone()[0]
        prepared=preview();body=dict(prepared,password='operator-test-secret',confirmation='XOA qa_delete_fixture')
        self.assertEqual(self.call('/api/management/delete','POST',body,cookie='bb_web_session='+created['cookie'])[0],401)
        self.assertEqual(self.call('/api/management/delete','POST',body,cookie=cookie,origin='https://evil.invalid')[0],403)
        self.assertEqual(self.call('/api/management/delete','POST',dict(body,password='wrong'),cookie=cookie)[0],403)
        self.assertEqual(self.call('/api/management/delete','POST',dict(body,confirmation='XOA someone_else'),cookie=cookie)[0],400)
        self.assertTrue(store.login('qa_delete_fixture','fixture-password')['success'])
        cookie2,_=self.login()
        self.assertEqual(self.call('/api/management/delete','POST',body,cookie=cookie2)[0],409)
        self.assertEqual(self.call('/api/management/delete','POST',dict(body,previewToken='0.bad'),cookie=cookie)[0],409)
        status,_,raw=self.call('/api/management/delete','POST',body,cookie=cookie)
        self.assertEqual(status,200,raw)
        self.assertEqual(self.call('/api/management/delete','POST',body,cookie=cookie)[0],200) # retry is idempotent
        self.assertFalse(store.login('qa_delete_fixture','fixture-password')['success'])
        self.assertIsNone(store.session_from_cookie(created['cookie']))

        with storage.connection() as db:
            self.assertFalse(account_lifecycle.blocked(db,'qa_delete_fixture'))
            self.assertIsNone(db.execute('SELECT 1 FROM users WHERE username=?',('qa_delete_fixture',)).fetchone())
            self.assertIsNone(db.execute('SELECT state FROM worlds WHERE profile_id=?',(ident,)).fetchone())
            self.assertEqual(db.execute('SELECT COUNT(*) FROM admin_account_operations_v1 WHERE request_id=?',(prepared['intent']['request_id'],)).fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM sessions WHERE username=?',('qa_delete_fixture',)).fetchone()[0],0)
        data=json.loads(self.call('/api/management/players?search=qa_delete_fixture',cookie=cookie)[2]);self.assertEqual(data['total'],0)
        self.assertEqual(self.call('/api/management/players/'+str(ident),cookie=cookie)[0],404)
        with storage.connection() as db:
            total=sum(not account_lifecycle.blocked(db,r[0]) for r in db.execute('SELECT username FROM users'))
        self.assertEqual(json.loads(self.call('/api/management/summary',cookie=cookie)[2])['total'],total)
        self.assertEqual(self.call('/api/management/delete-preview','POST',{'username':'danchoi36'},cookie=cookie)[0],404)

    def test_assets_and_rate_limit_and_disabled_configuration(self):
        for path in dashboard.ASSETS:
            status,headers,_=self.call(path);self.assertEqual(status,200);self.assertIn("frame-ancestors 'none'",headers['Content-Security-Policy'])
        for _ in range(5):self.assertEqual(self.call('/api/management/login','POST',{'username':'bad','password':'bad'})[0],401)
        self.assertEqual(self.call('/api/management/login','POST',{'username':'bad','password':'bad'})[0],429)
        dashboard._failures.clear();old=os.environ.pop('BB_DASHBOARD_PASSWORD_HASH')
        try:self.assertEqual(self.call('/api/management/login','POST',{'username':'bad','password':'bad'})[0],503)
        finally:os.environ['BB_DASHBOARD_PASSWORD_HASH']=old

if __name__=='__main__':unittest.main()
