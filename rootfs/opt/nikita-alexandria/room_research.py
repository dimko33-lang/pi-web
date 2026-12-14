"""Local metadata and positional search. Only the Telegram broker may hydrate hits."""
import json
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import room_features as f
import room_index as idx
from room_index import sqlite3, utc
from room_studies import opened, number

# Do not materialize hundreds of thousands of hashes or a second set of graph dictionaries.
@dataclass(slots=True)
class Row:
    sent:int
    parent:int | None
    sender:int | None
    forwarded:int | None
    blocks:int | None
    native:int | None
    source:str
    root:int
    depth:int=0
    children:int=0

FILTERS={'query','author','sender_id','reply_to','start','end','exact_forms','phrase','any_words',
         'exclude_words','exclude_phrase','near','field','origin','thread_id'}


def text_terms(text,kind):
    if not isinstance(text,str) or not 1<=len(text)<=180:raise ValueError('Нужно от 1 до 180 символов.')
    terms=list(idx.terms(text,kind))
    if not 1<=len(terms)<=24:raise ValueError('Нужно от 1 до 24 слов.')
    return terms


def expressions(p):
    field=p.get('field','message')
    if field not in ('message','body','quote'):raise ValueError('field: message, body или quote.')
    prefix={'message':'all','body':'body','quote':'quote'}[field]
    if 'near' in p and not p.get('query'):raise ValueError('near требует query.')
    for key in ('query','any_words','exclude_words','phrase','exclude_phrase'):
        if key not in p:continue
        phrase=key.endswith('phrase')
        exact=phrase or p.get('exact_forms',False)
        terms=text_terms(p[key],'exact' if exact else 'word')
        column=prefix+('x' if exact else 'w')
        if phrase:expr='"'+' '.join(terms)+'"'
        elif key=='query' and 'near' in p:
            if len(terms)<2:raise ValueError('Для near нужны хотя бы два слова.')
            expr='NEAR('+' '.join(terms)+', '+str(number(p['near'],0,24))+')'
        else:expr='(' + (' AND ' if key=='query' else ' OR ').join(terms)+')'
        # Only hashes and generated syntax reach MATCH. Old postings also cover not-yet-audited rows.
        simple=field=='message' and not phrase and not (key=='query' and 'near' in p)
        yield (simple,expr if simple else column+' : '+expr,key.startswith('exclude'))
    if 'author' in p:yield True,' AND '.join(text_terms(p['author'],'name')),False


def attach(db,path,alias,frozen):
    db.execute('ATTACH DATABASE ? AS '+alias,(path.as_uri()+'?mode=ro'+('&immutable=1' if frozen else ''),))


