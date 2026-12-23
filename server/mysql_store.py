"""MySQL persistence and the small SQL compatibility boundary for game modules.

PyMySQL handles authentication and wire protocol. SQLGlot parses static SQL;
player values remain bound parameters. No SQL text is built from user input.
"""
from functools import lru_cache
import hashlib
import os
import re
from urllib.parse import urlsplit, unquote

import pymysql
import sqlglot
from sqlglot import exp

Error = pymysql.Error
IntegrityError = pymysql.IntegrityError
SCHEMA_VERSION = 1


def configured_url():
    value=os.environ.get('BB_MYSQL_URL') or os.environ.get('MYSQL_URL')
    if not value:
        from pathlib import Path
        local=Path(__file__).resolve().parents[1]/'.env'
        if local.is_file():
            for line in local.read_text(encoding='utf-8-sig').splitlines():
                key,sep,item=line.strip().partition('=')
                if sep and key in ('BB_MYSQL_URL','MYSQL_URL'):
                    value=item.strip().strip('"').strip("'")
                    if value:os.environ.setdefault(key,value);break
    if not value:
        raise RuntimeError('MySQL chưa được cấu hình. Đặt BB_MYSQL_URL; xem docs/mysql.md.')
    return value


def identity():
    # Cache/lock identity must never include database credentials.
    p=urlsplit(configured_url())
    return f'mysql://{p.hostname}:{p.port or 3306}{p.path}'


class Row:
    def __init__(self,names,values):self.names=names;self.values=tuple(values)
    def keys(self):return self.names
    def __getitem__(self,key):return self.values[key if isinstance(key,int) else self.names.index(key)]
    def __iter__(self):return iter(self.values)
    def __len__(self):return len(self.values)


class Result:
    def __init__(self,cursor=None,rows=None):
        self.cursor=cursor;self.rows=iter(rows) if rows is not None else None
        self.description=cursor.description if cursor else None
        self.names=tuple(d[0] for d in cursor.description) if cursor and cursor.description else ()
        self.rowcount=cursor.rowcount if cursor else 0
        self.lastrowid=cursor.lastrowid if cursor else None
    def fetchone(self):
        if self.rows is not None:return next(self.rows,None)
        value=self.cursor.fetchone()
        return Row(self.names,value) if value is not None else None
    def fetchall(self):return list(self)
    def __iter__(self):
        while True:
            row=self.fetchone()
            if row is None:return
            yield row


def parse_sql(sql):
    # Normalize the small legacy upsert API before parsing as native MySQL.
    text=re.sub(r'\bAUTOINCREMENT\b','AUTO_INCREMENT',sql,flags=re.I)
    text=re.sub(r'\bINSERT\s+OR\s+IGNORE\b','INSERT IGNORE',text,flags=re.I)
    conflict=re.search(r'\bON\s+CONFLICT\s*(?:\([^)]*\))?\s+DO\s+(NOTHING|UPDATE\s+SET)',text,re.I)
    ignore=False
    if conflict:
        if conflict[1].upper()=='NOTHING':
            text=text[:conflict.start()];ignore=True
        else:
            text=text[:conflict.start()]+'ON DUPLICATE KEY UPDATE '+text[conflict.end():]
            text=re.sub(r'\bexcluded\.(\w+)',r'VALUES(\1)',text,flags=re.I)
    tree=sqlglot.parse_one(text,read='mysql')
    if isinstance(tree,exp.Insert) and (ignore or tree.args.get('ignore')):
        tree.set('ignore',False);tree.set('alternative','IGNORE')
    return tree


