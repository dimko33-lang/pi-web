"""Read facade. Audience comes from the trusted caller, not from search parameters."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from secrets import token_hex

from source import Audience
from storage import FIELDS, Store
from sync import Synchronizer


@dataclass(frozen=True)
class Filter:
    author: int = None
    topic: int = None
    parent: int = None
    start: int = None
    end: int = None
    terms: str = ''
    exact_forms: bool = False


def _limit(n):
    if type(n) is not int or not 1 <= n <= 200:
        raise ValueError('Page size must be 1..200')
    return n


class Library(Store):
    def _coverage(self):
        s = self._state()
        count = self.db.execute('SELECT count(*) FROM messages').fetchone()[0]
        start = self.db.execute('SELECT min(sent) FROM messages').fetchone()[0]
        end = self.db.execute('SELECT max(sent) FROM messages').fetchone()[0]
        latest = self.db.execute('SELECT max(mid) FROM messages').fetchone()[0]
        gaps = self.db.execute('SELECT count(*) FROM gaps').fetchone()[0]
        return dict(chat=self.grant.chat, source=self.grant.title, indexed=count,
                    period_utc=[start, end], since_utc=s['cutoff'], synced_utc=s['synced'],
                    audited_utc=s['audited'], phase=s['phase'], last_error=s['problem'],
                    scan_through=s['scanned'], scan_ceiling=s['ceiling'], feed_cursor=s['feed'],
                    last_indexed_id=latest, library_seq=s['serial'], checked_utc=self.now(),
                    known_gap_count=gaps, gaps=[list(r) for r in self.db.execute('SELECT * FROM gaps ORDER BY lo LIMIT 20')],
                    history_complete=None, auto=self.grant.auto, media_stored=False,
                    notice='Полнота истории не подтверждена. Выводы относятся только к доступной выборке.')

    def _answer(self, reader, via='local', **result):
        coverage = self._coverage()
        self._check(reader)
        return dict(via=via, coverage=coverage, **result)

    def status(self, reader: Audience):
        self._reader(reader)
        return self._answer(reader)

    def _where(self, f):
        parts, args = [], []
        for field in ('author', 'topic', 'parent'):
            value = getattr(f, field)
            if value is not None:
                parts.append(field+'=?')
                args.append(value)
        for op, value in (('>=', f.start), ('<', f.end)):
            if value is not None:
                parts.append('sent'+op+'?')
                args.append(value)
        if f.terms:
            if len(f.terms) > 400:
                raise ValueError('Query too long')
            terms = self.tokens(f.terms, normalise=not f.exact_forms)
            if not 1 <= len(terms) <= 24:
                raise ValueError('Use 1..24 words')
            column = 'text' if f.exact_forms else 'lemmas'
            # User input never becomes raw FTS syntax. All terms must occur.
            args.append(column+' : ('+' AND '.join('"'+w+'"' for w in terms)+')')
            parts.append('mid IN (SELECT rowid FROM words WHERE words MATCH ?)')
        return (' AND '.join(parts) or '1'), args

    def search(self, reader, filters=Filter(), *, limit=50, before=None, snapshot=None):
        self._reader(reader)
        version = self._state()['serial']
        if snapshot is not None and version != snapshot:
            raise ValueError('Index changed; restart or label the results as a rolling sample')
        where, args = self._where(filters)
        if before is not None:
            where += ' AND mid<?'
            args.append(before)
        rows = self.db.execute('SELECT '+FIELDS+' FROM messages WHERE '+where+' ORDER BY mid DESC LIMIT ?',
                               (*args, _limit(limit)+1)).fetchall()
        return self._answer(reader, rows=[dict(row) for row in rows[:limit]], snapshot=version,
                            next_before=rows[limit-1]['mid'] if len(rows) > limit else None)

    def stats(self, reader, filters=Filter(), *, group='month', limit=100):
        self._reader(reader)
        key = {'month': "strftime('%Y-%m',sent,'unixepoch')", 'day': "date(sent,'unixepoch')",
               'author': 'author', 'topic': 'topic', 'parent': 'parent'}[group]
        where, args = self._where(filters)
        order = 'bucket' if group in ('month', 'day') else 'n DESC,bucket'
        total = self.db.execute('SELECT count(*) FROM messages WHERE '+where, args).fetchone()[0]
        rows = self.db.execute(f'''SELECT {key} AS bucket,count(*) n FROM messages
            WHERE {where} GROUP BY bucket ORDER BY {order} LIMIT ?''', (*args, _limit(limit)+1)).fetchall()
        return self._answer(reader, total=total, group=group, buckets=[dict(r) for r in rows[:limit]],
                            truncated=len(rows)>limit)

    def exchanges(self, reader, *, limit=50):
        """Only explicit replies with both ends present and identifiable count as edges."""
        self._reader(reader)
        rows = self.db.execute('''SELECT child.author AS sender, p.author AS recipient, count(*) AS replies
            FROM messages child JOIN messages p ON p.mid=child.parent
            WHERE child.author IS NOT NULL AND p.author IS NOT NULL
            GROUP BY child.author, p.author ORDER BY replies DESC,sender,recipient LIMIT ?''',
            (_limit(limit)+1,)).fetchall()
        return self._answer(reader, links=[dict(r) for r in rows[:limit]], truncated=len(rows)>limit)

    def discussion(self, reader, mid, *, limit=50):
        """Explicit reply links only, not a reconstruction of implicit semantic references."""
        self._reader(reader)
        _limit(limit)
        current, chain = mid, []
        while current is not None and len(chain)<limit:
            item = self.db.execute('SELECT '+FIELDS+' FROM messages WHERE mid=?', (current,)).fetchone()
            if not item:
                break
            chain.append(dict(item))
            current = item['parent']
        kids = self.search(reader, Filter(parent=mid), limit=limit)
        return self._answer(reader, ancestors=list(reversed(chain)), missing_or_next_parent=current,
                            replies=kids['rows'], next_before=kids['next_before'])

    def _live(self, msg):
        self._validate(msg)
        if msg.sent < self._cutoff():
            return None
        item = asdict(msg)
        if msg.quote:
            parent = self.source.lookup(msg.parent) if msg.parent else None
            if parent:
                self._validate(parent)
            if not parent or parent.mid != msg.parent or parent.sent < self._cutoff() or msg.quote not in parent.text:
                item['quote'] = ''
        return item

    def ask(self, reader, intent, *, fresh=False, **params):
        """Route by purpose. Never use a cached quote as live confirmation."""
        self._reader(reader)
        if intent == 'verify':
            mid = params['mid']
            msg = self.source.lookup(mid)
            if msg and msg.mid != mid:
                raise ValueError('Source returned a different message')
            return self._answer(reader, via='live', row=self._live(msg) if msg else None)
        if intent == 'now':
            rows = self.source.recent(_limit(params.get('limit', 20)))
            return self._answer(reader, via='live', rows=[item for m in rows if (item := self._live(m))])
        query = {'search': self.search, 'stats': self.stats, 'discussion': self.discussion,
                 'exchanges': self.exchanges, 'changes': self.changes, 'status': self.status}[intent]
        if fresh:
            if not self.grant.auto:
                raise PermissionError('Manual-only library')
            # Bound a foreground refresh. A large backlog is still handled by the worker.
            more = Synchronizer(self).step()
            result = query(reader, **params)
            result.update(via='live+local', refresh_pending=more)
            return result
        return query(reader, **params)

    def _mark(self, key):
        row = self.db.execute('SELECT seq FROM marks WHERE actor=? AND destination=? AND task=? AND stage=?', key).fetchone()
        return row[0] if row else 0

    def changes(self, reader, task, stage, *, limit=100):
        """One latest state per changed ID. Reading the page does not advance either bookmark."""
        self._reader(reader)
        if stage not in ('report','research') or not isinstance(task,str) or not 1 <= len(task) <= 80:
            raise ValueError('Bad task or stage')
        key = (reader.actor, reader.destination, task, stage)
        start = self._mark(key)
        s = self._state()
        rows = self.db.execute('''SELECT d.mid,d.seq,CASE WHEN removed THEN 'deleted'
            WHEN born>? THEN 'new' ELSE 'edited' END AS change, m.author,m.sent,m.parent,m.topic,m.text
            FROM delta d LEFT JOIN messages m USING(mid) WHERE seq>? ORDER BY seq LIMIT ?''',
            (start, start, _limit(limit)+1)).fetchall()
        more = len(rows)>limit
        end = rows[limit-1]['seq'] if more else s['serial']
        ticket = token_hex(16)
        self._tickets[ticket] = (key, start, end)
        if len(self._tickets)>256:
            del self._tickets[next(iter(self._tickets))]
        counts = {k:sum(r['change']==k for r in rows[:limit]) for k in ('new','edited','deleted')}
        return self._answer(reader, stage=stage, since=start, through=end, more=more, ticket=ticket,
                            page_counts=counts, retention_gap=start < s['forgotten'],
                            rows=[dict(r) for r in rows[:limit]])

    def confirm(self, reader, ticket, *, delivered=False):
        """Broker-only: after processing, or after a real delivery receipt for 'report'."""
        self._reader(reader)
        key, start, end = self._tickets[ticket]
        if key[:2] != (reader.actor, reader.destination) or (key[3]=='report' and delivered is not True):
            raise PermissionError('Missing confirmation for this audience')
        with self.db:
            if self._mark(key) != start:
                raise ValueError('Stale page')
            self.db.execute('INSERT OR REPLACE INTO marks VALUES(?,?,?,?,?)', (*key, end))
        del self._tickets[ticket]
