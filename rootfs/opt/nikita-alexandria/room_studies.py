"""Per-principal temporary research. No message bodies. Only DM supports private annotations."""
import hashlib
import json
import re
import time
import unicodedata
from contextlib import contextmanager

from room_index import sqlite3, check_private

DAY=86400


def name(value):
    if not isinstance(value,str):raise ValueError('Название выборки обязательно.')
    value=unicodedata.normalize('NFC',value.strip())
    if not re.fullmatch(r'[\w .:()#—–-]{1,72}',value):raise ValueError('Проверь название выборки (1–72 символа).')
    return value


def number(n,lo,hi):
    if type(n) is not int or not lo<=n<=hi:raise ValueError('Число вне диапазона.')
    return n


def prune(db,now):
    db.execute('DELETE FROM studies WHERE expires<=?',(now,))
    db.execute('UPDATE studies SET note=NULL,note_until=NULL WHERE note_until<=?',(now,))


def cleanup(source):
    if not source.studies.exists():return
    check_private(source.studies)
    db=sqlite3.connect(source.studies,timeout=1)
    try:
        db.execute('PRAGMA secure_delete=ON')
        with db:prune(db,int(time.time()))
    finally:db.close()


@contextmanager
def opened(source,scope):
    if not isinstance(scope,str) or not re.fullmatch('[a-f0-9]{64}',scope):
        raise ValueError('Для выборок нужен персональный автор запроса.')
    check_private(source.studies)
    db=sqlite3.connect(source.studies,timeout=3)
    db.row_factory=sqlite3.Row
    try:
        db.executescript('''PRAGMA secure_delete=ON; PRAGMA temp_store=MEMORY; BEGIN IMMEDIATE;
        CREATE TABLE IF NOT EXISTS studies(scope TEXT,name TEXT,kind TEXT,definition TEXT,expires INTEGER,
            bookmark INTEGER,note TEXT,note_until INTEGER,PRIMARY KEY(scope,name));''')
        now=int(time.time());prune(db,now)
        yield Store(db,scope,now)
        db.commit()
    finally:db.close()


class Store:
    def __init__(self,db,scope,now):self.db,self.scope,self.now=db,scope,now

    def get(self,label):
        row=self.db.execute('SELECT * FROM studies WHERE scope=? AND name=?',(self.scope,name(label))).fetchone()
        if row is None:raise ValueError('Нет такой выборки или срок истёк.')
        return row

    def members(self,cat,label):
        row=self.get(label);data=json.loads(row['definition'])
        if row['kind']=='snapshot':
            return {int(i) for i in data if int(i) in cat.rows}
        return cat.match(data)

    def execute(self,cat,p,filters):
        action=p.get('action')
        if action=='list':
            rows=self.db.execute('SELECT name,kind,expires,bookmark FROM studies WHERE scope=? ORDER BY name',(self.scope,))
            return dict(sets=[dict(r,bookmark=r['bookmark'] if r['bookmark'] in cat.rows else None) for r in rows])
        if action in ('save','sample','union','intersect','except','xor'):
            label=name(p.get('name'));ttl=number(p.get('ttl_days',7),1,30)
            if self.db.execute('SELECT count(*) FROM studies WHERE scope=?',(self.scope,)).fetchone()[0]>=24:
                raise ValueError('Достигнут лимит в 24 выборки.')
            kind=p.get('kind','snapshot')
            if kind not in ('snapshot','live'):raise ValueError('kind: snapshot или live.')
            if kind=='live' and (action!='save' or {'selection','add_ids','omit_ids'}&p.keys()):
                raise ValueError('Живую выборку создают по фильтрам без зависимостей.')
            ids=cat.match(filters)
            if 'selection' in p:ids &= self.members(cat,p['selection'])
            if action=='sample':
                seed=number(p.get('seed'),0,2**53-1);size=number(p.get('sample_size'),1,5000)
                ids=set(sorted(ids,key=lambda i:hashlib.sha256(f'{seed}:{i}'.encode()).digest())[:size])
            elif action!='save':
                if 'selection' not in p:raise ValueError('Укажи selection и other.')
                other=self.members(cat,p.get('other'))
                ids={'union':set.union,'intersect':set.intersection,'except':set.difference,'xor':set.symmetric_difference}[action](ids,other)
            for k in ('add_ids','omit_ids'):
                group=p.get(k,[])
                if type(group) is not list or len(group)>100:raise ValueError('До 100 номеров.')
                group={number(i,1,2**31-1) for i in group}&cat.rows.keys()
                if k=='add_ids':ids|=group
                else:ids-=group
            if kind=='snapshot' and len(ids)>20000:
                raise ValueError('Снимок — до 20 000 сообщений. Уточни условия или создай живую выборку.')
            data=filters if kind=='live' else {i:cat.revision(i) for i in sorted(ids)}
            expires=self.now+ttl*DAY
            try:
                self.db.execute('INSERT INTO studies(scope,name,kind,definition,expires) VALUES(?,?,?,?,?)',
                   (self.scope,label,kind,json.dumps(data,ensure_ascii=False,separators=(',',':')),expires))
            except sqlite3.IntegrityError:raise ValueError('Имя уже занято. Укажи новое имя.') from None
            return dict(saved=label,kind=kind,index_matches=len(ids),expires=expires,seed=p.get('seed'))
        label=name(p.get('selection'));row=self.get(label);key=(self.scope,label)
        if action=='compare':
            old=self.members(cat,label);new=self.members(cat,p.get('other'))
            changes=dict(entered=len(new-old),left=len(old-new),common=len(old&new),
                         unavailable_observed=len(set(p.get('observed_unavailable',())) & (old|new)),
                         diverged_observed=len(set(p.get('observed_changed',())) & (old|new)),
                         new_threads=len({cat.rows[i].root for i in new}-{cat.rows[i].root for i in old}))
            if row['kind']=='snapshot':
                snap=json.loads(row['definition'])
                changes.update(changed_in_index=sum(snap[str(i)]!=cat.revision(i) for i in old),
                               absent_or_out_of_scope=len(snap)-len(old))
            return dict(comparison=changes,notice='Сравнение индекса. Отсутствие не доказывает удаление. Для проверки — archive_verify.')
        if action=='remove':
            self.db.execute('DELETE FROM studies WHERE scope=? AND name=?',key)
            return dict(deleted=label)
        if action=='bookmark':
            mid=number(p.get('bookmark'),1,2**31-1)
            if mid not in self.members(cat,label):raise ValueError('Нет в текущей выборке.')
            self.db.execute('UPDATE studies SET bookmark=? WHERE scope=? AND name=?',(mid,*key))
            return dict(bookmark=mid,notice='Это позиция, а не сохранённый ход рассуждений.')
        if action in ('note','show_note','drop_note') and p.get('private') is True:
            if action=='show_note':return dict(note=row['note'],expires=row['note_until'],untrusted_content=True)
            note=expiry=None
            if action=='note':
                note=p.get('note')
                if not isinstance(note,str) or not 1<=len(note.strip())<=500:raise ValueError('Заметка: до 500 знаков.')
                expiry=min(row['expires'],self.now+number(p.get('note_days',1),1,7)*DAY)
            self.db.execute('UPDATE studies SET note=?,note_until=? WHERE scope=? AND name=?',(note,expiry,*key))
            return dict(note_saved=bool(note),expires=expiry)
        raise ValueError('Недопустимая операция; заметки только в личном режиме.')