def ddl(sql):
    tree=parse_sql(sql)
    schema=tree.this
    keys=set()
    for primary in schema.find_all(exp.PrimaryKey):
        keys.update(c.name for c in primary.expressions)
    for column in schema.expressions:
        if isinstance(column,exp.ColumnDef) and any(isinstance(c.kind,(exp.PrimaryKeyColumnConstraint,exp.UniqueColumnConstraint)) for c in column.constraints):
            keys.add(column.name)
    references=[]
    for column in schema.expressions:
        if not isinstance(column,exp.ColumnDef):continue
        typ=column.kind.this
        if typ==exp.DataType.Type.TEXT:
            column.set('kind',exp.DataType.build('VARCHAR(191)' if column.name in keys or column.name=='cookie' or any(isinstance(c.kind,exp.Reference) for c in column.constraints) else 'LONGTEXT',dialect='mysql'))
        elif typ in (exp.DataType.Type.INT,exp.DataType.Type.BIGINT):column.set('kind',exp.DataType.build('BIGINT'))
        elif typ in (exp.DataType.Type.FLOAT,exp.DataType.Type.DOUBLE):column.set('kind',exp.DataType.build('DOUBLE'))
        elif typ in (exp.DataType.Type.BLOB,exp.DataType.Type.VARBINARY,exp.DataType.Type.BINARY):column.set('kind',exp.DataType.build('LONGBLOB'))
        constraints=[]
        if typ in (exp.DataType.Type.INT,exp.DataType.Type.BIGINT) and any(isinstance(c.kind,exp.PrimaryKeyColumnConstraint) for c in column.constraints) and not any(isinstance(c.kind,exp.AutoIncrementColumnConstraint) for c in column.constraints):
            constraints.append(exp.ColumnConstraint(kind=exp.AutoIncrementColumnConstraint()))
        for constraint in column.constraints:
            if isinstance(constraint.kind,exp.Reference):
                references.append(exp.ForeignKey(expressions=[column.this.copy()],reference=constraint.kind.copy()))
            else:
                if isinstance(constraint.kind,exp.CollateColumnConstraint):
                    constraint.kind.set('this',exp.Var(this='utf8mb4_unicode_ci'))
                if isinstance(constraint.kind,exp.DefaultColumnConstraint) and column.kind.this==exp.DataType.Type.LONGTEXT:
                    constraint.kind.set('this',exp.Paren(this=constraint.kind.this))
                constraints.append(constraint)
        constraints.sort(key=lambda c:0 if isinstance(c.kind,exp.CollateColumnConstraint) else 1)
        column.set('constraints',constraints)
    schema.set('expressions',schema.expressions+references)
    return tree.sql(dialect='mysql',identify=True)+' ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin'


@lru_cache(maxsize=4096)
def translate(sql,first_column=''):
    tree=parse_sql(sql)
    if isinstance(tree,exp.Insert):
        conflict=tree.args.get('conflict')
        if conflict or tree.args.get('alternative')=='IGNORE':
            updates=[]
            if conflict and conflict.expressions:
                for assignment in conflict.expressions:
                    item=assignment.copy()
                    for col in list(item.find_all(exp.Column)):
                        if col.table=='excluded':col.replace(exp.Anonymous(this='VALUES',expressions=[col.this.copy()]))
                    updates.append(item)
            else:
                column=exp.column(first_column or 'id')
                updates=[exp.EQ(this=column,expression=exp.column(first_column or 'id',table=tree.find(exp.Table).name))]
            tree.set('alternative',None)
            tree.set('conflict',exp.OnConflict(duplicate=True,expressions=updates,action=exp.Var(this='UPDATE')))
    for collation in tree.find_all(exp.Collate):
        if collation.expression.name.upper()=='NOCASE':collation.set('expression',exp.Var(this='utf8mb4_unicode_ci'))
    # Escape literal percent signs for DB-API, then insert bound placeholders.
    text=tree.sql(dialect='mysql',identify=True).replace('%','%%')
    # SQLGlot preserves placeholders separately from string literals.
    tokens=sqlglot.Tokenizer(dialect='mysql').tokenize(text)
    for token in reversed(tokens):
        if token.token_type==sqlglot.TokenType.PLACEHOLDER:
            text=text[:token.start]+'%s'+text[token.end+1:]
    return text


