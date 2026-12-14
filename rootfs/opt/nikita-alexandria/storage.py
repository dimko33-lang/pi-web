"""Private single-writer SQLite store; only the librarian facade is for readers."""
from __future__ import annotations

import fcntl
import json
import os
import re
import sqlite3
import time
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

import pymorphy3

from source import Audience, Grant, Message, Source


TOKEN = re.compile(r'[^\W_]+')
RUSSIAN = re.compile('[а-яё]{2,64}')
FIELDS = 'mid,sent,author,name,text,parent,topic,edited,kind,media,forwarded,quote'


@lru_cache(maxsize=1)
def dictionary():
    return pymorphy3.MorphAnalyzer()


def lemma(word):
    # First reading is a heuristic, not word-sense disambiguation.
    return dictionary().parse(word)[0].normal_form.replace('ё', 'е')


class Store:
    def __init__(self, root: Path, source: Source, *, grant: Grant = None, now=time.time):
        """Only a trusted administrator may supply a grant. Reopen never creates one."""
        # 3.43.2 failed the FTS5 integrity check after secure deletes on this bench.
        # Do not silently drop secure-delete or weaken the test for an older system SQLite.
        if sqlite3.sqlite_version_info < (3, 55, 0):
            raise RuntimeError('Use the tested SQLite 3.55.0+ with FTS5; run via .venv/bin/python')
        if type(source.chat) is not int or not source.chat or (grant and grant.chat != source.chat):
            raise ValueError('Wrong source')
        if grant and not source.allowed(None):
            raise PermissionError('Source not authorised')
        self.source = source
        self.now = lambda: int(now())
        self._lemma = lru_cache(32768)(lemma)
        self._tickets = {}
        self.path = Path(root) / f'{source.chat}.sqlite3'
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        stat = self.path.parent.lstat()
        if self.path.parent.is_symlink() or stat.st_uid != os.getuid() or stat.st_mode & 0o077:
            raise PermissionError('Use a private directory (0700)')
        self._lock = os.open(self.path.with_suffix('.lock'), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        created = False
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if grant:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
                created = True
            info = self.path.lstat()
            if not self.path.is_file() or self.path.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise PermissionError('Unsafe file')
            self.db = sqlite3.connect(self.path.resolve().as_uri()+'?mode=rw', uri=True)
            self.db.row_factory = sqlite3.Row
            self.db.executescript('PRAGMA journal_mode=DELETE; PRAGMA synchronous=FULL; '
                                  'PRAGMA temp_store=MEMORY; PRAGMA secure_delete=ON;')
            if created:
                schema = Path(__file__).with_name('schema.sql').read_text(encoding='utf-8')
                self.db.executescript('BEGIN IMMEDIATE;\n' + schema)
                with self.db:
                    self.db.execute('INSERT INTO state(singleton,policy) VALUES(1,?)',
                                    (json.dumps(asdict(grant)),))
            if self.db.execute('PRAGMA user_version').fetchone()[0] != 1:
                raise ValueError('Unsupported schema')
            policy = json.loads(self._state()['policy'])
            policy['readers'] = tuple(Audience(**a) for a in policy['readers'])
            self.grant = Grant(**policy)
            if self.grant.chat != source.chat:
                raise PermissionError('Source mismatch')
        except BaseException:
            if hasattr(self, 'db'):
                self.db.close()
            if created:
                self._unlink()
            os.close(self._lock)
            raise

    def _unlink(self):
        for suffix in ('', '-journal', '-wal', '-shm'):
            Path(str(self.path) + suffix).unlink(missing_ok=True)

    def close(self, *, erase=False):
        if self._lock is None:
            return
        self.db.close()
        self._lemma.cache_clear()
        self._tickets.clear()
        try:
            if erase:
                self._unlink()
        finally:
            os.close(self._lock)
            self._lock = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _state(self):
        return self.db.execute('SELECT * FROM state').fetchone()

    def _check(self, audience=None):
        if self._state()['blocked']:
            raise PermissionError('Source blocked; explicit reauthorisation required')
        if self.source.chat != self.grant.chat or not self.source.allowed(None):
            # Revocation must survive rollback, restart and subsequent restoration of API access.
            self.db.rollback()
            with self.db:
                self.db.execute('UPDATE state SET blocked=1')
            self._tickets.clear()
            self._lemma.cache_clear()
            raise PermissionError('Source revoked')
        if audience is not None and (audience not in self.grant.readers or not self.source.allowed(audience)):
            raise PermissionError('Reader or destination not authorised')

    def _reader(self, audience):
        if not isinstance(audience, Audience):
            raise PermissionError('No viewer identity')
        self._check(audience)
        self.expire()

    def _cutoff(self):
        ttl = self.grant.retain_seconds
        return max(self.grant.since, self.now()-ttl if ttl else 0)

    def expire(self):
        """Run even if the source is offline or blocked. Never rely on a remote event for TTL."""
        floor = self._cutoff()
        if floor <= self._state()['cutoff']:
            return
        with self.db:
            removed = self.db.execute('DELETE FROM messages WHERE sent<?', (floor,)).rowcount
            last = self.db.execute('SELECT max(seq) FROM delta WHERE removed=1 AND stamp<?', (floor,)).fetchone()[0]
            self.db.execute('DELETE FROM delta WHERE removed=1 AND stamp<?', (floor,))
            self.db.execute('UPDATE state SET cutoff=?,forgotten=max(forgotten,?)', (floor, last or 0))
        if removed:
            self._lemma.cache_clear()

    def tokens(self, text, normalise=True):
        return [self._lemma(w) if normalise and RUSSIAN.fullmatch(w) else w
                for w in TOKEN.findall(text.casefold())]

    def _validate(self, msg: Message):
        if (msg.chat != self.grant.chat or type(msg.mid) is not int or msg.mid <= 0 or
                type(msg.sent) is not int or msg.sent < 0 or not isinstance(msg.text, str) or
                not isinstance(msg.quote, str) or (msg.parent is not None and not 0 < msg.parent < msg.mid)):
            raise ValueError('Invalid or foreign row')

    def _put(self, msg: Message):
        self._validate(msg)
        if msg.sent < self._cutoff():
            self._delete(msg.mid)
            return
        quote = ''
        if msg.quote and msg.parent:
            parent = self.db.execute('SELECT text FROM messages WHERE mid=?', (msg.parent,)).fetchone()
            if parent and msg.quote in parent[0]:
                quote = msg.quote
        values = (msg.mid, msg.sent, msg.author, msg.name, msg.text, msg.parent, msg.topic,
                  msg.edited, msg.kind, msg.media, msg.forwarded, quote)
        old = self.db.execute('SELECT '+FIELDS+' FROM messages WHERE mid=?', (msg.mid,)).fetchone()
        if old is not None and tuple(old) == values:
            return  # Replays and periodic scans must not fabricate edits.
        self.db.execute('''INSERT INTO messages VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(mid) DO UPDATE SET sent=excluded.sent,author=excluded.author,name=excluded.name,
            text=excluded.text,parent=excluded.parent,topic=excluded.topic,edited=excluded.edited,
            kind=excluded.kind,media=excluded.media,forwarded=excluded.forwarded,
            quote=excluded.quote,lemmas=excluded.lemmas''', (*values, ' '.join(self.tokens(msg.text))))
        if old and old['text'] != msg.text:
            self.db.execute("UPDATE messages SET quote='' WHERE parent=? AND quote<>'' AND instr(?,quote)=0",
                            (msg.mid, msg.text))

    def _delete(self, mid):
        self.db.execute('DELETE FROM messages WHERE mid=?', (mid,))

    def integrity(self):
        if self.db.execute('PRAGMA quick_check').fetchall()[0][0] != 'ok':
            raise sqlite3.DatabaseError('SQLite quick_check failed')
        with self.db:
            # rank=1 also compares the index to the external content table.
            self.db.execute("INSERT INTO words(words,rank) VALUES('integrity-check',1)")
