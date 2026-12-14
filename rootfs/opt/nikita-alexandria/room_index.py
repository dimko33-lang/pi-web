"""Immutable Room export plus private incremental index. Neither stores retrievable bodies."""
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = Path('/opt/nikita-alexandria')
sys.path[:0] = [str(HERE), str(LIB), str(LIB/'vendor')]
import group_catalog as catalog
import sqlite3
from storage import TOKEN, RUSSIAN, lemma

# Backward-compatible standalone Room reader; shared workers pass the pinned source explicitly.
ROOM = catalog.ROOM.peer
REVISION = catalog.ROOM.revision
INDEX = catalog.ROOM.index
LIVE = catalog.ROOM.live
normal = lru_cache(160000)(lemma)


def terms(text, kind):
    for word in TOKEN.findall(text.casefold()):
        if kind == 'word' and RUSSIAN.fullmatch(word):
            word = normal(word)
        # Distinguish exact forms, lemmas and sender names; never accept FTS operators.
        yield hashlib.blake2s((kind+':'+word.replace('ё','е')).encode(), digest_size=16).hexdigest()


def postings(body, name):
    tokens = set(terms(body, 'word')) | set(terms(body, 'exact')) | set(terms(name, 'name'))
    return ' '.join(sorted(tokens))


def check_private(path):
    parent = path.parent.lstat()
    if path.parent.is_symlink() or parent.st_uid != os.getuid() or parent.st_mode & 0o077:
        raise PermissionError('Unsafe index directory')
    if path.is_symlink():
        raise PermissionError('Unsafe index path')
    if path.exists():
        info = path.lstat()
        if not path.is_file() or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1:
            raise PermissionError('Unsafe index file')


def validated(raw, source):
    if hashlib.sha256(raw).hexdigest()!=source.revision:raise ValueError('Different export')
    doc=json.loads(raw)
    channel=-source.peer-10**12
    if (doc['type']!=source.kind or type(doc['id']) is not int
            or doc['id'] not in (channel,(2<<32)+channel,source.peer)):
        raise ValueError('Wrong group export')
    # Desktop can represent formatted text as a list and sender IDs as userNNN.
    # Sender numbers here are opaque grouping keys, not proof of authorship.
    if not isinstance(doc.get('messages'),list):raise ValueError('Expected a single group export')
    senders={}
    for m in doc['messages']:
        if m.get('type')=='service':continue
        body=m['text']
        if isinstance(body,list):
            m['text']=''.join(part if isinstance(part,str) else part['text'] for part in body)
            if not m.get('text_entities'):
                m['text_entities']=[{'type':'plain','text':p} if isinstance(p,str) else p for p in body]
        if not isinstance(m['text'],str):raise ValueError('Invalid text')
        author=m.get('from_id')
        if type(author) not in (int,str) or not author:raise ValueError('Missing sender identifier')
        m['from_id']=senders.setdefault(author,len(senders)+1)
        if m.get('from') is None:m['from']=''
    if not senders:raise ValueError('No messages in this export')
    return doc


def build(raw, path):
    return build_index(validated(raw,catalog.ROOM),catalog.ROOM,path)


def build_index(doc,source,path):
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    db = sqlite3.connect(path)
    try:
        db.executescript('''PRAGMA temp_store=MEMORY;
            CREATE TABLE source(peer INTEGER, revision TEXT);
            CREATE TABLE messages(mid INTEGER PRIMARY KEY, sent INTEGER NOT NULL, parent INTEGER, digest TEXT NOT NULL);
            CREATE VIRTUAL TABLE words USING fts5(tokens,content='',detail=none,columnsize=0);''')
        with db:
            db.execute('INSERT INTO source VALUES(?,?)', (source.peer,source.revision))
            for m in doc['messages']:
                if m['type'] == 'service':
                    continue
                mid, sent, parent = m['id'], int(m['date_unixtime']), m.get('reply_to_message_id')
                if (m['type'] != 'message' or type(mid) is not int or not 0 < mid < 2**31 or sent <= 0
                        or (parent is not None and (type(parent) is not int or not 0 < parent < mid))
                        or m.get('noforwards') or m.get('reply_to_peer_id')):
                    raise ValueError('Unexpected group message')
                body = m['text']
                db.execute('INSERT INTO messages VALUES(?,?,?,?)', (mid,sent,parent,hashlib.sha256(body.encode()).hexdigest()))
                db.execute('INSERT INTO words(rowid,tokens) VALUES(?,?)', (mid,postings(body,m['from'])))
            db.execute("INSERT INTO words(words) VALUES('optimize')")
            db.execute("INSERT INTO words(words) VALUES('integrity-check')")
        if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise ValueError('Index not ready')
        return db.execute('SELECT count(*) FROM messages').fetchone()[0]
    finally:
        db.close()


