"""Synthetic only. Lazy deterministic history; mutations and replay tail in RAM."""
from __future__ import annotations

from dataclasses import replace

from source import Batch, Change, LostPosition, Message, Page, Unavailable


START = 1_700_000_000
CHAT = -8000001


def example(mid, chat=CHAT):
    author = 1 + (mid-1) % 100
    word = ('сознание', 'сознания', 'сознанием')[mid % 3] if mid % 7 == 0 else 'книга'
    parent = mid-1 if (mid-1) % 10 else None
    text = f'Эксперимент {mid}: {word}, наблюдение участника {author}. Как проверить гипотезу?'
    return Message(chat, mid, START+mid*60, author, f'Автор {author}', text,
                   parent=parent, topic=1 + (mid-1)//1000, media=mid%19==0,
                   forwarded=mid%43==0, quote='наблюдение' if parent and mid%5==0 else '')


class Synthetic:
    def __init__(self, count=0, chat=CHAT):
        self.chat, self.initial, self.head = chat, count, count
        self.access = True
        self.denied = set()
        self.down = False
        self.uncertain = set()  # IDs intentionally hidden, not confirmed absent
        self.overrides = {}
        self.log = []
        self.discarded = 0
        self.listeners = set()
        self.calls = 0

    def allowed(self, reader):
        return self.access and reader not in self.denied

    def _available(self):
        self.calls += 1
        if self.down:
            raise Unavailable('Synthetic outage')

    def window(self):
        self._available()
        return len(self.log), self.head

    def changes(self, after, limit):
        self._available()
        if after < self.discarded or after > len(self.log):
            raise LostPosition()
        return Batch(tuple(self.log[after:after+limit]), after+limit<len(self.log))

    def _get(self, mid):
        if mid in self.uncertain:
            return None
        if mid in self.overrides:
            return self.overrides[mid]
        if 1 <= mid <= self.initial:
            return example(mid, self.chat)
        return None

    def lookup(self, mid):
        self._available()
        return self._get(mid)

    def page(self, after, ceiling, limit):
        self._available()
        through = min(ceiling, after+limit)
        rows = tuple(m for mid in range(after+1, through+1) if (m:=self._get(mid)))
        return Page(through, rows, not any(after<mid<=through for mid in self.uncertain))

    def recent(self, limit):
        self._available()
        rows = []
        for mid in range(self.head, 0, -1):
            if row := self._get(mid):
                rows.append(row)
            if len(rows) == limit:
                break
        return tuple(rows)

    def subscribe(self, wake):
        self.listeners.add(wake)
        return lambda: self.listeners.discard(wake)

    def _emit(self, mid, msg):
        self.overrides[mid] = msg
        position = len(self.log)
        self.log.append(Change(self.chat, position, position+1, mid, msg))
        for wake in tuple(self.listeners):
            wake()

    def add(self, text):
        self.head += 1
        self._emit(self.head, replace(example(self.head, self.chat), text=text, parent=None, quote=''))
        return self.head

    def edit(self, mid, text):
        m = self._get(mid)
        self._emit(mid, replace(m, text=text, edited=(m.edited or m.sent)+1))

    def delete(self, mid):
        self._emit(mid, None)
