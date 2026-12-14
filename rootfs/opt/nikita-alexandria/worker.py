"""Private pipe worker. One generated source; no Telegram client, network or user paths."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE/'vendor')]
import json
import os
import select
import time
import sqlite3
from catalog import Catalog
from meridian import CHAT, COUNT, TITLE, Meridian
from source import Audience, Grant
from sync import Synchronizer


def emit(data):
    print(json.dumps(data,ensure_ascii=False,separators=(',',':')),flush=True)


def main():
    os.umask(0o077)
    admin = sys.argv[1:]==['--init']
    if not admin and sys.argv[1:]:
        raise ValueError('bad mode')
    uid = int(sys.stdin.buffer.readline(40))
    reader = Audience(uid,uid)
    policy = Grant(CHAT, TITLE, (reader,))
    # The first authenticated owner request initializes only the fictional demo.
    initialize = admin or not (Path.cwd() / f'{CHAT}.sqlite3').exists()
    with Catalog(Path.cwd(),Meridian(),grant=policy if initialize else None) as lib:
        if policy != lib.grant:
            raise PermissionError('Reader changed')
        sync = Synchronizer(lib)
        sync.drain()
        status = lib.query(reader,{'operation':'status'})['coverage']
        if status['indexed']!=COUNT or status['known_gap_count'] or status['phase']!='idle':
            raise RuntimeError('Index not ready')
        if initialize:
            lib.integrity()
        emit({'ready':True,'indexed':COUNT,'sqlite':sqlite3.sqlite_version})
        if admin:
            return
        # The source is frozen. Poll and audit during a turn, catch up on every reopen.
        poll = time.monotonic()+policy.poll_seconds
        while True:
            if time.monotonic() >= poll:
                sync.drain()
                poll = time.monotonic()+policy.poll_seconds
            if not select.select([sys.stdin],[],[],max(0,poll-time.monotonic()))[0]:
                continue
            line = sys.stdin.buffer.readline(4097)
            if not line or len(line)>4096 or not line.endswith(b'\n'):
                return
            try:
                emit(lib.query(reader,json.loads(line)))
            except ValueError:
                emit({'error':'Проверь параметры операции, диапазон дат, размер страницы и snapshot.'})


if __name__=='__main__':
    main()
