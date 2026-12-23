"""Disposable schema per fixture. Never falls back to the live application URL."""
import os
from pathlib import Path
import secrets
import unittest
from urllib.parse import urlsplit,unquote,urlunsplit
import pymysql
from mysql_migrate import migrate,digest

class MySQLFixture:
    def __init__(self):
        url=os.environ.get('BB_TEST_MYSQL_URL')
        if not url:raise unittest.SkipTest('Set BB_TEST_MYSQL_URL to a test MySQL instance with CREATE DATABASE permission')
        p=urlsplit(url);self.name='bb_test_'+secrets.token_hex(8)
        self.control=pymysql.connect(host=p.hostname,port=p.port or 3306,user=unquote(p.username or ''),password=unquote(p.password or ''),autocommit=True)
        self.control.cursor().execute('CREATE DATABASE `'+self.name+'` CHARACTER SET utf8mb4 COLLATE utf8mb4_bin')
        self.url=urlunsplit((p.scheme,p.netloc,'/'+self.name,p.query,p.fragment))
        self.previous=os.environ.get('BB_MYSQL_URL');os.environ['BB_MYSQL_URL']=self.url
        migrate(Path(__file__).resolve().parents[1]/'data/bangbang.sqlite3')
    def close(self):
        self.control.cursor().execute('DROP DATABASE `'+self.name+'`');self.control.close()
        if self.previous is None:os.environ.pop('BB_MYSQL_URL',None)
        else:os.environ['BB_MYSQL_URL']=self.previous

def dump(db):
    names=[r[0] for r in db.direct('SHOW TABLES')]
    return {name:digest(db.direct('SELECT * FROM `'+name+'`').fetchall()) for name in names}
