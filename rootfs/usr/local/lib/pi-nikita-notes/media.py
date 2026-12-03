"""Reuse the existing media workers as pi-nikita; accept no filename or attached file."""
import asyncio
import json
from pathlib import Path
import sqlite3
import sys

TG = Path('/srv/pi-workspaces/nikita/rootfs/opt/projects/tg-agent')
assert __import__('os').geteuid() != 0
sys.path.insert(0,str(TG))

async def main(action, prompt):
    if action=='illustrate':
        from image_delivery import QUOTA_KEY, QuotaConfirmationRequired, request_photo
        path = TG/'assistant.sqlite3'
        if not path.is_file():
            sys.exit(12)
        with sqlite3.connect(path.as_uri()+'?mode=ro', uri=True) as db:
            row = db.execute('SELECT value FROM kv WHERE key=?',(QUOTA_KEY,)).fetchone()
        threshold = json.loads(row[0]) if row else None
        req = {'prompt':prompt}
        if threshold is not None:
            if type(threshold) is not int or not 0<=threshold<=100:
                sys.exit(12)
            req['quota'] = {'threshold_percent':threshold,'confirmed':False}
        try:
            raw, _ = await request_photo(req)
        except QuotaConfirmationRequired:
            sys.exit(11)
        return raw
    if action=='speak':
        from spoken_reply import prepare
        audio = await prepare(prompt)
        return audio[0].getvalue() if audio else b''
    raise ValueError('Unknown media action')

sys.stdout.buffer.write(asyncio.run(main(sys.argv[1], sys.stdin.read(4001))))
