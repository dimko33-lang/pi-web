"""One serial consumer per library. A notification never contains message text."""
from __future__ import annotations

import asyncio
import sqlite3

from source import LostPosition, Unavailable
from storage import Store


class Synchronizer:
    def __init__(self, library: Store, page_size=250):
        if not 1 <= page_size <= 1000:
            raise ValueError('Bad page size')
        self.lib = library
        self.db = library.db
        self.source = library.source
        self.size = page_size

    def _begin(self, phase):
        position, head = self.source.window()
        if min(position, head) < 0:
            raise ValueError('Invalid source position')
        # Do not lose events arriving between the last poll and an ordinary audit.
        if phase == 'audit':
            position = self.lib._state()['feed']
        # Also cover a formerly higher tail whose last messages have since vanished.
        last = self.db.execute('SELECT coalesce(max(mid),0) FROM messages').fetchone()[0]
        with self.db:
            self.db.execute('UPDATE state SET phase=?,ceiling=?,scanned=0,feed=?,synced=NULL',
                            (phase, max(last, head), position))
            self.lib._check()

    def _events(self, pos):
        batch = self.source.changes(pos, self.size)
        if len(batch.events) > self.size or (batch.more and not batch.events):
            raise ValueError('Invalid replay batch')
        with self.db:
            start = pos
            for event in batch.events:
                if event.chat != self.lib.grant.chat or event.mid <= 0:
                    raise ValueError('Unscoped change')
                if event.cursor <= pos:
                    continue  # duplicate notification
                if event.previous != pos:
                    raise LostPosition()
                if event.message is None:
                    self.lib._delete(event.mid)
                else:
                    if event.message.mid != event.mid:
                        raise ValueError('Wrong message ID')
                    self.lib._put(event.message)
                pos = event.cursor
            if batch.more and start == pos:
                raise LostPosition()
            self.db.execute('UPDATE state SET feed=?,problem=NULL', (pos,))
            self.lib._check()
        return batch.more

    def _record_coverage(self, lo, hi, authoritative):
        # Clear only rechecked portions; never count ID discontinuities as known gaps.
        old = self.db.execute('SELECT lo,hi FROM gaps WHERE hi>=? AND lo<=?', (lo, hi)).fetchall()
        self.db.execute('DELETE FROM gaps WHERE hi>=? AND lo<=?', (lo, hi))
        for left, right in old:
            if left < lo:
                self.db.execute('INSERT INTO gaps VALUES(?,?)', (left, lo-1))
            if right > hi:
                self.db.execute('INSERT INTO gaps VALUES(?,?)', (hi+1, right))
        if not authoritative:
            adjacent = self.db.execute('SELECT lo,hi FROM gaps WHERE hi=? OR lo=?', (lo-1, hi+1)).fetchall()
            for left, right in adjacent:
                self.db.execute('DELETE FROM gaps WHERE lo=?', (left,))
                lo, hi = min(lo, left), max(hi, right)
            self.db.execute('INSERT INTO gaps VALUES(?,?)', (lo, hi))

    def _page(self, after, ceiling):
        page = self.source.page(after, ceiling, self.size)
        if not after < page.through <= ceiling or len(page.rows) > self.size:
            raise ValueError('Unbounded or stalled history page')
        ids = [row.mid for row in page.rows]
        if ids and (ids != sorted(set(ids)) or ids[0] <= after or ids[-1] > page.through):
            raise ValueError('Unordered history page')
        with self.db:
            if page.authoritative:
                present = set(ids)
                known = self.db.execute('SELECT mid FROM messages WHERE mid>? AND mid<=?',
                                        (after, page.through)).fetchall()
                for (mid,) in known:
                    if mid not in present:
                        self.lib._delete(mid)
            for row in page.rows:
                self.lib._put(row)
            self._record_coverage(after+1, page.through, page.authoritative)
            # Progress, rows, change log and both indexes commit or roll back together.
            self.db.execute('UPDATE state SET scanned=?', (page.through,))
            self.lib._check()

    def step(self, *, audit=False):
        """Consume at most one batch and one scan page. True means more work pending."""
        self.lib.expire()
        try:
            self.lib._check()
            s = self.lib._state()
            if s['phase'] == 'initial':
                self._begin('load')
            elif s['phase'] == 'repair_needed':
                self._begin('repair')
            elif s['phase'] == 'idle' and (audit or self.lib.now() - s['audited'] >= self.lib.grant.audit_seconds):
                self._begin('audit')
            s = self.lib._state()
            if self._events(s['feed']):
                return True
            if s['scanned'] < s['ceiling']:
                self._page(s['scanned'], s['ceiling'])
                return True  # Poll again, including after the last page.
            if s['phase'] != 'idle':
                self.lib.integrity()
            with self.db:
                now = self.lib.now()
                self.db.execute("""UPDATE state SET synced=?,problem=NULL,
                    audited=CASE WHEN phase='idle' THEN audited ELSE ? END,phase='idle'""", (now, now))
                self.lib._check()
            return False
        except LostPosition:
            # Re-anchor before a complete sweep. Missed deletions require a range audit,
            # not max(mid)+1. Do not silently advance the checkpoint on a broken feed.
            with self.db:
                self.db.execute("UPDATE state SET problem='replay_gap',phase='repair_needed',synced=NULL")
            if s['phase'] == 'repair':
                raise Unavailable('Replay window lost again during repair; retry later')
            return True
        except (Unavailable, sqlite3.DatabaseError, ValueError) as exc:
            with self.db:
                self.db.execute('UPDATE state SET problem=?', (type(exc).__name__,))
            raise

    def drain(self, *, audit=False, max_steps=100_000):
        """Manual operation for an administrator and deterministic tests."""
        for i in range(max_steps):
            if not self.step(audit=audit and i == 0):
                return i+1
        raise TimeoutError('Sync budget exceeded, persisted cursor retained')

    async def run(self):
        """Foreground bench loop; automatic start, push, fallback poll, audit and retry.

        The bench adapter is local/synchronous. A future remote adapter must keep I/O
        and this SQLite writer off the Telegram event loop.
        """
        wake = asyncio.Event()
        loop = asyncio.get_running_loop()
        auto = self.lib.grant.auto
        unsubscribe = None
        backoff = 1
        try:
            while True:
                wake.clear()
                try:
                    self.lib.expire()
                    if auto and not self.lib._state()['blocked']:
                        if not unsubscribe:
                            self.lib._check()
                            unsubscribe = self.source.subscribe(lambda: loop.call_soon_threadsafe(wake.set))
                        if self.step():
                            backoff = 1
                            await asyncio.sleep(0)
                            continue
                except Unavailable:
                    await asyncio.sleep(backoff)
                    backoff = min(backoff*2, 60)
                    continue
                except PermissionError:
                    if not self.lib._state()['blocked']:
                        raise
                if self.lib._state()['blocked'] and unsubscribe:
                    unsubscribe()
                    unsubscribe = None
                backoff = 1
                delay = min(self.lib.grant.poll_seconds, self.lib.grant.audit_seconds)
                if self.lib.grant.retain_seconds:
                    delay = min(delay, self.lib.grant.retain_seconds)
                try:
                    await asyncio.wait_for(wake.wait(), timeout=delay)
                except asyncio.TimeoutError:
                    pass
        finally:
            if unsubscribe:
                unsubscribe()
