"""Positional extension to the existing index. All FTS columns contain hashes only."""
import hashlib
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import room_index as idx
from room_index import sqlite3

SCHEMA = 2


def schema(db,src,source):
    if src not in ('main','ext'):raise ValueError('bad schema')
    db.execute(f'CREATE TABLE {src}.identity(peer INTEGER,revision TEXT,version INTEGER)')
    db.execute(f'INSERT INTO {src}.identity VALUES(?,?,?)',(source.peer,source.revision,SCHEMA))
    db.execute(f'''CREATE TABLE {src}.details(mid INTEGER PRIMARY KEY,digest TEXT NOT NULL,
        sender INTEGER,forwarded INTEGER,blocks INTEGER,native_quote INTEGER,revision TEXT)''')
    options=",content='',columnsize=0" if src=='main' else ''
    db.execute(f'CREATE VIRTUAL TABLE {src}.positions USING fts5(allx,allw,bodyx,bodyw,quotex,quotew{options})')
    if src=='ext':
        db.execute("INSERT INTO ext.positions(positions,rank) VALUES('secure-delete',1)")
        db.execute('CREATE TABLE ext.mapping(sender INTEGER PRIMARY KEY,peer INTEGER,verified INTEGER)')
        db.execute('CREATE TABLE ext.sample(mid INTEGER PRIMARY KEY,sender INTEGER,peer INTEGER)')


def check(db,src,source):
    if db.execute(f'SELECT * FROM {src}.identity').fetchall()!=[(source.peer,source.revision,SCHEMA)]:
        raise PermissionError('Foreign extension')


def split_export(m):
    entities=m.get('text_entities') or []
    if not entities or ''.join(e['text'] for e in entities)!=m['text']:
        return [m['text']],[]
    body=[''];quotes=[]
    for e in entities:
        if e['type'] in ('blockquote','expandable_blockquote'):
            quotes.append(e['text']);body.append('')
        else:body[-1]+=e['text']
    return body,quotes


def columns(parts):
    # Separate distinct spans, so phrases cannot bridge a quotation boundary.
    return tuple(' gap '.join(' '.join(idx.terms(part,kind)) for part in parts) for kind in ('exact','word'))


def put(db,src,m):
    mid=m['mid'];body=m['body'];sender=m.get('sender')
    if sender is not None and (type(sender) is not int or not sender or abs(sender)>=2**53):
        raise ValueError('Invalid sender')
    own=m.get('spans',[body]);quotes=m.get('blocks',[]);native=m.get('quote','')
    digest=hashlib.sha256(body.encode()).hexdigest()
    stamp=hashlib.sha256(json.dumps([digest,sender,m.get('forwarded',False),quotes,native,m.get('parent')],ensure_ascii=False).encode()).hexdigest()
    if src=='ext':
        if db.execute('SELECT revision FROM ext.details WHERE mid=?',(mid,)).fetchone()==(stamp,):return
        remove(db,mid)
    db.execute(f'INSERT INTO {src}.details VALUES(?,?,?,?,?,?,?)',
               (mid,digest,sender,int(bool(m.get('forwarded'))),int(bool(quotes)),int(bool(native)),stamp))
    # Body = non-blockquote spans, not a claim that the sender composed the text.
    full=columns([body]);plain=columns(own) if quotes else full
    quote=columns(quotes+([native] if native else []))
    db.execute(f'INSERT INTO {src}.positions(rowid,allx,allw,bodyx,bodyw,quotex,quotew) VALUES(?,?,?,?,?,?,?)',
               (mid,*full,*plain,*quote))


def remove(db,mid):
    db.execute('DELETE FROM ext.positions WHERE rowid=?',(mid,))
    db.execute('DELETE FROM ext.details WHERE mid=?',(mid,))