def utc(stamp):
    return datetime.fromtimestamp(stamp,timezone.utc).isoformat() if stamp is not None else None


def lookup(db, request):
    db.executescript('PRAGMA query_only=ON; PRAGMA temp_store=MEMORY;')
    if (request['peer'] != ROOM or db.execute('SELECT * FROM source').fetchall() != [(ROOM,REVISION)]):
        raise PermissionError('Wrong source')
    since = request['since']
    if type(since) is not int or since < 0:
        raise ValueError('Bad cutoff')
    floor = (since+999)//1000
    check_private(LIVE)
    sources = ['main']
    checked = None
    backlog = None
    if LIVE.exists():
        db.execute('ATTACH DATABASE ? AS fresh',(LIVE.as_uri()+'?mode=ro',))
        db.execute('BEGIN')
        peer,revision,base,checked,backlog = db.execute(
            'SELECT peer,revision,base,checked,backlog FROM fresh.progress WHERE singleton=1').fetchone()
        if (peer,revision,base) != (ROOM,REVISION,db.execute('SELECT max(mid) FROM main.messages').fetchone()[0]):
            raise PermissionError('Wrong incremental index')
        sources.append('fresh')
    counts = [db.execute(f'SELECT count(*),min(sent),max(sent) FROM {src}.messages WHERE sent>=?',
                         (floor,)).fetchone() for src in sources]
    lo = min((a for n,a,b in counts if n),default=None)
    hi = max((b for n,a,b in counts if n),default=None)
    count = sum(n for n,_,_ in counts)
    result = dict(peer=ROOM,archive=dict(indexed=count,first_utc=utc(lo),last_utc=utc(hi),history_complete=None,
        incremental=count-counts[0][0],last_sync_utc=utc(checked),catching_up=bool(backlog) if checked else None))
    if request['operation'] == 'archive_status':
        return result
    n = request['limit']
    if request['operation'] != 'archive_search' or type(n) is not int or not 1 <= n <= 20:
        raise ValueError('Bad request')
    clauses, args = ['sent>=?'], [floor]
    for field, test in [('start','sent>=?'), ('end','sent<?'), ('reply_to','parent=?')]:
        if field in request:
            clauses.append(test)
            args.append(request[field])
    words = set()
    for field, kind in [('query','exact' if request.get('exact_forms') else 'word'),('author','name')]:
        if field in request:
            tokens = set(terms(request[field],kind))
            if not 1 <= len(tokens) <= 24:
                raise ValueError('Bad terms')
            words.update(tokens)
    if words:
        clauses.append('mid IN (SELECT rowid FROM {source}.words WHERE words MATCH ?)')
        args.append(' AND '.join(sorted(words)))
    ascending = request.get('earliest',False)
    if 'after' in request:
        clauses.append('mid>?' if ascending else 'mid<?')
        args.append(request['after'])
    # The writer only accepts IDs strictly beyond the immutable export's upper bound.
    part = 'SELECT mid,sent,digest FROM {source}.messages WHERE '+' AND '.join(clauses)
    sql = ' UNION ALL '.join(part.format(source=src) for src in sources)
    sql += ' ORDER BY mid '+('ASC' if ascending else 'DESC')+' LIMIT ?'
    rows = db.execute(sql,(*args * len(sources),n+1)).fetchall()
    return dict(result, hits=rows[:n], more=len(rows)>n)


def main():
    if sys.argv[1:] == ['--build']:
        print(json.dumps({'indexed':build(sys.stdin.buffer.read(),INDEX)}))
        return
    if sys.argv[1:]:
        raise ValueError('Unexpected arguments')
    db = sqlite3.connect(INDEX.as_uri()+'?mode=ro&immutable=1',uri=True)
    try:
        print(json.dumps(lookup(db,json.loads(sys.stdin.buffer.read(4096)))))
    finally:
        db.close()


if __name__ == '__main__':
    main()
