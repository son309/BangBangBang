"""Reset only a loopback development schema and configure local game accounts."""
import argparse
import getpass
import os
from pathlib import Path
import re
import secrets
from urllib.parse import urlsplit,unquote

import pymysql
from auth_store import Store,new_password_hash
from mysql_bootstrap import initialize

LOCAL_CONFIG=Path(__file__).resolve().parents[1]/'.env'


def setup(url,admin_password,player_password,*,reset=False):
    parsed=urlsplit(url)
    name=unquote(parsed.path.strip('/'))
    if os.environ.get('RAILWAY_ENVIRONMENT_ID') or parsed.scheme!='mysql' or parsed.hostname not in ('127.0.0.1','localhost','::1') or name.lower() in ('mysql','sys','information_schema','performance_schema') or not re.fullmatch(r'[A-Za-z0-9_]+',name):
        raise ValueError('Local setup accepts only a named loopback database; remote databases are refused.')
    if not admin_password or len(player_password)<6:raise ValueError('Admin password required; player password needs at least six characters.')
    db=pymysql.connect(host=parsed.hostname,port=parsed.port or 3306,user=unquote(parsed.username or ''),password=unquote(parsed.password or ''),autocommit=True)
    try:
        cursor=db.cursor()
        cursor.execute('SELECT SCHEMA_NAME FROM information_schema.schemata WHERE schema_name=%s',(name,))
        exists=cursor.fetchone() is not None
        if exists and not reset:raise ValueError('Database already exists. Use --reset-local only to explicitly replace its local data.')
        if exists:cursor.execute('DROP DATABASE `'+name+'`')
        cursor.execute('CREATE DATABASE `'+name+'` CHARACTER SET utf8mb4 COLLATE utf8mb4_bin')
    finally:db.close()
    os.environ['BB_MYSQL_URL']=url
    initialize()
    import characters
    characters.initialize()
    result=Store().register('son',player_password,player_password)
    if not result.get('success'):raise RuntimeError(result.get('message','Could not create local player'))
    Store().logout_cookie(result['cookie'])
    salt=secrets.token_hex(16)
    values={'BB_MYSQL_URL':url,'BB_DASHBOARD_USERNAME':'admin','BB_DASHBOARD_PASSWORD_SALT':salt,
            'BB_DASHBOARD_PASSWORD_HASH':new_password_hash(admin_password,salt)}
    path=LOCAL_CONFIG
    retained=[]
    if path.is_file():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            key,sep,_=line.strip().partition('=')
            if not sep or key not in values:retained.append(line)
    # The local configuration is private and excluded from version control.
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    if hasattr(os,'fchmod'):os.fchmod(fd,0o600)
    else:os.chmod(path,0o600)
    with os.fdopen(fd,'w',encoding='utf-8') as file:
        if retained:file.write('\n'.join(retained)+'\n')
        file.write('# Private local configuration; do not commit.\n')
        for key,value in values.items():file.write(key+'='+value+'\n')
    os.chmod(path,0o600)
    return {'database':name,'admin':'admin','player':'son','profileId':result['profileId']}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url',required=True,help='Loopback MySQL database URL')
    parser.add_argument('--reset-local',action='store_true',help='Permanently replace only the selected local schema')
    args=parser.parse_args()
    print(setup(args.url,getpass.getpass('Local admin password: '),getpass.getpass('Local son password: '),reset=args.reset_local))
