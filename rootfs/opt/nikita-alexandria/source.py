"""Adapter contract. No Telegram login, client or transport in this test bench."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Protocol, Tuple


@dataclass(frozen=True)
class Audience:
    actor: int
    destination: int


@dataclass(frozen=True)
class Grant:
    chat: int
    title: str
    readers: Tuple[Audience, ...]
    since: int = 0  # Inclusive UTC seconds, never read older history into the library.
    retain_seconds: Optional[int] = None  # Explicit None = no age limit.
    auto: bool = True
    audit_seconds: int = 86_400
    poll_seconds: int = 60

    def __post_init__(self):
        if not self.chat or not self.readers or not self.title.strip():
            raise ValueError('Specify a source and at least one authorised reader/destination')
        if any(not isinstance(a, Audience) or a.actor <= 0 or not a.destination for a in self.readers):
            raise ValueError('Invalid audience')
        if self.since < 0 or min(self.poll_seconds, self.audit_seconds) < 1:
            raise ValueError('Invalid time limits')
        if self.retain_seconds is not None and self.retain_seconds <= 0:
            raise ValueError('Invalid retention')


@dataclass(frozen=True)
class Message:
    chat: int
    mid: int
    sent: int
    author: Optional[int]
    name: str
    text: str
    parent: Optional[int] = None
    topic: Optional[int] = None
    edited: Optional[int] = None
    kind: str = 'text'
    media: bool = False  # Flag only, no attachments/paths.
    forwarded: bool = False
    quote: str = ''  # Only the selected span, never a copy of the whole parent.


@dataclass(frozen=True)
class Page:
    # Covers (requested_after, through]. Missing IDs are not necessarily deletions.
    through: int
    rows: Tuple[Message, ...]
    authoritative: bool


@dataclass(frozen=True)
class Change:
    chat: int
    previous: int  # Adapter cursor, NOT a message ID. Need not increment by one.
    cursor: int
    mid: int
    message: Optional[Message]  # None only for a confirmed, source-scoped deletion


@dataclass(frozen=True)
class Batch:
    events: Tuple[Change, ...]
    more: bool


class LostPosition(Exception):
    """Upstream can no longer replay the saved change cursor."""


class Unavailable(Exception):
    """Temporary failure is not an authoritative empty page or a deletion."""


class Source(Protocol):
    chat: int

    def allowed(self, reader: Optional[Audience]) -> bool:
        """None checks the ingestion grant. Check current audience rights otherwise."""
        ...

    def window(self) -> Tuple[int, int]:
        """Return (durable replay cursor, inclusive history ceiling) without a gap."""
        ...

    def changes(self, after: int, limit: int) -> Batch: ...

    def page(self, after: int, ceiling: int, limit: int) -> Page:
        """Current rows, in ID order. A page must not predate already applied events."""
        ...

    def lookup(self, mid: int) -> Optional[Message]: ...

    def recent(self, limit: int) -> Tuple[Message, ...]: ...

    def subscribe(self, wake: Callable[[], None]) -> Callable[[], None]:
        """Notification is only a wake-up. Return an unsubscribe callback."""
        ...
