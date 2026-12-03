"""Room capabilities derived only from the verified transport and a host-owned grant."""
import asyncio
import json
from pathlib import Path
import stat

GRANTS = Path('/etc/pi-web-instance/room-grants.json')
PROFILE_SOCKET = '/run/nikita-owner-json/curvelab-profiles.sock'


def curve_editors(peer):
    try:
        info = GRANTS.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or info.st_size > 4096:
            return ()
        data = json.loads(GRANTS.read_text())
        users = data['curvelab_users']
        if (type(data['curvelab_chat']) is int and data['curvelab_chat'] == peer
                and isinstance(users,list) and 1 <= len(users) <= 8
                and all(type(u) is int and 0 < u < 2**53 for u in users)):
            return tuple(users)
    except (OSError, ValueError, KeyError, TypeError):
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


async def _profile_request(body):
    reader, writer = await asyncio.open_unix_connection(PROFILE_SOCKET, limit=900000)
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
