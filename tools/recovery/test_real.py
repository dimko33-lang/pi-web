"""Offline: real Pi, project extension, broker, JSON collector, loopback-only fake model."""
import asyncio, json, os, time, sys, signal
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import agent_runtime as r, curve_memory as m, room_access, curve_window

HERE=Path.cwd()
assert HERE.parent==Path('/tmp') and HERE.name.startswith('pi-recovery-') and Path.home()==HERE/'home' and not (HERE/'home/.pi').exists(), 'Only run via the isolated fixture driver'
PI='/opt/pi-web-runtime/node_modules/.bin/pi'
PEER=r.CURVELAB_CHAT_ID
p=dict(replyMode='addressed',toolsOn=True,memory=True,memoryLimit=3,memoryEpoch='first',memoryResetAt=0,piOn=True,systemPrompt=False,character='',customPrompt='',customOn=False,tail='',tailOn=False,baseOn=False)
REQUEST='Synthetic goal: compare vector handles. No editor changes.'
async def model(profile,pi):return 'fixture/echo','off'
class Client:
    def __init__(self):self.replies=[];self.deleted=False
    async def get_messages(self,peer,ids):
        if isinstance(ids,list):return [await self.get_messages(peer,i) for i in ids]
        assert peer in (PEER,r.PUBLIC_CHAT_ID,r.SALON_CHAT_ID,19,104) and ids==272
        if self.deleted:return None
        return NS(id=ids,chat_id=peer,sender_id=101 if peer==PEER else (peer if peer>0 else 19),out=False,date=datetime.now(timezone.utc),raw_text=REQUEST)
    async def send_message(self,peer,text,**kw):
        assert peer==PEER
        self.replies.append(text)
class State:
    def __init__(self,path):
        import sqlite3
        self.ids=set();self.db=sqlite3.connect(':memory:')
        self.db.execute('CREATE TABLE drafts(id INTEGER, title TEXT, reply_to INTEGER,status TEXT)')
    def get(self,x,*args):return None
    def pending(self):return None
    def seen(self,x):
        if x in self.ids:return True
        self.ids.add(x);return False