class Catalog:
    def __init__(self,db,p):
        self.db=db
        source=self.source=idx.catalog.source(p['peer'])
        for path in (source.live,source.extra):idx.check_private(path)
        attach(db,source.index,'baseidx',True);attach(db,source.seed,'seed',True)
        self.sources=[('baseidx','seed')]
        if source.live.exists():
            attach(db,source.live,'fresh',False)
            extra=source.extra.exists()
            if extra:attach(db,source.extra,'ext',False)
            self.sources.append(('fresh','ext' if extra else None))
        db.executescript('PRAGMA temp_store=MEMORY; PRAGMA query_only=ON; BEGIN;')
        if db.execute('SELECT * FROM baseidx.source').fetchall()!=[(source.peer,source.revision)]:raise PermissionError('Wrong seed')
        f.check(db,'seed',source)
        base=db.execute('SELECT max(mid) FROM baseidx.messages').fetchone()[0]
        checked=backlog=None;mapping={}
        if len(self.sources)>1:
            peer,rev,floor,checked,backlog=db.execute('SELECT peer,revision,base,checked,backlog FROM fresh.progress WHERE singleton=1').fetchone()
            if (peer,rev,floor)!=(source.peer,source.revision,base):raise PermissionError('Wrong sync database')
            if self.sources[-1][1]:
                f.check(db,'ext',source)
                mapping=dict(db.execute('SELECT sender,peer FROM ext.mapping WHERE verified>0'))
        since=(number(p['since'],0,2**53-1)+999)//1000
        minimum=number(p.get('min_id',0),0,2**31-1)
        ceiling=number(p.get('ceiling',2**31-1),0,2**31-1)
        until=number(p.get('until',2**31-1),0,2**31-1)
        self.rows={};missing=unresolved=0
        self.meta=dict(self.sources)
        for src,meta in self.sources:
            detail='d.sender,d.forwarded,d.blocks,d.native_quote' if meta else 'NULL,NULL,NULL,NULL'
            join=f'LEFT JOIN {meta}.details d ON d.mid=m.mid AND d.digest=m.digest' if meta else ''
            sql=f'''SELECT m.mid,m.sent,m.parent,{detail} FROM {src}.messages m {join}
                WHERE m.sent BETWEEN ? AND ? AND m.mid>? AND m.mid<=? ORDER BY m.mid'''
            for mid,sent,parent,author,fw,bq,nq in db.execute(sql,(since,until,minimum,ceiling)):
                if (src=='fresh')!=(mid>base) or (parent is not None and not 0<parent<mid):
                    raise ValueError('Нарушена целостность индекса.')
                if src=='baseidx':author=mapping.get(author)
                if fw is None:missing+=1
                row=self.rows[mid]=Row(sent,parent,author,fw,bq,nq,src,mid)
                if parent is not None:
                    ancestor=self.rows.get(parent)
                    if ancestor is None:unresolved+=1
                    else:
                        row.root=ancestor.root;row.depth=ancestor.depth+1;ancestor.children+=1
        times=[r.sent for r in self.rows.values()]
        self.status=dict(indexed=len(times),first_utc=utc(min(times,default=None)),last_utc=utc(max(times,default=None)),
            incremental=sum(i>base for i in self.rows),last_sync_utc=utc(checked),catching_up=bool(backlog) if checked else None,
            history_complete=None,coverage='catching_up' if backlog else 'indexed_not_fully_audited',
            boundary=p.get('boundary','live'),after_id=minimum,through_id=p.get('ceiling'),through_utc=utc(until) if 'until' in p else None,
            unresolved_parents=unresolved,missing_details=missing,unknown_sender=sum(r.sender is None for r in self.rows.values()),
            id_discontinuities=sum(b>a+1 for a,b in zip(self.rows,list(self.rows)[1:])),
            notice='Индекс, не сверка Telegram. Разрывы номеров и отсутствующие родители не доказывают удаление.')

    def digest(self,mid):
        src=self.rows[mid].source
        return self.db.execute(f'SELECT digest FROM {src}.messages WHERE mid=?',(mid,)).fetchone()[0]

    def revision(self,mid):
        row=self.rows[mid];meta=self.meta[row.source]
        if row.forwarded is None:return self.digest(mid)
        return self.db.execute(f'SELECT revision FROM {meta}.details WHERE mid=?',(mid,)).fetchone()[0]

    def match(self,p):
        ids=set(self.rows)
        if 'thread_id' in p:
            ref=self.rows.get(number(p['thread_id'],1,2**31-1))
            ids={mid for mid in ids if ref and self.rows[mid].root==ref.root}
        if 'sender_id' in p:
            v=p['sender_id']
            if not isinstance(v,str) or not re.fullmatch(r'-?[1-9][0-9]{0,15}',v):raise ValueError('sender_id — строка Telegram ID.')
            ids={mid for mid in ids if self.rows[mid].sender==int(v)}
        if 'reply_to' in p:
            parent=number(p['reply_to'],1,2**31-1)
            ids={mid for mid in ids if self.rows[mid].parent==parent}
        start,end=p.get('start',0),p.get('end',2**31)
        if start>=end:raise ValueError('Проверь даты.')
        if 'start' in p or 'end' in p:ids={mid for mid in ids if start<=self.rows[mid].sent<end}
        if 'origin' in p:
            kind=p['origin']
            if kind not in ('forwarded','posted','blockquote','native_quote'):raise ValueError('Проверь origin.')
            ids={mid for mid in ids if self.origin(self.rows[mid],kind)}
        for simple,expr,exclude in expressions(p):
            if not simple:ids={i for i in ids if self.rows[i].forwarded is not None}
            matches=set()
            for src,meta in self.sources:
                if not simple and not meta:continue
                table,alias=('words',src) if simple else ('positions',meta)
                hits=self.db.execute(f'SELECT rowid FROM {alias}.{table} WHERE {table} MATCH ?',(expr,))
                matches.update(mid for mid, in hits if mid in ids and (simple or self.rows[mid].source==src))
            ids=ids-matches if exclude else ids&matches
        return ids

    @staticmethod
    def origin(r,kind):
        return {'forwarded':r.forwarded==1,'posted':r.forwarded==0,'blockquote':r.blocks,'native_quote':r.native}[kind]

    def summary(self,ids):
        times=[self.rows[i].sent for i in ids]
        return dict(index_matches=len(ids),authors=len({self.rows[i].sender for i in ids}-{None}),
                    unknown_author_rows=sum(self.rows[i].sender is None for i in ids),
                    threads=len({self.rows[i].root for i in ids}),first_utc=utc(min(times,default=None)),
                    last_utc=utc(max(times,default=None)),max_depth=max((self.rows[i].depth for i in ids),default=None),
                    basis='scoped_index_not_verified')

    def stats(self,ids,p,limit):
        group=p.get('group','day');buckets=defaultdict(list);dates={}
        if group not in ('day','month','author','thread','origin'):raise ValueError('Проверь группировку.')
        for i in ids:
            r=self.rows[i]
            if group=='author':key=str(r.sender) if r.sender is not None else 'unknown'
            elif group=='thread':key=r.root
            elif group=='origin':key={0:'posted',1:'forwarded',None:'unknown'}[r.forwarded]
            else:
                day=r.sent//86400
                if day not in dates:dates[day]=utc(r.sent)[:10 if group=='day' else 7]
                key=dates[day]
            buckets[key].append(i)
        rows=[]
        for key,mids in buckets.items():
            item=dict(key=key,count=len(mids),first_id=min(mids),last_id=max(mids))
            if group=='thread':
                item.update(participants=len({self.rows[i].sender for i in mids}-{None}),
                    max_depth=max(self.rows[i].depth for i in mids),max_children=max(self.rows[i].children for i in mids),
                    incomplete_root=bool(self.rows[key].parent))
            rows.append(item)
        order=p.get('order','count')
        if order not in ('count','key','branches','depth') or (order in ('branches','depth') and group!='thread'):
            raise ValueError('Проверь сортировку.')
        col={'branches':'max_children','depth':'max_depth'}.get(order,order)
        rows.sort(key=lambda r:r['key'] if order=='key' else (-r[col],-r['count'],r['key']))
        offset=number(p.get('offset',0),0,2**31-1)
        return dict(group=group,buckets=rows[offset:offset+limit],more=offset+limit<len(rows))

    def query(self,p):
        op=p['operation'];limit=number(p.get('limit',10),1,20)
        if p['peer']!=self.source.peer:raise PermissionError('Foreign group')
        result=dict(peer=self.source.peer,archive=self.status)
        if op=='archive_status':return result
        filters={k:v for k,v in p.items() if k in FILTERS}
        if op=='archive_set':
            with opened(self.source,p.get('scope')) as s:result.update(s.execute(self,p,filters))
            return result
        if op=='archive_tree':
            if 'thread_id' not in p:raise ValueError('Нужен thread_id.')
            p['earliest']=True
        ids=self.match(filters)
        if 'selection' in p:
            with opened(self.source,p.get('scope')) as s:
                ids &= s.members(self,p['selection'])
                if p.get('resume') and 'after' not in p:
                    mark=s.get(p['selection'])['bookmark']
                    if not mark:raise ValueError('В выборке нет закладки.')
                    p['after']=mark
        result['summary']=self.summary(ids)
        if op=='archive_count':return result
        if op=='archive_stats':return dict(result,**self.stats(ids,p,limit))
        if op not in ('archive_search','archive_tree','archive_verify'):raise ValueError('Неизвестная операция.')
        asc=p.get('earliest',False)
        if 'after' in p:ids={i for i in ids if (i>p['after'] if asc else i<p['after'])}
        hits=[]
        for i in sorted(ids,reverse=not asc)[:60]:
            r=self.rows[i]
            hits.append([i,r.sent,self.digest(i),r.sender,r.forwarded,r.blocks,r.native,r.root,r.depth,r.children])
        return dict(result,hits=hits,more=len(ids)>len(hits))


def main():
    os.umask(0o077)
    p=json.loads(sys.stdin.buffer.read(16384))
    db=sqlite3.connect(':memory:',uri=True,timeout=3)
    try:
        result=Catalog(db,p).query(p)
        print(json.dumps(result,ensure_ascii=False,separators=(',',':')))
    finally:db.close()


if __name__=='__main__':
    try:main()
    except ValueError as exc:
        print(json.dumps({'error':str(exc)[:160]}))
