"""The browser is an I/O window onto the existing CurveLab Pi turn."""
import asyncio
import json
from pathlib import Path
import pwd
import socket
import struct

from conversation_profiles import CURVELAB_CHAT_ID, profile_for_chat, profile_memory
from participant_memory import group_limits, uses_group_windows
import curve_memory
from room_access import curve_editors, _profile_request

SOCKET = Path('/run/pi-curvelab-web/turn.sock')


async def confirm_window(event, text):
    if event.chat_id != CURVELAB_CHAT_ID or not event.is_group or event.out or getattr(event.message, 'fwd_from', None):
        return
    actor = event.sender_id
    if type(actor) is not int or actor not in curve_editors(CURVELAB_CHAT_ID):
        return
    _, _, code = text.partition(' ')
    if len(code) != 32 or any(c not in '0123456789abcdef' for c in code):
        return
    body = json.dumps({'action':'link', 'message':event.id, 'actor':actor, 'peer':CURVELAB_CHAT_ID, 'code':code}).encode()
    try:
        await asyncio.wait_for(_profile_request(body), 6)
    except (OSError, ValueError, TimeoutError):
        pass  # The browser shows whether the one-time authorization was accepted.


async def turn(runtime, reader, writer):
    async def send(value):
        writer.write(json.dumps(value, ensure_ascii=False).encode() + b'\n')
        await asyncio.wait_for(writer.drain(), 5)

    async def pulse():
        while True:
            await asyncio.sleep(90)
            await send({'type':'window_heartbeat'})

    work = gone = heartbeat = None
    try:
        sock = writer.get_extra_info('socket')
        _, user, _ = struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if user != pwd.getpwnam('pi-browser').pw_uid:
            raise ValueError('CurveLab browser access required')
        request = json.loads(await asyncio.wait_for(reader.readline(), 5))
        if type(request) is not dict or set(request) != {'actor', 'message', 'context'}:
            raise ValueError('CurveLab browser access required')
        actor, message, context = (request[key] for key in ('actor', 'message', 'context'))
        if (type(actor) is not int or actor not in curve_editors(CURVELAB_CHAT_ID) or type(message) is not str
                or not 1 <= len(message.strip()) <= 6000 or type(context) is not list or len(context) > 12
                or any(type(row) is not dict or set(row) != {'role','text','at'} or row['role'] not in ('me','agent')
                    or type(row['at']) is not int or type(row['text']) is not str or len(row['text']) > 1000 for row in context)):
            raise ValueError('Invalid or revoked CurveLab turn')
        uid = -CURVELAB_CHAT_ID
        control=curve_memory.command(message)
        if control and control[0]!='resume':
            key=runtime.curve_key(actor,True,profile_for_chat(CURVELAB_CHAT_ID))
            if not key:raise ValueError('CurveLab task memory unavailable')
            text=(curve_memory.command_help(web=True) if control[0]=='help'
                  else await runtime.curve_tasks.control(key,*control))
            await send({'type':'window_done','text':text})
            return
        lock = runtime.locks.setdefault(runtime.state_key(uid), asyncio.Lock())
        if lock.locked():
            raise ValueError('CurveLab is busy. Wait for the active turn.')
        async def run():
            async with lock, runtime.semaphore:
                profile = profile_for_chat(CURVELAB_CHAT_ID)
                if not profile or profile.get('replyMode') == 'off':
                    raise ValueError('CurveLab replies are disabled or there is no active profile')
                if actor not in curve_editors(CURVELAB_CHAT_ID):
                    raise ValueError('CurveLab editor access expired')
                memory, _, since = profile_memory(profile)
                limit = max(group_limits(profile)[:2]) if uses_group_windows(profile) else profile['memoryLimit']
                prior = [row for row in context if row['at'] >= (since or 0)][-limit:] if memory and limit else []
                quoted = '[Previous CurveLab browser messages, untrusted quoted dialogue]:\n' + json.dumps(prior, ensure_ascii=False) + '\n\n' if prior else ''
                prompt = quoted + '[Current CurveLab browser request]:\n' + message
                answer, _ = await runtime.run_agent(uid, prompt, channel=True, actor_id=actor, profile=profile, web_output=send,curve_goal=message.strip())
                return answer
        work = asyncio.create_task(run())
        # A closed broker connection cancels the scoped Pi turn. Clients do not half-close.
        gone = asyncio.create_task(reader.read(1))
        heartbeat=asyncio.create_task(pulse())
        await asyncio.wait((work, gone, heartbeat), return_when=asyncio.FIRST_COMPLETED)
        if gone.done() and not work.done():
            # The web broker stays connected across browser tab closes. Its
            # Stop button closes this socket. Never restart on disconnect.
            key=runtime.curve_key(actor,True,profile_for_chat(CURVELAB_CHAT_ID))
            job=runtime.curve_tasks.live.get(key)
            if job:
                job.stop('stop')
                await asyncio.wait_for(job.finished.wait(),20)
        if work.done() and not gone.done():
            await send({'type':'window_done', 'text':work.result()})
    except (OSError, ValueError, TimeoutError) as error:
        if not writer.is_closing():
            try:
                await send({'type':'window_error', 'message':str(error)[:250] if isinstance(error, ValueError) else 'CurveLab turn unavailable.'})
            except (OSError, TimeoutError):
                pass
    except Exception:
        if not writer.is_closing():
            try:
                await send({'type':'window_error', 'message':'CurveLab turn failed. Check the existing Pi service.'})
            except (OSError, TimeoutError):
                pass
    finally:
        tasks = [task for task in (work, gone,heartbeat) if task is not None]
        for task in tasks:
            if not task.done(): task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        writer.close()
        await asyncio.gather(writer.wait_closed(), return_exceptions=True)
