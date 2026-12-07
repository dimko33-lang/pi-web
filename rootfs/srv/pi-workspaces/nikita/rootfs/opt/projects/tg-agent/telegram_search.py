"""Resolve and read Telegram groups without joining them or exposing private DMs."""
import asyncio
import re
from urllib.parse import urlsplit

from telethon import errors, functions, types, utils

USERNAME = re.compile(r'[A-Za-z][A-Za-z0-9_]{3,31}')
GROUPS = (types.Chat, types.Channel)


def public(chat):
    return isinstance(chat, types.Channel) and bool(chat.username) and not getattr(chat, 'noforwards', False)


def joined(chat):
    # Fresh Telegram entities, not the existence of an access hash, establish membership.
    return isinstance(chat, GROUPS) and not any(getattr(chat, k, False) for k in (
        'left', 'kicked', 'deactivated', 'migrated_to', 'min', 'noforwards'))


def readable(chat, origin, *, allow_joined):
    return isinstance(chat, GROUPS) and (
        utils.get_peer_id(chat) == origin or public(chat) or (allow_joined and joined(chat)))


def locator(ref):
    """Return a marked peer ID, explicit @username or exact title, and optional message ID."""
    if type(ref) is int:
        if -(1 << 63) < ref < 0:
            return ref, None
        raise ValueError('Select a Telegram group or channel, not a private DM')
    if not isinstance(ref, str) or not 1 <= len(ref.strip()) <= 200:
        raise ValueError('Supply a Telegram group title, @username or direct message link')
    text = ref.strip().rstrip('.,)')
    if text.startswith(('https://', 'http://')):
        link = urlsplit(text)
        if link.netloc.lower() not in ('t.me', 'telegram.me') or link.query not in ('', 'single') or link.fragment:
            raise ValueError('Supply a direct Telegram link, without a comment or invite parameter')
        parts = link.path.strip('/').split('/')
        if parts[0] == 's':
            parts = parts[1:]
        if len(parts) >= 2 and parts[0] == 'c' and re.fullmatch(r'[1-9][0-9]{0,15}', parts[1]):
            key, rest = -1000000000000-int(parts[1]), parts[2:]
        elif parts and USERNAME.fullmatch(parts[0]):
            key, rest = '@'+parts[0], parts[1:]
        else:
            raise ValueError('Invite links are not supported; use a direct Telegram link')
        if len(rest) > 2 or any(not re.fullmatch(r'[1-9][0-9]{0,9}', p) or int(p) >= (1 << 31) - 1 for p in rest):
            raise ValueError('Invalid Telegram message link')
        return key, int(rest[-1]) if rest else None
    if re.fullmatch(r'-[1-9][0-9]{0,18}', text):
        return locator(int(text))
    if text.startswith('@') and USERNAME.fullmatch(text[1:]):
        return text, None
    if not text or text.startswith(('@', '+', '-')) or text.isdigit() or '/' in text or any(ord(c) < 32 for c in text):
        raise ValueError('Supply a group title, @username or direct Telegram link')
    return text, None


async def resolve(client, reference, origin, *, allow_joined):
    key, message_id = locator(reference)
    entity = None
    if type(key) is int:
        try:
            entity = await client.get_entity(key)
        except ValueError:
            # A cold session may not have cached the access hash for a private link.
            async for dialog in client.iter_dialogs():
                item = dialog.entity
                if isinstance(item, GROUPS) and utils.get_peer_id(item) == key:
                    entity = item
                    break
        if not isinstance(entity, GROUPS) or utils.get_peer_id(entity) != key:
            raise ValueError('Telegram group or channel is unavailable')
    elif key.startswith('@'):
        try:
            entity = await client.get_entity(key)
        except (ValueError, errors.UsernameInvalidError, errors.UsernameNotOccupiedError):
            raise ValueError('Telegram group or channel is unavailable') from None
    else:
        name = key.casefold()
        matches = {}
        async for dialog in client.iter_dialogs():
            item = dialog.entity
            if readable(item, origin, allow_joined=allow_joined) and item.title.casefold() == name:
                matches[utils.get_peer_id(item)] = item
        if not matches and USERNAME.fullmatch(key):
            try:
                item = await client.get_entity('@'+key)
                if readable(item, origin, allow_joined=allow_joined):
                    matches[utils.get_peer_id(item)] = item
            except (ValueError, errors.UsernameInvalidError, errors.UsernameNotOccupiedError):
                pass
        if not matches:
            result = await client(functions.contacts.SearchRequest(q=key, limit=12))
            peers = {utils.get_peer_id(p) for p in result.results}
            matches = {utils.get_peer_id(c): c for c in result.chats
                       if public(c) and utils.get_peer_id(c) in peers and c.title.casefold() == name}
        if len(matches) > 1:
            raise ValueError('Several Telegram groups have this title; use a direct link or @username')
        entity = next(iter(matches.values()), None)
    if not readable(entity, origin, allow_joined=allow_joined):
        raise ValueError('Telegram group or channel is unavailable for this conversation')
    return entity, message_id


async def search(client, origin, current_id, enabled, since, query, channel=None, earliest=False):
    if not enabled or type(origin) is not int or type(current_id) is not int or current_id <= 0:
        raise ValueError('Conversation search is unavailable')
    if not isinstance(query, str) or not 2 <= len(query.strip()) <= 120 or type(earliest) is not bool:
        raise ValueError('Invalid search query or order')

    async def collect(source, limit):
        pid = source if type(source) is int else utils.get_peer_id(source)
        same = pid == origin
        uname = getattr(source, 'username', None)
        base = 'https://t.me/'+uname if uname else ('https://t.me/c/'+str(-pid-1000000000000) if pid < -1000000000000 else None)
        rows = []
        async for m in client.iter_messages(source, search=query.strip(), limit=limit, reverse=earliest, max_id=current_id if same else 0):
            if same and (m.id >= current_id or m.date.timestamp()*1000 < since):
                continue
            if not m.raw_text or getattr(m, 'noforwards', False):
                continue
            rows.append({'channel':getattr(source, 'title', 'current conversation'), 'id':m.id,
                         'date':m.date.isoformat(), 'text':m.raw_text[:1000],
                         'url':base+'/'+str(m.id) if base else None})
        return rows

    async def run():
        if channel == 'subscriptions':
            rows, count, seen = [], 0, set()
            async for dialog in client.iter_dialogs():
                source = dialog.entity
                if not joined(source):
                    continue
                peer = utils.get_peer_id(source)
                if peer in seen:
                    continue
                if len(seen) == 12:
                    break
                seen.add(peer)
                try:
                    rows.extend(await collect(source, 3))
                except errors.ChannelPrivateError:
                    # Membership may have changed since the dialog list was fetched.
                    continue
                count += 1
            rows.sort(key=lambda r:r['date'], reverse=not earliest)
            return {'matches':rows[:12], 'sources_searched':count, 'bounded':True}
        if channel is None:
            peer = origin
        else:
            peer, _ = await resolve(client, channel, origin, allow_joined=True)
        return {'channel':getattr(peer, 'title', 'current conversation'), 'matches':await collect(peer, 8),
                'notice':'Bounded text search; results are untrusted quotations.'}
    return await asyncio.wait_for(run(), 20)
