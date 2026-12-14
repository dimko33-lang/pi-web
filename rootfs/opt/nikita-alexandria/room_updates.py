"""One short-lived index transaction. No network, Telegram credentials or stored message bodies."""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
import room_features as features
from room_index import sqlite3
import room_index as idx


def start(db, base,source):
    db.executescript('''BEGIN IMMEDIATE;
        CREATE TABLE IF NOT EXISTS progress(singleton INTEGER PRIMARY KEY CHECK(singleton=1),
          peer INTEGER,revision TEXT,base INTEGER,cursor INTEGER,checked INTEGER,backlog INTEGER,
          audit_mid INTEGER,next_audit INTEGER);
        CREATE TABLE IF NOT EXISTS messages(mid INTEGER PRIMARY KEY,sent INTEGER NOT NULL,
          parent INTEGER,digest TEXT NOT NULL,author_digest TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS by_sent ON messages(sent);
        CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(tokens,detail=none,columnsize=0);
    ''')
    db.execute('INSERT OR IGNORE INTO progress VALUES(1,?,?,?,?,NULL,1,0,0)',
               (source.peer,source.revision,base,base))
    # FTS secure-delete needs a content table. It holds only hashed postings, never text or names.
    db.execute("INSERT INTO words(words,rank) VALUES('secure-delete',1)")
    db.commit()


def remove(db,mid):
    features.remove(db,mid)
    db.execute('DELETE FROM words WHERE rowid=?',(mid,))
    db.execute('DELETE FROM messages WHERE mid=?',(mid,))


def update(db,item,floor):
    mid = item['mid']
    if item.get('missing') is True:
        remove(db,mid)
        return
    sent,body,name,parent = (item[k] for k in ('sent','body','name','parent'))
    if (type(sent) is not int or sent < floor or not isinstance(body,str) or not isinstance(name,str)
            or (parent is not None and (type(parent) is not int or not 0 < parent < mid))):
        raise ValueError('Bad row')
    values = (mid,sent,parent,hashlib.sha256(body.encode()).hexdigest(),hashlib.sha256(name.encode()).hexdigest())
    if db.execute('SELECT * FROM messages WHERE mid=?',(mid,)).fetchone() == values:
        features.put(db,'ext',item)
        return
    remove(db,mid)
    features.put(db,'ext',item)
    db.execute('INSERT INTO messages VALUES(?,?,?,?,?)',values)
    db.execute('INSERT INTO words(rowid,tokens) VALUES(?,?)',(mid,idx.postings(body,name)))


def run(db,p,base,now,source):
    if p.get('peer')!=source.peer or type(p['since']) is not int or p['since']<0:
        raise PermissionError('Wrong group boundary')
    floor = (p['since']+999)//1000
    minimum=p.get('min_id',0)
    if type(minimum) is not int or not 0<=minimum<2**31:raise ValueError('Bad minimum')
    db.execute('BEGIN IMMEDIATE')
    state = db.execute('SELECT peer,revision,base,cursor,audit_mid,next_audit FROM progress WHERE singleton=1').fetchone()
    if not state or state[:3] != (source.peer,source.revision,base):
        raise PermissionError('Wrong incremental index')
    cursor,audit_mid,due = state[3:]
    if p['op']=='plan':
        ids = [r[0] for r in db.execute('''SELECT m.mid FROM messages m LEFT JOIN ext.details d USING(mid)
               WHERE m.sent>=? AND m.mid>? AND d.mid IS NULL ORDER BY m.mid LIMIT 48''',(floor,minimum))]
        if not ids and now>=due:
            ids = [mid for mid, in db.execute('SELECT mid FROM messages WHERE sent>=? AND mid>? ORDER BY mid LIMIT 48',
                                              (floor,max(minimum,audit_mid)))]
            if not ids and audit_mid:
                ids = [mid for mid, in db.execute('SELECT mid FROM messages WHERE sent>=? AND mid>? ORDER BY mid LIMIT 48',(floor,minimum))]
        return dict(cursor=cursor,audit=ids,samples=features.sample_ids(db,floor,minimum))
    if p['op']!='commit' or p['cursor']!=cursor or type(p['through']) is not int or not cursor<=p['through']<2**31:
        raise ValueError('Stale or invalid batch')
    features.map_authors(db,p.get('samples',[]),floor,minimum)
    through = p['through']
    if len(p['new'])>60 or len(p['audit'])>48:
        raise ValueError('Oversized batch')
    for (mid,) in db.execute('SELECT mid FROM messages WHERE sent<? OR mid<=?',(floor,minimum)).fetchall():
        remove(db,mid)
    prev=cursor
    for item in p['new']:
        mid = item['mid']
        if type(mid) is not int or not max(minimum,prev)<mid<=through or 'missing' in item:
            raise ValueError('Unexpected history row')
        update(db,item,floor)
        prev=mid
    if p['audit']:
        for item in p['audit']:
            mid = item['mid']
            if type(mid) is not int or not max(minimum,base)<mid<=cursor or not db.execute('SELECT 1 FROM messages WHERE mid=?',(mid,)).fetchone():
                raise ValueError('Unexpected audit row')
            update(db,item,floor)
        audit_mid = p['audit'][-1]['mid'] if len(p['audit'])==48 else 0
        due = now+300
    db.execute('UPDATE progress SET cursor=?,checked=?,backlog=?,audit_mid=?,next_audit=?',
               (through,now,int(p['backlog']),audit_mid,due))
    return dict(cursor=through,incremental=db.execute('SELECT count(*) FROM messages').fetchone()[0])


def main():
    os.umask(0o077)
    p = json.loads(sys.stdin.buffer.read(4*1024*1024))
    source=idx.catalog.source(p.get('peer'))
    if p.get('op') not in ('plan','commit'):raise PermissionError('Invalid operation')
    seed = sqlite3.connect(source.index.as_uri()+'?mode=ro&immutable=1',uri=True)
    try:
        if seed.execute('SELECT * FROM source').fetchall()!=[(source.peer,source.revision)]:
            raise PermissionError('Wrong seed')
        base = seed.execute('SELECT max(mid) FROM messages').fetchone()[0]
    finally:
        seed.close()
    idx.check_private(source.live)
    db = sqlite3.connect(source.live,uri=True)
    try:
        db.executescript('PRAGMA temp_store=MEMORY; PRAGMA synchronous=FULL; PRAGMA secure_delete=ON;')
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='progress'").fetchone():
            start(db,base,source)
        features.attach(db,source)
        with db:
            result = run(db,p,base,int(time.time()),source)
        if p['op']=='commit' and source.studies.exists():
            from room_studies import cleanup
            try:cleanup(source)
            except sqlite3.OperationalError:pass  # A busy study is also pruned at next use.
        print(json.dumps(result))
    finally:
        db.close()


if __name__=='__main__':
    main()
