"""Room capabilities derived only from the verified transport and a host-owned grant."""
import asyncio
import json
from pathlib import Path
import stat

GRANTS = Path('/etc/pi-web-instance/room-grants.json')
PROFILE_SOCKET = '/run/nikita-owner-json/curvelab-profiles.sock'


def curve_editors(peer):
    return room_editors(peer, 'curvelab')


def room_editors(peer, room):
    try:
        info = GRANTS.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or info.st_size > 4096:
            return ()
        data = json.loads(GRANTS.read_text())
        users = data[room + '_users']
        chat = data[room + '_chat']
        if (type(chat) is int and chat == peer
                and isinstance(users,list) and 1 <= len(users) <= 8
                and all(type(u) is int and 0 < u < 2**53 for u in users)):
            return tuple(users)
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return ()


def room_scope(ctx, *, owner, piweb, curvelab):
    uid = ctx['uid']
    target = ctx.get('image_target') or {}
    mid = target.get('reply_to')
    peer = target.get('chat_id')
    if type(mid) is not int or mid <= 0 or peer != (-uid if ctx.get('channel') else uid):
        return None
    if not ctx.get('channel'):
        request = ctx.get('owner_request') or {}
        return 'workshop' if uid == owner and request.get('message_id') == mid and request.get('forwarded') is False else None
    actor = ctx.get('actor_id')
    if type(actor) is not int or actor <= 0 or ctx.get('group_ideas') != 'edit':
        return None
    if peer == piweb and actor == owner:
        return 'workshop'
    if peer == curvelab and actor in curve_editors(peer):
        return 'curvelab'
    return None


async def change_curvelab_profile(ctx, params):
    if ctx.get('curve_window') is True:
        if set(params) & {'peer','actor','message','window'}:
            raise ValueError('Invalid CurveLab profile request')
        request = {**params, 'peer':-ctx['uid'], 'actor':ctx['actor_id'], 'window':'curvelab'}
    else:
        if 'window' in params:
            raise ValueError('Invalid Telegram profile request')
        target = ctx['image_target']
        request = {**params, 'peer':target['chat_id'], 'actor':ctx['actor_id'], 'message':target['reply_to']}
    body = json.dumps(request, ensure_ascii=False).encode()
    if len(body) > 95000:
        raise ValueError('CurveLab settings request is too large')
    return await asyncio.wait_for(_profile_request(body), 6)


def lightcone_profile_allowed(ctx, peer):
    target = ctx.get('image_target') or {}
    mid, actor = target.get('reply_to'), ctx.get('actor_id')
    return (ctx.get('lightcone_profile_turn') is True and ctx.get('channel') is True
            and ctx.get('group_ideas') == 'edit' and not ctx.get('curve_window')
            and peer < 0 and target.get('chat_id') == peer and ctx.get('uid') == -peer
            and type(mid) is int and mid > 0 and type(actor) is int and actor > 0
            and actor in room_editors(peer, 'lightcone'))


def profile_scope(ctx, owner, lightcone):
    if ctx.get('curve_window') or ctx.get('self_dev'):
        return None
    target = ctx.get('image_target') or {}
    mid, peer = target.get('reply_to'), target.get('chat_id')
    uid = ctx.get('uid')
    if type(mid) is not int or mid <= 0 or type(uid) is not int or uid <= 0:
        return None
    if ctx.get('channel'):
        if (ctx.get('profile_turn') is True and ctx.get('actor_id') == owner and peer == -uid):
            return 'owner_group'
        if lightcone_profile_allowed(ctx, lightcone):
            return 'lightcone'
    elif uid == peer == owner and ctx.get('profile_turn') is True:
        request = ctx.get('owner_request') or {}
        if request.get('message_id') == mid and request.get('forwarded') is False:
            return 'owner_dm'
    return None


async def change_profile(ctx, params, owner, lightcone, before_write=None):
    from model_settings import PANEL
    scope = profile_scope(ctx, owner, lightcone)
    if not scope:
        raise ValueError('Profile editor access required')
    fields = {'read': {'action'}, 'save': {'action', 'revision', 'patch'}}
    if scope == 'owner_dm':
        for names in fields.values():
            names.update(('account','profile'))
        fields.update(list={'action'}, self_save=fields['save'])
    action = params.get('action')
    if not isinstance(action, str) or set(params) != fields.get(action):
        raise ValueError('Invalid profile request')
    key = (params.get('account'), params.get('profile'))
    if scope == 'owner_dm' and action != 'list' and not all(type(v) is str and 0 < len(v) <= 120 for v in key):
        raise ValueError('Select a profile from list')
    revisions = ctx.setdefault('profile_revisions', {})
    writes = ctx.setdefault('profile_write_attempts', set())
    if action in ('save','self_save'):
        revision = params.get('revision')
        if type(revision) is not int or revisions.get(key) != revision:
            raise ValueError('Read this exact profile in this turn first')
        if key in writes:
            raise ValueError('One write per profile per turn. Do not retry an unconfirmed change.')
    target = ctx['image_target']
    request = {**params, 'peer':target['chat_id'], 'actor':ctx['actor_id'] if ctx.get('channel') else ctx['uid'],
               'message':target['reply_to']}
    try:
        body = json.dumps(request, ensure_ascii=False).encode()
    except UnicodeEncodeError as exc:
        raise ValueError('Profile text must be valid Unicode') from exc
    if len(body) > 95000:
        raise ValueError('Profile patch is too large; send only changed fields')
    if action in ('save','self_save'):
        writes.add(key)
        if before_write is not None:
            before_write()
    try:
        result = await asyncio.wait_for(_profile_request(body, PANEL / 'data/.lightcone-profiles.sock'), 13)
    except (OSError, TimeoutError, json.JSONDecodeError) as exc:
        raise ValueError('Profile response not confirmed. Do not retry the write; read the profile first.') from exc
    if action == 'read':
        revisions[key] = result['revision']
    return result


def genuine_profile_event(event):
    message = event.message
    return bool(message and not event.out and all(not getattr(message,k,None) for k in
                ('fwd_from','via_bot_id','via_business_bot_id','post','edit_date')))



async def _profile_request(body, socket=PROFILE_SOCKET):
    reader, writer = await asyncio.open_unix_connection(socket, limit=900000)
    try:
        writer.write(body + b'\n')
        await writer.drain()
        writer.write_eof()
        result = json.loads(await reader.readline())
        if result.get('error'):
            raise ValueError(result['error'])
        return result
    finally:
        writer.close()
        await writer.wait_closed()
