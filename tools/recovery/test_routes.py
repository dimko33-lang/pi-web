"""Exercise the two real Telegram routers, without a Telegram connection or media generation."""
from contextlib import ExitStack,asynccontextmanager
from types import SimpleNamespace as NS
from unittest.mock import patch, AsyncMock, call
import asyncio, sys
import agent_runtime as r, curve_memory as m, reply_delivery

@asynccontextmanager
async def quiet(*args,**kwargs):yield NS(enabled=False,available=False)

async def check_routes(rt,profile,waiting_id,fixture):
    seen=[]
    async def turn(uid,prompt,*args,**kw):
        goal=kw.get('curve_goal');seen.append((goal,'circle-hint' in prompt,r.SPOKEN_HINT in prompt))
        return '',False
    async def event(peer,text,msg_id,**extra):
        actor=101 if peer<0 else peer
        message=NS(raw_text=text,reply_to_msg_id=None,**extra)
        ev=NS(message=message,raw_text=text,out=False,is_group=peer<0,is_private=peer>0,sender_id=actor,chat_id=peer,id=msg_id)
        if peer<0:await rt.handle_channel(ev)
        else:await rt.handle(ev)
    with ExitStack() as st:
        st.enter_context(patch.dict(sys.modules,{'circle_reply':NS(HINT='circle-hint',send_circle=AsyncMock())}))
        st.enter_context(patch.dict(profile,{'backgroundLimit':0}))
        st.enter_context(patch.multiple(r,NativeAudio=quiet,NativeVideo=quiet,keep_typing=quiet,confirmation_key=lambda *a:None,
            voice_policy=lambda *a,**kw:None,profile_voice_preset=lambda p:'gacrux',recent_dialogue=AsyncMock(return_value=[]),
            chat_background=AsyncMock(return_value=None),confirm_image=AsyncMock(return_value=False),quota_command=lambda *a:None,
            owner_voice_command=lambda *a:None,is_voice=lambda x:False))
        st.enter_context(patch.object(rt.bot,'command',lambda text:None,create=True))
        st.enter_context(patch.object(rt.project_tasks,'matching',lambda *a:False))
        st.enter_context(patch.object(rt,'attachments',AsyncMock(return_value=([],''))))
        st.enter_context(patch.object(rt.client,'get_me',AsyncMock(return_value=NS(id=55,username='fixture')),create=True))
        st.enter_context(patch.object(rt,'sync_private_clear',AsyncMock(return_value=False)))
        question='Никитушка, объясни квантовую запутанность'
        for room,peer in [('Room',r.PUBLIC_CHAT_ID),('LightCone',r.LIGHTCONE_CHAT_ID)]:
            before=len(fixture.requests)
            with ExitStack() as help_case:
                send=help_case.enter_context(patch.object(rt.client,'send_message',AsyncMock()))
                blocked=[help_case.enter_context(patch.object(obj,attr,AsyncMock(side_effect=AssertionError(attr))))
                         for obj,attr in [(rt,'run_agent'),(rt.client,'get_messages'),(r,'recent_dialogue'),
                                          (r,'chat_background'),(r,'group_inputs')]]
                async with asyncio.timeout(2), rt.locks.setdefault(rt.state_key(-peer),asyncio.Lock()):
                    await event(peer,'Никитушка',8800)
                    await event(peer,'Никитушка',8800)  # same delivery
                    await event(peer,'Никитушка )))',8801)
                    await event(peer,'Никитушка',8802)  # new event, same text
                    await event(peer,'Никитушка…',8807)
                    await event(peer,'Никит, напомни заклинания',8808)
                    await event(peer,'Никитушка',8803,fwd_from=True)
                    await event(peer,'Никитушка',8804,entities=[r.types.MessageEntityBlockquote(offset=0,length=9)])
                    with patch.dict(profile,{'replyMode':'mentions'}):
                        await event(peer,'Никитушка',8805)
                assert send.await_args_list==[call(peer,m.command_help(),reply_to=i,parse_mode=None) for i in (8800,8801,8802,8807,8808)]
                assert 'М-м? 😊' in send.await_args.args[1] and send.await_args.args[1].endswith('Мной — по взаимной договорённости. 🌹')
                for dependency in blocked:dependency.assert_not_awaited()
                assert len(fixture.requests)==before
            with patch.object(fixture,'mode','plain'), patch.object(reply_delivery,'deliver_reply',AsyncMock(return_value=9101)) as delivered:
                await event(peer,question,8806)
                assert len(fixture.requests)==before+1 and question in str(fixture.requests[-1]['messages']),room
                assert delivered.await_count==1 and delivered.await_args.args[1:4]==(peer,8806,'isolated done'),room
                rose='Никитушка, это тебе. 🌹'
                await event(peer,rose,8809)
                assert len(fixture.requests)==before+2 and rose in str(fixture.requests[-1]['messages']),room
                assert delivered.await_count==2 and delivered.await_args.args[1:4]==(peer,8809,'isolated done'),room
            print('PASS',room,': identical help before lock, no model/history; duplicate, quote, forward and mentions-only filtered; question reached Pi',flush=True)
        with patch.object(rt,'run_agent',turn):
            for peer in (r.CURVELAB_CHAT_ID,19):
                seen.clear()
                for i,text in enumerate(['Ника, расскажи о закате','Ники, покажи улыбку','Никит, расскажи про стоп-слово','Ники, продолжай','Ника, продолжай '+waiting_id]):
                    await event(peer,text,8200+i)
                assert len(seen)==5,(peer,seen)
                assert seen[0]==(None,False,True) and seen[1]==(None,True,False),seen
                assert seen[2][0]=='Никит, расскажи про стоп-слово',seen
                assert [(m.command(goal),circle,voice) for goal,circle,voice in seen[3:]]==[(('resume',None),False,False),(('resume',waiting_id),False,False)],seen
        delivered=AsyncMock(return_value=9100)
        with patch.object(reply_delivery,'deliver_reply',delivered):
            await event(r.CURVELAB_CHAT_ID,'Ники, продолжай '+waiting_id,8205)
            assert delivered.await_count==1 and delivered.await_args.args[3]=='continued from checkpoint'
    print('PASS group + DM name formatting, voice/circle prompts unchanged, human resume reached the real read-only Pi',flush=True)
