"""Source-bound public Notes for explicitly enabled profiles; never export history."""
import asyncio
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import urllib.request

ROOT = Path('/var/lib/nikita-publications')
BASE = 'https://@@SITE_HOST@@/nikita/'
MAX_BYTES = 500000
PUBLICATION_THRESHOLD = 3900
SLUG = r'\d{4}-\d{2}-\d{2}/[a-z0-9]+(?:-[a-z0-9]+)*'


def allowed_destination(chat_id):
    if os.environ.get('NIKITA_PUBLIC_SITE') != 'profiles-v2':
        return False
    from conversation_profiles import public_notes_allowed
    return public_notes_allowed(chat_id)


def publication_digest(record):
    return hashlib.sha256(json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def should_publish(chat_id, text, force=False):
    return allowed_destination(chat_id) and (force or len(text.encode('utf-16-le'))//2 > PUBLICATION_THRESHOLD
        or bool(re.search(r'^```(?:plotly|diagram)[ \t]*\r?$', text, re.M)))


def allocate_slug(record, rows):
    """Reserve a unique stable path without renaming any old publication."""
    translit = dict(zip('абвгдеёжзийклмнопрстуфхцчшщъыьэюя',
        ['a','b','v','g','d','e','yo','zh','z','i','i','k','l','m','n','o','p','r','s','t','u','f','kh','ts','ch','sh','shch','','y','','e','yu','ya']))
    title = ''.join(translit.get(c,c) for c in record['title'].lower())
    title = re.sub(r'[^a-z0-9]+', '-', title).strip('-')[:72].rstrip('-') or 'zametka'
    base = record['created'][:10]+'/'+title
    used = {r.get('slug') for r in rows}
    slug, number = base, 2
    while slug in used:
        slug = base+'-'+str(number)
        number += 1
    return slug


def _atomic(path, payload):
    fd, name = tempfile.mkstemp(prefix='.new-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(name, 0o644)
        os.replace(name, path)
    finally:
        if os.path.exists(name): os.unlink(name)


def store(chat_id, source_id, text, *, root=ROOT):
    if not allowed_destination(chat_id) or type(source_id) is not int or source_id <= 0:
        raise ValueError('This conversation has not authorized public Notes')
    if not isinstance(text, str) or not text.strip() or len(text.encode()) > MAX_BYTES:
        raise ValueError('Public answer must be nonempty and <=500000 UTF8 bytes')
    if root.is_symlink() or not root.is_dir():
        raise ValueError('Publication root unavailable')
    identity = hashlib.sha256(f'{chat_id}:{source_id}:'.encode()+text.encode()).hexdigest()[:24]
    path, owner_path, index_path = root/(identity+'.json'), root/'index.owner.json', root/'index.json'
    title = next((line.strip().lstrip('#').strip() for line in text.splitlines() if line.strip()), 'Ответ Никиты')[:120]
    with (root/'.publish.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if any(p.is_symlink() for p in (path,owner_path,index_path)):
            raise ValueError('Symlinks not accepted')
        rows = json.loads(owner_path.read_bytes()) if owner_path.exists() else []
        if not owner_path.exists() and index_path.exists():
            raise ValueError('Owner index unavailable; will not replace legacy metadata')
        previous = next((r for r in rows if r['id'] == identity), None)
        if not allowed_destination(chat_id):
            raise ValueError('Profile no longer permits public Notes')
        if path.exists():
            record = json.loads(path.read_bytes())
            slug = record.get('publicSlug','')
            if record.get('id') != identity or record.get('body') != text or not re.fullmatch(SLUG,slug):
                raise ValueError('Existing article is not this public publication')
            digest = publication_digest(record)
            if previous:
                if previous.get('slug') != slug or previous.get('publicSha256') != digest or 'share' in previous:
                    raise ValueError('Existing article is not this public publication')
                return slug, record
            if any(r.get('slug') == slug for r in rows):
                raise ValueError('Public permalink already in use')
        else:
            if previous:
                raise ValueError('Missing historical article; will not replace it')
            record = dict(id=identity, title=title, created=datetime.now(timezone.utc).isoformat(), body=text)
            slug = record['publicSlug'] = allocate_slug(record, rows)
            digest = publication_digest(record)
            _atomic(path, json.dumps(record, ensure_ascii=False).encode())
        rows.append(dict(id=identity,title=record['title'],created=record['created'],slug=slug,publicSha256=digest))
        rows.sort(key=lambda r:r['created'], reverse=True)
        _atomic(owner_path, json.dumps(rows, ensure_ascii=False).encode())
        _atomic(index_path, json.dumps([{k:v for k,v in r.items() if k not in ('share','publicSha256')} for r in rows], ensure_ascii=False).encode())
    return slug, record


def _publish(chat_id, source_id, text):
    slug, record = store(chat_id, source_id, text)
    url = BASE+slug+'/'
    source = BASE+'data/'+record['id']+'.json'
    # Verify both the machine-readable document and the human URL without credentials.
    request = urllib.request.Request(source, headers={'Cache-Control':'no-cache'})
    with urllib.request.urlopen(request, timeout=10) as response:
        match = json.loads(response.read(4_000_001)) == {k:record[k] for k in ('id','title','created','body')}
        if response.status != 200 or response.geturl() != source or response.headers.get('X-Robots-Tag') or not match:
            raise RuntimeError('Article read-back mismatch; no Telegram link sent')
    with urllib.request.urlopen(urllib.request.Request(url,method='HEAD'), timeout=10) as response:
        if response.status != 200 or response.geturl() != url or response.headers.get('X-Robots-Tag'):
            raise RuntimeError('Clean article URL not confirmed; no Telegram link sent')
    return url


async def publish(chat_id, source_id, text):
    return await asyncio.to_thread(_publish, chat_id, source_id, text)


def link_message(text, url):
    # An original excerpt, not another model-generated summary.
    plain = re.sub(r'```[\s\S]*?```|\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]', '', text)
    plain = re.sub(r'(?m)^#+\s*', '', plain)
    plain = re.sub(r'\[([^\]]+)\]\([^\n)]*\)', r'\1', plain)
    plain = re.sub(r'[*_`]', '', plain).strip()
    paragraph = next((p.strip() for p in re.split(r'\n\s*\n', plain) if len(p.strip()) >= 60), plain)
    if len(paragraph) > 500:
        end = paragraph.rfind(' ', 0, 500)
        paragraph = paragraph[:end if end > 200 else 500].rstrip()+'…'
    return (paragraph or 'Полный ответ с формулами, графиками и пояснениями — на странице.')+'\n\nПолный ответ: '+url