def build_features(data,source,index,seed):
    os.close(os.open(seed,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))
    db=sqlite3.connect(seed,uri=True)
    try:
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('ATTACH DATABASE ? AS old',(index.as_uri()+'?mode=ro&immutable=1',))
        if db.execute('SELECT * FROM old.source').fetchall()!=[(source.peer,source.revision)]:raise ValueError('Wrong seed')
        old=dict((mid,(sent,parent,digest)) for mid,sent,parent,digest in db.execute('SELECT * FROM old.messages'))
        n=len(old)
        with db:
            db.execute('BEGIN IMMEDIATE');schema(db,'main',source)
            for m in data['messages']:
                if m['type']=='service':continue
                mid=m['id'];parent=m.get('reply_to_message_id');body=m['text']
                if old.pop(mid)!=(int(m['date_unixtime']),parent,hashlib.sha256(body.encode()).hexdigest()):
                    raise ValueError('Migration mismatch')
                plain,quotes=split_export(m)
                put(db,'main',dict(mid=mid,body=body,parent=parent,sender=m['from_id'],spans=plain,blocks=quotes,
                                   forwarded='forwarded_from' in m))
            if old:raise ValueError('Incomplete migration')
            db.execute('CREATE INDEX by_sender ON details(sender,mid DESC)')
            db.execute("INSERT INTO positions(positions) VALUES('optimize')")
            db.execute("INSERT INTO positions(positions) VALUES('integrity-check')")
        if db.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:raise ValueError('Bad index')
        checks=0
        for text in ('память','контекст','Александрия','и','привет','библиотека','ответ','проект','станция'):
            for k,c in [('exact','allx'),('word','allw')]:
                term=next(idx.terms(text,k))
                a=db.execute('SELECT rowid FROM old.words WHERE words MATCH ? ORDER BY rowid',(term,)).fetchall()
                b=db.execute('SELECT rowid FROM positions WHERE positions MATCH ? ORDER BY rowid',(c+':'+term,)).fetchall()
                if a!=b:raise ValueError('Query mismatch')
                checks+=1
        print(json.dumps(dict(verified_ids_links_digests=n,control_queries=checks,integrity='ok')))
    finally:db.close()


def attach(db,source):
    idx.check_private(source.extra)
    db.execute('ATTACH DATABASE ? AS ext',(source.extra.as_uri()+'?mode=rwc',))
    db.execute('ATTACH DATABASE ? AS seed',(source.seed.as_uri()+'?mode=ro&immutable=1',))
    db.execute('ATTACH DATABASE ? AS baseidx',(source.index.as_uri()+'?mode=ro&immutable=1',))
    check(db,'seed',source)
    if not db.execute("SELECT 1 FROM ext.sqlite_schema WHERE name='identity'").fetchone():
        with db:
            db.execute('BEGIN IMMEDIATE');schema(db,'ext',source)
    check(db,'ext',source)


def sample_ids(db,floor,minimum):
    # Work in complete author batches, most frequent first. No bit or display-name guesses.
    groups=db.execute('''SELECT d.sender FROM seed.details d JOIN baseidx.messages m USING(mid)
        WHERE d.mid>? AND m.sent>=? AND NOT EXISTS (SELECT 1 FROM ext.mapping x WHERE x.sender=d.sender)
        GROUP BY d.sender ORDER BY count(*) DESC,d.sender LIMIT 48''',(minimum,floor)).fetchall()
    ids=[]
    for key, in groups:
        samples=[mid for mid, in db.execute('''SELECT d.mid FROM seed.details d JOIN baseidx.messages m USING(mid)
            WHERE d.sender=? AND d.mid>? AND m.sent>=? ORDER BY d.mid DESC LIMIT 3''',(key,minimum,floor))]
        if len(ids)+len(samples)>48:break
        ids.extend(samples)
    return ids


def map_authors(db,rows,floor,minimum):
    if not rows:return
    if len(rows)>48:raise ValueError('Too many samples')
    touched=set()
    for item in rows:
        mid=item['mid']
        row=db.execute('''SELECT d.sender,m.sent,m.digest FROM seed.details d
              JOIN baseidx.messages m USING(mid) WHERE m.mid=? AND m.sent>=? AND m.mid>?''',(mid,floor,minimum)).fetchone()
        if not row:raise ValueError('Wrong sample')
        peer=item.get('sender') if (item.get('sent'),item.get('digest'))==row[1:] else None
        if type(peer) is not int or not 0<abs(peer)<2**53:peer=None
        db.execute('INSERT OR REPLACE INTO ext.sample VALUES(?,?,?)',(mid,row[0],peer))
        touched.add(row[0])
    for key in touched:
        peers=[r[0] for r in db.execute('SELECT peer FROM ext.sample WHERE sender=? AND peer IS NOT NULL',(key,))]
        db.execute('INSERT OR REPLACE INTO ext.mapping VALUES(?,?,?)',
                   (key,peers[0] if len(set(peers))==1 else None,len(peers)))


if __name__=='__main__':
    if sys.argv[1:]!=['--build']:raise SystemExit(2)
    room=idx.catalog.ROOM
    build_features(idx.validated(sys.stdin.buffer.read(),room),room,room.index,room.seed)