class Fixture:
    def __init__(self):
        self.mode='normal';self.requests=[];self.done=asyncio.Event();self.hit=asyncio.Event()
    async def serve(self,reader,writer):
        try:
            head=await reader.readuntil(b'\r\n\r\n')
            headers=dict(s.split(': ',1) for s in head.decode().split('\r\n')[1:] if ': ' in s)
            b=json.loads(await reader.readexactly(int({k.lower():v for k,v in headers.items()}['content-length'])))
            self.requests.append(b);turn=json.dumps(b.get('messages'))
            tools=[t['function']['name'] for t in b.get('tools',[])]
            recovered='[CurveLab recovery:' in turn or '[Research recovery:' in turn
            if recovered:
                assert 'evidence-4829' in turn and REQUEST in turn
                assert set(tools)<=m.READ_TOOLS and 'browser' in tools
                if '[CurveLab recovery:' in turn:assert 'curvelab_command' in tools
                assert 'previous dialogue marker' not in turn
            has_result='evidence-4829' in turn or 'Task recovery allows public reads only' in turn
            if self.mode.startswith('web-'):assert tools==['browser'],tools
            if self.mode in ('stop','restart','watchdog','manual') and has_result and not recovered:
                self.hit.set()
                await reader.read();return
            answer='continued from checkpoint' if recovered else 'isolated done'
            if has_result or self.mode=='plain':
                delta={'content':answer};why='stop'
            else:
                assert 'browser' in tools
                arguments={'operation':'read','url':'https://example.org/study?ref=discard'}
                if self.mode=='web-deny':arguments.update(operation='evaluate',script='1+1')
                delta={'tool_calls':[{'index':0,'id':'call_synthetic','type':'function','function':{'name':'browser','arguments':json.dumps(arguments)}}]}
                why='tool_calls'
            chunks=[]
            for packet,reason in [({'role':'assistant'},None),(delta,None),({},why)]:
                obj={'id':'chatcmpl-fixture','object':'chat.completion.chunk','created':int(time.time()),'model':'echo','choices':[dict(index=0,delta=packet,finish_reason=reason)]}
                chunks.append('data: '+json.dumps(obj)+'\n\n')
            chunks.append('data: [DONE]\n\n');body=''.join(chunks).encode()
            writer.write(b'HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Type: text/event-stream\r\nContent-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body);await writer.drain()
        finally:writer.close()

async def test():
    fix=Fixture();server=await asyncio.start_server(fix.serve,'127.0.0.1',0)
    modeldir=Path.home()/'.pi/agent';modeldir.mkdir(mode=0o700,parents=True,exist_ok=True)
    (modeldir/'models.json').write_text(json.dumps({'providers':{'fixture':{'baseUrl':'http://127.0.0.1:'+str(server.sockets[0].getsockname()[1])+'/v1','api':'openai-completions','apiKey':'offline-only','models':[{'id':'echo','name':'echo','reasoning':False,'input':['text'],'contextWindow':64000,'maxTokens':3000}]}}}))
    (modeldir/'settings.json').write_text(json.dumps(dict(quietStartup=True,enableInstallTelemetry=False)))
    r.curve_editors=room_access.curve_editors=curve_window.curve_editors=lambda peer:(101,102) if peer==PEER else ()
    r.profile_for_chat=curve_window.profile_for_chat=lambda peer:p
    r.profile_model=model
    r.profile_for_private=lambda uid,owner:p
    r.addressing_snapshot=lambda peer:('addressed',())
    bot=NS(HERE=HERE,OWNER_ID=19,State=State,PI_BIN=PI,provider_error=lambda msg:RuntimeError(str(msg)[-400:]))
    client=Client();rt=r.Runtime(bot,client,State(None));rt.access.allowed=lambda uid:uid in (19,104)
    rt.access.admit_incoming=rt.access.allowed
    dm=[]
    async def dm_reply(uid,answer):dm.append((uid,answer))
    rt.reply=dm_reply
    async def dm_control(uid,cmd,mid,**kwargs):
        message=NS(raw_text=cmd,**kwargs)
        await rt.handle(NS(sender_id=uid,chat_id=uid,is_private=True,message=message,raw_text=cmd,id=mid,out=False))
    async def source(msg,**kwargs):
        assert msg.get('action')=='browser' and msg.get('operation')=='read'
        return {'tool':'web_read','title':'Example','url':msg['url'],'text':'evidence-4829'}
    rt.project_request=source
    rt.server=await asyncio.start_unix_server(rt.bridge,rt.socket,limit=200000)
    async def invoke(goal=REQUEST,actor=101,web=False,mid=272):
        async def send(event):pass
        try:
            return (await rt.run_agent(-PEER,'previous dialogue marker\n'+goal,profile=p,channel=True,actor_id=actor,group_ideas='edit',dialogue=[],telegram_message_id=None if web else mid,curve_goal=goal,web_output=send if web else None))[0]
        except Exception:
            print('fixture requests',len(fix.requests),'store',[(x['state'],x['steps']) for x in rt.curve_tasks.entries()]);raise
    async def event(control,mid=982,actor=101,**kw):
        msg=NS(raw_text=control,**kw)
        await rt.handle_channel(NS(id=mid,message=msg,chat_id=PEER,sender_id=actor,out=False,is_group=True))
    print('Real Pi, isolated home:',os.getuid(),flush=True)
    assert await invoke()=='isolated done'
    key=rt.curve_key(101,False,p)
    row=rt.curve_tasks.mine(key)[0];assert row['state']=='completed' and row['pages']==1
    assert not rt.processes and not rt.tokens
    print('PASS real Pi JSON + real extension + bridge + durable browser receipt',flush=True)
    fix.mode='plain'
    assert await invoke(actor=103)=='isolated done'
    assert '@checkpoint' not in str(fix.requests[-1]) and len(rt.curve_tasks.entries())==1
    assert await invoke(web=True)=='isolated done'
    print('PASS non-editor did not receive project guidance / plain chat not stored',flush=True)
    fix.mode='watchdog';fix.hit.clear()
    with patch.object(m,'CYCLE_SECONDS',5):
        value=await invoke()
    assert fix.hit.is_set() and value=='continued from checkpoint',value
    assert rt.curve_tasks.mine(key)[0]['cycle']==2
    print('PASS real Pi watchdog -> different read-only Pi process -> recovered evidence',flush=True)
    fix.mode='stop';fix.hit.clear()
    ongoing=asyncio.create_task(invoke())
    await asyncio.wait_for(fix.hit.wait(),9)
    pid=rt.processes[-PEER].pid
    lock=rt.locks.setdefault(-PEER,asyncio.Lock())
    async with lock:
        await event('/stop',mid=978,fwd_from=True);await event('/stop',mid=979,actor=103)
        assert not ongoing.done() and all('Нет такой' in text for text in client.replies)
        client.replies.clear()
        await event('Никит, стоп!',mid=976,entities=[r.types.MessageEntityBlockquote(offset=0,length=12)])
        await event('Никит, стоп!',mid=977,edit_date=True)
        assert not client.replies and not ongoing.done()
        await event('Ники, команды',mid=974);assert 'Никит, продолжай' in client.replies[-1] and '/' not in client.replies[-1]
        await event('Никит, статус.',mid=980);assert 'источников: 1' in client.replies[-1]
        await event('Никит, стоп!!!');await event('Никит, стоп!!!');assert len(client.replies)==3
    assert 'остановлена' in client.replies[-1];assert (await ongoing)==''
    try:os.kill(pid,0)
    except ProcessLookupError:pass
    else:raise AssertionError('Pi still running')
    assert rt.curve_tasks.mine(key)[0]['state']=='stopped'
    print('PASS Telegram controls ahead of lock, duplicates, grants, forwarded Stop rejected, process reaped',flush=True)
    fix.mode='manual';fix.hit.clear();ongoing=asyncio.create_task(invoke())
    await asyncio.wait_for(fix.hit.wait(),9)
    job=rt.curve_tasks.live[key];await event('Ника, пауза ))',mid=990);await ongoing
    assert client.replies[-1].endswith('Никит, продолжай '+job.id)
    await event('Никит, задачи',mid=989);assert 'Никит, продолжай '+job.id in client.replies[-1]
    assert job.data['state']=='paused'
    rt.curve_tasks=m.Store(rt.curve_tasks.path)
    before=len(fix.requests)
    assert 'Нет единственной' in await invoke('/resume '+job.id,web=True,mid=991)
    assert 'Нет единственной' in await invoke('/resume '+job.id,actor=102,mid=992)
    assert len(fix.requests)==before
    from test_routes import check_routes
    await check_routes(rt,p,job.id,fix)
    assert len(rt.curve_tasks.live)==0
    assert rt.curve_tasks.mine(key)[0]['state']=='completed'
    print('PASS durable manual resume; web and second editor denied Telegram checkpoint',flush=True)
    fix.mode='watchdog';fix.hit.clear()
    with patch.object(m,'CYCLE_SECONDS',5):
        assert await invoke(web=True)=='continued from checkpoint'
    assert rt.curve_tasks.mine(rt.curve_key(101,True,p))[0]['source'] is None
    print('PASS web-only checkpoint and continuation',flush=True)
    # The Node broker retains this private socket across tab closes; its
    # explicit Stop destroys the socket. Exercise that edge with real Pi.
    websock=HERE/'test-web.sock'
    with patch.object(curve_window.pwd,'getpwnam',return_value=NS(pw_uid=os.getuid())):
        listener=await asyncio.start_unix_server(lambda rd,wr:curve_window.turn(rt,rd,wr),path=websock)
        before=len(fix.requests)
        for name in ('Никитушка','Никитушка )))'):
            rd,wr=await asyncio.open_unix_connection(websock)
            wr.write(json.dumps(dict(actor=101,message=name,context=[])).encode()+b'\n');await wr.drain()
            assert json.loads(await rd.readline())=={'type':'window_done','text':m.command_help(web=True)}
            wr.close();await wr.wait_closed()
        assert len(fix.requests)==before
        print('PASS CurveLab Web: nickname returned Web-specific help without Pi',flush=True)
        fix.mode='stop';fix.hit.clear()
        rd,wr=await asyncio.open_unix_connection(websock)
        wr.write(json.dumps(dict(actor=101,message=REQUEST,context=[])).encode()+b'\n');await wr.drain()
        await asyncio.wait_for(fix.hit.wait(),9)
        wk=rt.curve_key(101,True,p);live=rt.curve_tasks.live[wk]
        wr.close();await wr.wait_closed();await asyncio.wait_for(live.finished.wait(),5)
        assert live.data['state']=='stopped' and not rt.processes
        await asyncio.sleep(.2)
        rd,wr=await asyncio.open_unix_connection(websock)
        wr.write(json.dumps(dict(actor=101,message='Никит, задачи!',context=[])).encode()+b'\n');await wr.drain()
        result=json.loads(await rd.readline());assert live.id in result['text'] and 'остановлена' in result['text']
        wr.close();await wr.wait_closed();listener.close();await listener.wait_closed()
    print('PASS web window Stop -> terminal checkpoint; /tasks available after reopening',flush=True)
    fix.mode='restart';fix.hit.clear();ongoing=asyncio.create_task(invoke())
    await asyncio.wait_for(fix.hit.wait(),9);job=rt.curve_tasks.live[key]
    os.kill(rt.processes[-PEER].pid,signal.SIGKILL)
    try:await ongoing
    except RuntimeError:pass
    assert job.data['state']=='interrupted'
    assert rt.curve_tasks.find(key,job.id)
    assert not rt.curve_tasks.find(rt.curve_key(101,False,{**p,'memoryEpoch':'second'}),job.id)
    client.deleted=True;before=len(fix.requests)
    assert await invoke('/resume '+job.id,mid=994)==''
    assert len(fix.requests)==before and rt.curve_tasks.mine(key)[0]['state']=='sealed'
    print('PASS Pi SIGKILL -> interrupted, no replay after reset or deleted Telegram source',flush=True)
    client.deleted=False
    for peer in (r.PUBLIC_CHAT_ID,19,104,r.SALON_CHAT_ID):
        actor=peer if peer>0 else 19
        current=rt.task_key(peer,actor,False,p)
        async def run(goal=REQUEST):
            if peer==19:rt.current_requests[peer]={'message_id':272 if goal==REQUEST else 273,'text':goal,'forwarded':False}
            return (await rt.run_agent(abs(peer),'previous dialogue marker\\n'+goal,profile=p,channel=peer<0,
                actor_id=actor if peer<0 else None,group_ideas='edit' if peer<0 else None,dialogue=[],
                telegram_message_id=272 if goal==REQUEST else 273,curve_goal=goal))[0]
        fix.mode='manual';fix.hit.clear()
        with patch.object(m,'CYCLE_SECONDS',.1):
            active=asyncio.create_task(run());await asyncio.wait_for(fix.hit.wait(),10)
            item=rt.curve_tasks.live[current];assert not item.automatic
            assert (item.project=='nikita_command')==(peer in (19,r.PUBLIC_CHAT_ID)),(peer,item.project)
            if peer>0:
                dm.clear()
                async with rt.locks.setdefault(peer,asyncio.Lock()):
                    await dm_control(peer,'/stop',310,fwd_from=True);assert not dm and not active.done()
                    await dm_control(peer,'Никит, статус.',311);assert item.id in dm[-1][1]
                    await dm_control(peer,'Ники, пауза!',312);await dm_control(peer,'Ники, пауза!',312)
                    assert len(dm)==2 and item.id in dm[-1][1]
            else:assert item.id in await rt.curve_tasks.control(current,'pause')
            await active
        assert (await run('Никит, продолжай' if peer!=104 else '/resume '+item.id))=='continued from checkpoint'
        assert rt.curve_tasks.mine(current)[0]['state']=='completed'
        assert rt.task_key(peer,actor,False,{**p,'memory':False}) is None
        assert rt.task_key(peer,actor,False,{**p,'toolsOn':False}) is None
        assert rt.task_key(peer,actor,False,{**p,'replyMode':'off'}) is None
        assert rt.task_key(peer,actor,False,p,6)!=current
        assert item.id in await rt.task_control(current,('tasks',None),peer,actor)
        client.deleted=True
        if peer>0:
            await dm_control(peer,'/tasks',313);assert item.id not in dm[-1][1]
        assert item.id not in await rt.task_control(current,('tasks',None),peer,actor)
        client.deleted=False
    print('PASS real Pi: Room, private owner, admitted private guest, non-project group, no extra time or grants, manual recovery',flush=True)
    allowed=[]
    async def browser(rd,wr):
        data=json.loads(await rd.readline());allowed.append(data['operation'])
        wr.write(b'{"text":"evidence-4829","url":"https://example.org/study"}\n');await wr.drain();wr.close()
    endpoint=str(HERE/'offline-public.sock');test_browser=await asyncio.start_unix_server(browser,endpoint)
    for mode in ('web-read','web-deny'):
        fix.mode=mode
        proc=await asyncio.create_subprocess_exec(PI,'-p','--model','fixture/echo','--thinking','off','--mode','json','--approve',
            '--no-session','--no-context-files','--no-skills','--no-prompt-templates','--no-extensions','--no-builtin-tools','--no-mcp',
            '--tools','browser','--extension',str(HERE/'host.ts'),'Offline Web test',stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE,
            env={**os.environ,'PI_SCOPED_TOOLS':'["browser"]','PI_WEB_TASK_RECOVERY':'1','PI_BROWSER_SOCKET':endpoint})
        output,error=await asyncio.wait_for(proc.communicate(),13)
        assert proc.returncode==0 and b'isolated done' in output,(proc.returncode,error[-200:])
        assert (b'Task recovery allows public reads only' if mode=='web-deny' else b'evidence-4829') in output
    assert allowed==['read'],allowed
    test_browser.close();await test_browser.wait_closed()
    print('PASS real native Web Pi and host extension: browser read reached the mock worker; evaluate denied upstream',flush=True)
    rt.server.close();await rt.server.wait_closed();server.close();await server.wait_closed()

asyncio.run(asyncio.wait_for(test(),118))
