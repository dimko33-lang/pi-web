"""One independent sync loop per registered group on the existing authenticated client."""
import asyncio
import hashlib
import json
import logging
import sys

from telethon import errors, types, utils
from conversation_profiles import profile_for_chat
from room_navigation import RoomReader, version, catalog
from telegram_search import reply_ref

WORKER = '/opt/nikita-alexandria/room_updates.py'
BATCH = 60
POLL = 60
log = logging.getLogger('nikita')


async def worker(request):
    payload = json.dumps(request,ensure_ascii=False,separators=(',',':')).encode()
    if len(payload)>=4*1024*1024:
        raise ValueError('Index batch size exceeded')
    proc = await asyncio.create_subprocess_exec(sys.executable,'-ISB',WORKER,
        env={'LC_ALL':'C.UTF-8'},stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL)
    try:
        async with asyncio.timeout(35):
            out,_ = await proc.communicate(payload)
        if proc.returncode or len(out)>4096:
            raise RuntimeError('Index transaction failed')
        return json.loads(out)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


def row(reader,entity,msg):
    if msg is None or isinstance(msg,types.MessageEmpty):
        return None
    if msg.chat_id!=reader.room:
        raise ValueError('Foreign chat')
    if (getattr(msg,'action',None) or getattr(msg,'ttl_period',None) or
            not reader.eligible(msg,reader.room,entity)):
        return None
    peer,parent,_ = reply_ref(msg)
    if peer!=reader.room or type(parent) is not int or not 0<parent<msg.id:
        parent=None
    sender = utils.get_display_name(msg.sender) if msg.sender else ''
    body=msg.message or ''
    spans=[]; blocks=[]; pos=0
    encoded=body.encode('utf-16-le')
    for e in sorted(getattr(msg,'entities',None) or (),key=lambda e:e.offset):
        if not isinstance(e,types.MessageEntityBlockquote):continue
        a,b=e.offset*2,(e.offset+e.length)*2
        if not pos<=a<b<=len(encoded):continue
        spans.append(encoded[pos:a].decode('utf-16-le','replace'))
        blocks.append(encoded[a:b].decode('utf-16-le','replace'));pos=b
    spans.append(encoded[pos:].decode('utf-16-le','replace'))
    quote=getattr(getattr(msg,'reply_to',None),'quote_text',None) if parent else None
    return dict(mid=msg.id,sent=int(msg.date.timestamp()),body=body,name=sender,parent=parent,
                sender=msg.sender_id,forwarded=bool(getattr(msg,'fwd_from',None)),
                spans=spans,blocks=blocks,quote=quote or '')


async def step(client,peer,owner):
    if peer not in catalog.GROUPS or type(owner) is not int or owner<=0:
        raise PermissionError('Unregistered archive')
    def boundary():
        return version(profile_for_chat(peer))
    scope=boundary()
    if not scope:
        return None
    reader=RoomReader(client,None,peer,scope[1])
    entity,_,_=await reader.source(peer)
    common=dict(peer=peer,since=scope[1],min_id=reader.min_id)
    plan=await worker(dict(common,op='plan'))
    cursor=through=plan['cursor']
    # Oldest first: a long outage can take many pages. Never send these rows to a reply handler.
    page=await client.get_messages(entity,min_id=max(cursor,reader.min_id),reverse=True,limit=BATCH)
    new=[]
    for msg in page:
        if type(msg.id) is not int or not through<msg.id<2**31:
            raise ValueError('Unexpected history order')
        item=row(reader,entity,msg)
        if item is not None:
            new.append(item)
        through=msg.id
    backlog=len(page)==BATCH
    audit=[]
    if plan['audit'] and not backlog:
        # Never infer a deletion from a gap in history or a partial response.
        ids=plan['audit']
        messages=await client.get_messages(entity,ids=ids)
        if len(messages)==len(ids) and all(m is None or m.id==mid for mid,m in zip(ids,messages)):
            for mid,msg in zip(ids,messages):
                audit.append(row(reader,entity,msg) or dict(mid=mid,missing=True))
    samples=[]
    if plan.get('samples') and not backlog:
        ids=plan['samples']
        messages=await client.get_messages(entity,ids=ids)
        if len(messages)==len(ids) and all(m is None or m.id==mid for mid,m in zip(ids,messages)):
            for mid,m in zip(ids,messages):
                sample=dict(mid=mid)
                if reader.eligible(m,peer,entity):
                    sample.update(sender=m.sender_id,sent=int(m.date.timestamp()),
                                  digest=hashlib.sha256((m.message or '').encode()).hexdigest())
                samples.append(sample)
    if boundary()!=scope:
        return None
    result=await worker(dict(common,op='commit',cursor=cursor,through=through,
                             backlog=backlog,new=new,audit=audit,samples=samples))
    return dict(added=len(new),audited=len(audit),sampled=len(samples),backlog=backlog,incremental=result['incremental'])


async def run(client,peer,owner,delay=0):
    label=catalog.source(peer).title
    report=True
    while True:
        if delay:
            await asyncio.sleep(delay)
        try:
            async with asyncio.timeout(100):
                result=await step(client,peer,owner)
            if result is None:
                if report:log.info('%s index paused by profile',label)
                delay=POLL
            else:
                if report or result['added'] or result['audited'] or result['sampled']:
                    log.info('%s index synced added=%d incremental=%d audited=%d backlog=%s sampled=%d',
                             label,result['added'],result['incremental'],result['audited'],result['backlog'],result['sampled'])
                delay=5 if result['backlog'] else POLL
            report=False
        except errors.FloodWaitError as exc:
            delay=max(POLL,exc.seconds+2)
            report=True
            log.warning('%s index rate limited delay=%d',label,delay)
        except Exception as exc:
            delay=min(900,max(POLL,delay*2))
            report=True
            log.warning('%s index retry delay=%d type=%s',label,delay,type(exc).__name__)
