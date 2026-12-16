"""One board family per SQLite file. Source blobs are append-only."""
import json
import hashlib
import os
import sqlite3
import tempfile
import uuid
from contextlib import contextmanager,closing
from pathlib import Path
from datetime import datetime

MAGIC=b'SQLite format 3\0'
STATUS=('В работе','Пауза','Завершено','Ошибка','Брак')
SCHEMA="""
PRAGMA user_version=2;
CREATE TABLE exports(id INTEGER PRIMARY KEY, rev INTEGER, unit INTEGER, created TEXT,
                     filename TEXT, checksum TEXT, setup TEXT);
CREATE TABLE recovery(token TEXT PRIMARY KEY, rev INTEGER, unit INTEGER, state TEXT);
CREATE TABLE workshop(name TEXT, identity TEXT, current INTEGER, token TEXT);
CREATE TABLE revisions(id INTEGER PRIMARY KEY, created TEXT, comment TEXT, source TEXT,
                       archive BLOB, signature TEXT, state TEXT);
CREATE TABLE runs(id INTEGER PRIMARY KEY, revision INTEGER REFERENCES revisions(id),
                  created TEXT, updated TEXT, status TEXT, reason TEXT, state TEXT);
"""


def dump(data):
    return json.dumps(data,ensure_ascii=False,allow_nan=False)


def now():
    return datetime.now().isoformat(timespec='seconds')


@contextmanager
def database(path,write=False):
    uri=Path(path).resolve().as_uri()+('?mode=rw' if write else '?mode=ro')
    with closing(sqlite3.connect(uri,uri=True,timeout=2)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA foreign_keys=ON')
        if db.execute('PRAGMA user_version').fetchone()[0]!=2:
            raise ValueError('Неподдерживаемая версия PCB Workshop')
        db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        with db:yield db


def read(p,path,revision,run):
    with database(path) as db:
        name,identity,p.current,p.token=db.execute('SELECT * FROM workshop').fetchone()
        p.identity=tuple(json.loads(identity))
        p.revision=revision or p.current
        p.run=run
        p.next_number=db.execute('SELECT coalesce(max(id),0)+1 FROM runs').fetchone()[0]
        if run:
            p.revision,state,p.status,p.reason=db.execute(
                'SELECT revision,state,status,reason FROM runs WHERE id=?',(run,)).fetchone()
        row=db.execute('SELECT source,archive,state FROM revisions WHERE id=? AND length(archive)<=64000000',
                       (p.revision,)).fetchone()
        if not row:raise ValueError('Не найдена ревизия или слишком большой архив')
        p.source,p.data,revision_state=row
        p.path=path
        return name,json.loads(state if run else revision_state)


def history(p):
    with database(p.path) as db:
        return (db.execute('SELECT id,created,comment FROM revisions ORDER BY id DESC').fetchall(),
                db.execute('SELECT id,revision,created,status,reason,updated FROM runs ORDER BY id DESC').fetchall())


def check(db,p):
    if db.execute('SELECT token FROM workshop').fetchone()[0]!=p.token:
        raise ValueError('Проект уже изменён в другом окне. Откройте его заново или сохраните отдельную копию.')


def insert_revision(db,p,comment):
    from comparison import signature
    return db.execute('INSERT INTO revisions(created,comment,source,archive,signature,state) VALUES(?,?,?,?,?,?)',
                      (now(),comment,p.source,p.data,signature(p),dump(p.state()))).lastrowid


def store_state(db,p):
    db.execute('UPDATE workshop SET name=?',(p.name,))
    if p.run:
        db.execute('UPDATE runs SET state=?,updated=? WHERE id=?',(dump(p.state()),now(),p.run))
    else:
        db.execute('UPDATE revisions SET state=? WHERE id=?',(dump(p.state()),p.revision))


def save(p,path):
    path=Path(path)
    if p.token and path.resolve()==p.path.resolve():
        transact(p,lambda db:None)
        return
    token=uuid.uuid4().hex
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:tmp=Path(f.name)
    try:
        with closing(sqlite3.connect(tmp)) as db:
            if p.token:
                with database(p.path) as source:
                    check(source,p)
                    source.backup(db)
                db.execute('PRAGMA trusted_schema=OFF')
                store_state(db,p)
                db.execute('DELETE FROM recovery')
                db.execute('UPDATE workshop SET token=?',(token,))
            else:
                db.executescript(SCHEMA)
                insert_revision(db,p,'Первый импорт')
                db.execute('INSERT INTO workshop VALUES(?,?,1,?)',(p.name,dump(p.identity),token))
            db.commit()
        if p.path and not p.token and path.resolve()==p.path.resolve():
            from shutil import copyfileobj
            backup=path.with_name(path.name+'.v1.bak')
            with path.open('rb') as src,backup.open('xb') as dst:copyfileobj(src,dst)
        os.replace(tmp,path)
    finally:tmp.unlink(missing_ok=True)
    p.path=path
    p.token=token


def transact(p,action):
    if not p.token:raise ValueError('Сначала сохраните проект .pcbwork')
    token=uuid.uuid4().hex
    with database(p.path,True) as db:
        check(db,p)
        store_state(db,p)
        result=action(db)
        db.execute('DELETE FROM recovery')
        db.execute('UPDATE workshop SET token=?',(token,))
    p.token=token
    return result


def accept(p,candidate,comment=''):
    from comparison import signature
    if p.run or p.revision!=p.current:raise ValueError('Откройте актуальную ревизию')
    if p.identity and candidate.identity!=p.identity:
        raise ValueError('UUID платы или проекта не совпадает')
    key=candidate.identity or p.identity
    def add(db):
        number=p.current if signature(p)==signature(candidate) else insert_revision(db,candidate,comment)
        db.execute('UPDATE workshop SET current=?,identity=?',(number,dump(key)))
        return number
    p.current=transact(p,add)
    p.identity=key
    return p.current


def activate(p,revision):
    def switch(db):
        if not db.execute('SELECT 1 FROM revisions WHERE id=?',(revision,)).fetchone():
            raise ValueError('Ревизия не найдена')
        db.execute('UPDATE workshop SET current=?',(revision,))
    transact(p,switch)
    p.current=revision


def start(p,count=1):
    if p.run or not 1<=count<=100:raise ValueError('Выберите ревизию и количество от 1 до 100')
    def allocate(db):
        first=db.execute('SELECT coalesce(max(id),0)+1 FROM runs').fetchone()[0]
        state=p.state()
        state.update(done=[False]*len(p.done),notes='',soldered=[])
        date=now()
        for number in range(first,first+count):
            state['job']=dict(p.job,mounted=[],legacy=False,serial=number,batch=first,date=date[:10],stages=[['',''] for _ in p.done])
            db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?)',
                       (number,p.revision,date,date,STATUS[0],'',dump(state)))
        return first
    first=transact(p,allocate)
    p.next_number=first+count
    return first


