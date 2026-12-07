"""Bind a catalog selection to one actual Telegram turn. No caller-selected scope or filesystem path."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time

STORE=Path('/srv/nikita-projects/nikita/versions')
GATES=Path('/run/nikita-owner-json')
MUTATIONS={'create','rule','attach','rollback'}
READS={'catalog','describe','read','invoke'}


def binding(account, identity, profile, peer, root=STORE):
    if not all(isinstance(x,str) and re.fullmatch('[a-z][a-z0-9_-]{0,79}',x) for x in (account,profile)):return None
    if type(identity) is not int or not 0<identity<2**53 or type(peer) is not int or not 0<abs(peer)<2**53:return None
    scope='profile-'+hashlib.sha256(json.dumps(['telegram',account,identity,profile,peer],separators=(',',':')).encode()).hexdigest()
    try:
        for p in (root,root/scope):
            s=p.lstat()
            if s.st_uid or not stat.S_ISDIR(s.st_mode) or s.st_mode&0o022:return None
    except FileNotFoundError:return None
    return scope


def epoch(scope):
    try:
        raw=(GATES/('develop.'+scope)).read_bytes()
        return raw.decode() if re.fullmatch(b'[a-f0-9]{32}',raw) else None
    except FileNotFoundError:return None


def owner_source(runtime,ctx):
    r=ctx.get('owner_request') or {};t=ctx.get('image_target') or {}
    return bool(ctx.get('profile_scope') and runtime.room_scope(ctx)=='workshop' and ctx.get('channel')
        and ctx.get('actor_id')==runtime.bot.OWNER_ID and ctx.get('file_delivery') and not ctx.get('curve_window')
        and r.get('message_id')==t.get('reply_to') and r.get('forwarded') is False and type(r.get('text')) is str)


def current_owner(runtime,ctx):
    request=ctx.get('owner_request') or {}; target=ctx.get('image_target') or {}
    actor=ctx.get('actor_id') if ctx.get('channel') else ctx['uid']
    peer=-ctx['uid'] if ctx.get('channel') else ctx['uid']
    source=target.get('reply_to')
    return bool(runtime.bot.OWNER_ID>0 and actor==runtime.bot.OWNER_ID and ctx.get('file_delivery')
        and not ctx.get('curve_window') and not ctx.get('self_dev') and target.get('chat_id')==peer
        and type(source) is int and source>0 and request.get('message_id')==source and request.get('forwarded') is False
        and type(request.get('text')) is str)


async def owner_settings(runtime,ctx,params):
    params={'target':'',**params}
    op=params.get('operation');fields={'operation','target'}|({'revision','patch'} if op=='save' else set())
    if op not in ('read','save') or set(params)!=fields or not isinstance(params['target'],str) or len(params['target'])>100:
        raise ValueError('Invalid profile settings request')
    if not (owner_source(runtime,ctx) if params['target'] else current_owner(runtime,ctx)):
        raise ValueError('Direct owner message required for this profile')
    prior=ctx.get('owner_target_read')
    if op=='save' and (ctx.get('owner_write_attempted') or not prior or prior[:2]!=(params['target'],params['revision'])):
        raise ValueError('Read this target first; at most one change per message')
    await verify_owner_message(runtime,ctx)
    if op=='save':
        ctx['owner_write_attempted']=True
        if params['target']:params['profileKey']=prior[2]
    # The delivery path must not publish settings replies, including named profiles.
    ctx['owner_request']['private_settings']=True
    result=await runtime.profile_claims.request(runtime,ctx,{'action':'owner_settings',**params})
    if op=='read':
        key=result.get('profileKey')
        if params['target'] and (not isinstance(key,str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,79}/[a-z][a-z0-9_-]{0,79}',key)):
            raise ValueError('No canonical profile selection')
        ctx['owner_target_read']=(params['target'],result['revision'],key)
    return result


async def verified_owner_source(runtime,ctx):
    t=ctx['image_target'];msg=await runtime.client.get_messages(t['chat_id'],ids=t['reply_to']);raw=ctx['owner_request']['text']
    if (not msg or msg.id!=t['reply_to'] or msg.chat_id!=t['chat_id'] or msg.sender_id!=runtime.bot.OWNER_ID
            or msg.out or msg.post or msg.fwd_from or msg.via_bot_id or msg.edit_date or (msg.raw_text or '').strip()!=raw):
        raise ValueError('Owner message is not direct and unchanged')
    return msg


async def verify_owner_message(runtime,ctx):
    msg=await verified_owner_source(runtime,ctx)
    if any(type(e).__name__ in ('MessageEntityBlockquote','MessageEntityPre','MessageEntityCode') for e in msg.entities or ()):
        raise ValueError('Owner message is not direct and unchanged')


class Claims:
    def __init__(self):self.pending={}

    async def request(self, runtime,ctx,params):
        if len(json.dumps(params,ensure_ascii=False).encode())>54000:raise ValueError('Skill request too large')
        token=secrets.token_hex(32);self.pending[token]=(ctx,params,time.monotonic()+8)
        try:return await runtime.project_request({'profile_ticket':token},timeout=275)
        finally:self.pending.pop(token,None)

    def redeem(self, runtime,token):
        if not isinstance(token,str):raise ValueError('Invalid turn ticket')
        item=self.pending.pop(token,None)
        if not item:raise ValueError('Unknown or spent turn ticket')
        ctx,params,until=item
        if time.monotonic()>=until or ctx['image_cancel'].is_set() or not runtime.bridge_allowed(ctx):raise ValueError('Profile turn expired')
        target=ctx.get('image_target',{});action=params.get('action')
        if action=='owner_settings':
            if not (owner_source(runtime,ctx) if params['target'] else current_owner(runtime,ctx)) or not ctx['tools_enabled']:
                raise ValueError('Current verified owner required')
            if params['target'] and ctx['profile_scope']!=runtime.current_profile_scope(ctx):
                raise ValueError('Profile binding changed')
            peer=target['chat_id']
            if peer>0:
                from conversation_profiles import profile_for_private
                current=profile_for_private(peer,runtime.bot.OWNER_ID)
            else:
                current=runtime.current_profile_settings(peer)
            if not current or not current.get('toolsOn',True):raise ValueError('No active profile with tools enabled')
            return {'scope':None,'epoch':None,'request':{**params,'text':ctx['owner_request']['text'],
                'actor':runtime.bot.OWNER_ID,'peer':peer,'message':target['reply_to']}}
        scope=ctx['profile_scope'];peer=-ctx['uid']
        if not ctx.get('channel') or target.get('chat_id')!=peer or not target.get('reply_to') or ctx.get('curve_window') or ctx.get('self_dev'):
            raise ValueError('Not a profile conversation')
        if scope!=runtime.current_profile_scope(ctx):raise ValueError('Profile binding changed')
        current=runtime.current_profile_settings(peer)
        if action!='describe' and not (current and current.get('toolsOn',True) and ctx['tools_enabled']):raise ValueError('Tools off')
        e=ctx.get('profile_epoch')
        if action in MUTATIONS:
            if ctx.get('group_ideas')!='edit' or not ctx.get('file_delivery') or not e or epoch(scope)!=e:raise ValueError('Development grant expired')
        elif action not in READS:raise ValueError('Unsupported profile action')
        return {'scope':scope,'epoch':e,'request':params}