class Connection:
    def __init__(self,*,readonly=False,check_schema=True,url=None):
        p=urlsplit(url or configured_url())
        if p.scheme!='mysql' or not p.hostname or not p.path.strip('/'):
            raise ValueError('BB_MYSQL_URL phải là mysql://user:password@host:3306/database')
        self.raw=pymysql.connect(host=p.hostname,port=p.port or 3306,user=unquote(p.username or ''),
            password=unquote(p.password or ''),database=unquote(p.path.strip('/')),charset='utf8mb4',
            autocommit=True,connect_timeout=10,read_timeout=60,write_timeout=60,
            init_command="SET SESSION sql_mode='STRICT_TRANS_TABLES,NO_ZERO_DATE,NO_ZERO_IN_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION,NO_AUTO_VALUE_ON_ZERO'")
        self.in_transaction=False;self.locked=False;self.readonly=readonly;self.tables={};self.indexes=set()
        self.lock_name='bb-write-'+hashlib.sha256((p.path).encode()).hexdigest()[:32]
        if check_schema:
            try:
                row=self.direct('SELECT version FROM _bb_schema WHERE id=1').fetchone()
                if row is None or row[0]!=SCHEMA_VERSION:raise RuntimeError('MySQL chưa được migrate đầy đủ.')
            except BaseException:
                self.raw.close();raise
        if readonly:self.direct('SET SESSION TRANSACTION READ ONLY')
    def direct(self,sql,args=None):
        cursor=self.raw.cursor();cursor.execute(sql,args);return Result(cursor)
    def begin(self):
        if self.in_transaction:return Result()
        if self.readonly:raise RuntimeError('Read-only management connection')
        # Preserve the existing one-writer transaction contract, including ID
        # allocation and multi-table reward receipts, across game threads.
        if self.direct('SELECT GET_LOCK(%s, 15)',(self.lock_name,)).fetchone()[0]!=1:
            raise RuntimeError('Database đang bận; thử lại.')
        self.locked=True
        self.raw.begin();self.in_transaction=True;return Result()
    def has_table(self,name):
        if name not in self.tables:
            self.tables[name]=bool(self.direct('SELECT 1 FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name=%s',(name,)).fetchone())
        return self.tables[name]
    def columns(self,name):
        return self.direct('SELECT column_name FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name=%s ORDER BY ordinal_position',(name,)).fetchall()
    def execute(self,sql,args=()):
        text=sql.strip();upper=text.upper()
        if upper.startswith(('BEGIN','START TRANSACTION')):return self.begin()
        # Startup modules may repeat table/index declarations in transactions.
        # Avoid MySQL's implicit DDL commit when the object already exists.
        match=re.match(r'CREATE TABLE IF NOT EXISTS\s+["`]?([\w]+)',text,re.I)
        if match:
            name=match[1]
            if self.has_table(name):return Result()
            if self.in_transaction:raise RuntimeError('Missing table; run MySQL schema migration before starting gameplay: '+name)
            result=self.direct(ddl(text));self.tables[name]=True;return result
        match=re.match(r'CREATE INDEX IF NOT EXISTS\s+(\w+)\s+ON\s+(\w+)',text,re.I)
        if match:
            name,table=match.groups()
            key=(table,name)
            if key not in self.indexes:
                if not self.direct('SELECT 1 FROM information_schema.statistics WHERE table_schema=DATABASE() AND table_name=%s AND index_name=%s',(table,name)).fetchone():
                    if self.in_transaction:raise RuntimeError('Missing MySQL index; run migration: '+name)
                    command=re.sub(r'\s+WHERE\s+.*$','',re.sub(r'IF NOT EXISTS\s+','',text,flags=re.I),flags=re.I)
                    self.direct(translate(command))
                self.indexes.add(key)
            return Result()
        first=''
        if upper.startswith('INSERT') and ('ON CONFLICT' in upper or 'OR IGNORE' in upper):
            tree=parse_sql(text);table=tree.find(exp.Table).name
            first=self.columns(table)[0][0]
        return self.direct(translate(text,first),args or None)
    def executemany(self,sql,values):
        cursor=self.raw.cursor();cursor.executemany(translate(sql),values);return Result(cursor)
    def commit(self):
        self.raw.commit();self.in_transaction=False;self.release()
    def rollback(self):
        self.raw.rollback();self.in_transaction=False;self.release()
    def release(self):
        if self.locked:
            self.direct('SELECT RELEASE_LOCK(%s)',(self.lock_name,));self.locked=False
    def close(self):
        try:
            if self.in_transaction:self.rollback()
            else:self.release()
        finally:self.raw.close()
