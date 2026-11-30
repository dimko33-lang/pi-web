"""Refresh only Nikita's recent Pi Web messages for the owner-only salon."""
import asyncio, json, os, tempfile, sys
from pathlib import Path
from telethon.tl.types import MessageMediaPhoto
from circle_transcripts import sql_reader, lookup
receipt = sql_reader(Path.cwd()/'users')

AUTHOR = @@ACCOUNT_ID@@
ROOT = Path('/var/lib/nikita-salon-piwep')

def publish(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        os.fchmod(f.fileno(), 0o644)
    os.replace(f.name, path)

async def collect(client, *, lightcone=False):
    chat = -@@LC_PEER@@ if lightcone else -@@PROJECT_PEER@@
    out = ROOT / ('lightcone' if lightcone else '.')
    me = await client.get_me()
    if not me or me.id != AUTHOR: raise RuntimeError('Unexpected Telegram account')
    peer = None
    async for dialog in client.iter_dialogs():
        if dialog.id == chat:
            peer = dialog.entity
            break
    if peer is None: raise RuntimeError('Pi Web unavailable')
    rows = []
    async for m in client.iter_messages(peer, from_user=me, limit=300):
        if m.sender_id != AUTHOR or m.chat_id != chat: continue
        photo = isinstance(m.media, MessageMediaPhoto)
        if photo:
            path = out / f'{m.id}.jpg'
            if not path.exists():
                data = await client.download_media(m, file=bytes, thumb=-1)
                if data and data[:3] == b'\xff\xd8\xff': publish(path, data)
            photo = path.exists()
        text=m.raw_text or lookup(m,receipt)
        if photo or (text and not lightcone): rows.append(dict(author_id=f'user{AUTHOR}',text=text,photo=photo,original=dict(id=m.id,date_unixtime=int(m.date.timestamp()))))
    index = out / 'messages.json'
    previous = json.loads(index.read_text()) if index.exists() else {'author': {'id': f'user{AUTHOR}'}, 'messages': []}
    if previous['author']['id'] != f'user{AUTHOR}': raise RuntimeError('Unexpected archive author')
    by_id = {r['original']['id']: r for r in previous['messages']}
    for r in rows: by_id[r['original']['id']] = r
    rows = sorted(by_id.values(), key=lambda r: r['original']['id'], reverse=True)
    publish(index, json.dumps(dict(author=dict(id=f'user{AUTHOR}'), messages=rows),ensure_ascii=False).encode())
    keep = {r['original']['id'] for r in rows if r['photo']}
    print(f'Published {len(rows)} messages and {len(keep)} photo previews')

async def main():
    from config import API_ID, API_HASH
    from telethon import TelegramClient
    from telethon.sessions import StringSession
    client=TelegramClient(StringSession(Path('send.string').read_text().strip()), API_ID, API_HASH)
    await client.connect()
    try: await collect(client, lightcone=sys.argv[1:]==['lightcone'])
    finally: await client.disconnect()

if __name__=='__main__': asyncio.run(main())
