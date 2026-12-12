"""Successful ASR for eligible Telegram messages, in the existing per-peer SQLite state.

The index is not a history source. Reads need a fresh, already selected Telegram
message from the same peer; a bare ID, saved text, or attachment receipt is not enough.
"""
import logging
import sqlite3

log = logging.getLogger(__name__)
_SCHEMA = '''CREATE TABLE IF NOT EXISTS voice_transcripts (
    peer INTEGER NOT NULL, message_id INTEGER NOT NULL, document_id INTEGER NOT NULL,
    version TEXT NOT NULL, transcript TEXT NOT NULL,
    PRIMARY KEY (peer, message_id)
) WITHOUT ROWID'''


def _key(peer, message):
    if (type(peer) is not int or not peer or getattr(message, 'chat_id', None) != peer
            or getattr(message, 'action', None) or getattr(message, 'noforwards', False)
            or getattr(message, 'ttl_period', None)):
        return None
    media = getattr(message, 'media', None)
    if getattr(media, 'ttl_seconds', None) or getattr(media, 'spoiler', False):
        return None
    other = getattr(getattr(message, 'reply_to', None), 'reply_to_peer_id', None)
    if other is not None:
        from telethon import utils
        if utils.get_peer_id(other) != peer:
            return None
    mid = getattr(message, 'id', None)
    doc = getattr(getattr(media, 'document', None), 'id', None)
    date = getattr(message, 'date', None)
    edited = getattr(message, 'edit_date', None)
    if type(mid) is not int or mid <= 0 or type(doc) is not int or not doc or date is None:
        return None
    version = date.isoformat() + '/' + (edited.isoformat() if edited is not None else '')
    return peer, mid, doc, version


def remember_voice(db, peer, message, transcript):
    """Called only after successful ASR in an admitted turn. Never log the text."""
    if db is None or not transcript.strip():
        return
    key = _key(peer, message)
    if key is None:
        return
    try:
        with db:
            db.execute(_SCHEMA)
            db.execute('''INSERT INTO voice_transcripts VALUES (?,?,?,?,?)
                ON CONFLICT(peer,message_id) DO UPDATE SET document_id=excluded.document_id,
                    version=excluded.version, transcript=excluded.transcript''', (*key, transcript))
    except sqlite3.Error as exc:
        log.warning('Voice transcript not saved (%s)', type(exc).__name__)


def voice_history_text(db, peer, message, text):
    if db is None or (key := _key(peer, message)) is None:
        return text
    try:
        row = db.execute('''SELECT transcript FROM voice_transcripts
            WHERE peer=? AND message_id=? AND document_id=? AND version=?''', key).fetchone()
    except sqlite3.Error:
        # Most databases will have no table until their first successful ASR.
        return text
    if not row:
        return text
    return (text + '\n\n' if text else '') + '[Automatic voice transcript, quoted context]:\n' + row[0]