def result(p,status,reason):
    if not p.run or status not in STATUS:raise ValueError('Выберите экземпляр')
    if status in STATUS[3:] and not reason.strip():raise ValueError('Запишите причину ошибки или брака')
    transact(p,lambda db:db.execute('UPDATE runs SET status=?,reason=?,updated=? WHERE id=?',
                                    (status,reason,now(),p.run)))
    p.status,p.reason=status,reason


def draft(p,discard=False):
    with database(p.path,True) as db:
        check(db,p)
        if discard:db.execute('DELETE FROM recovery WHERE token=?',(p.token,))
        else:db.execute('INSERT OR REPLACE INTO recovery VALUES(?,?,?,?)',
                        (p.token,p.revision,p.run,dump(p.state())))


def recovery(p):
    with database(p.path) as db:
        return db.execute('SELECT rev,unit,state FROM recovery WHERE token=?',(p.token,)).fetchone()


def log_export(p,filename,data):
    with database(p.path,True) as db:
        check(db,p)
        setup=hashlib.sha256(dump(p.state()).encode()).hexdigest()
        db.execute('INSERT INTO exports(rev,unit,created,filename,checksum,setup) VALUES(?,?,?,?,?,?)',
                   (p.revision,p.run,now(),Path(filename).name,hashlib.sha256(data).hexdigest(),setup))


def exports(p):
    with database(p.path) as db:
        return db.execute('SELECT rev,unit,created,filename,checksum,setup FROM exports ORDER BY id DESC').fetchall()
