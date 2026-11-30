"""Service entrypoint for an already enrolled bound account. No enrollment or legacy Nikita startup."""
import asyncio
import os
from pathlib import Path
import pwd
import signal
import stat
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from account_ipc import service_config, inherited_socket, verify_session, history_handler

async def serve(account, ident, bot, client, listener, stop, runtime_type, read_bindings, event_type, state_request):
    rt = server = watch = stopping = None
    active = set()
    accepting = False
    try:
        await client.connect()
        me = await verify_session(client, ident)
        rt = runtime_type(bot, client, account, me.id, int(time.time()))
        rt.me = me
        await rt.start()
        def current(): return read_bindings(account, rt.panel)
        server = await asyncio.start_unix_server(history_handler(rt, current, pwd.getpwnam('pi-browser').pw_uid), sock=listener, limit=2048)
        async def incoming(event):
            if not accepting or stop.is_set(): return
            task = asyncio.current_task()
            active.add(task)
            try: await rt.incoming(event)
            finally: active.discard(task)
        client.add_event_handler(incoming, event_type(incoming=True))
        async def bindings_watch():
            while not stop.is_set():
                await asyncio.sleep(1)
                if current() != rt.peers: return
        await client(state_request())
        accepting = True
        print('READY account='+account['key']+' bound='+str(len(rt.peers)), flush=True)
        watch = asyncio.create_task(bindings_watch())
        stopping = asyncio.create_task(stop.wait())
        completed, _ = await asyncio.wait([client.disconnected, watch, stopping], return_when=asyncio.FIRST_COMPLETED)
        for task in completed: task.result()
    finally:
        accepting = False
        for task in (watch, stopping):
            if task is not None: task.cancel()
        await asyncio.gather(*(t for t in (watch,stopping) if t is not None), return_exceptions=True)
        if server: server.close(); await server.wait_closed()
        else: listener.close()
        # SIGTERM fences new turns before waiting for any reply/delivery already in progress.
        if active: await asyncio.gather(*tuple(active), return_exceptions=True)
        try:
            if rt: await rt.close()
        finally: await client.disconnect()

async def main(key):
    creds = Path(os.environ['CREDENTIALS_DIRECTORY'])
    account, ident = service_config(key, Path('/etc/pi-web-instance/telegram-accounts.json'), creds)
    if key != 'dim' or account.get('original') is not False or not (creds/'app').is_file():
        raise ValueError('Expected bound Dim instance and its service credentials')
    owner = pwd.getpwnam('pi-tg-dim').pw_uid
    session = Path(account['state'])/'account.session'; s = session.lstat()
    if os.geteuid()!=owner or not stat.S_ISREG(s.st_mode) or s.st_uid!=owner or s.st_mode & 0o077 or not s.st_size:
        raise ValueError('Expected private enrolled session owned by this service')
    os.environ['PI_TG_BOUND_ACCOUNT'] = key
    sys.path.insert(0, str(HERE/'engine'))
    import agent_server as bot
    from bound_account import BoundRuntime, bindings
    from telethon import events, functions
    if bot.HERE!=Path(account['state']).resolve() or bot.OWNER_ID!=0 or Path(bot.SESSION)!=session: raise ValueError('Account scope mismatch')
    listener=inherited_socket()
    stop=asyncio.Event();loop=asyncio.get_running_loop()
    for sig in (signal.SIGINT,signal.SIGTERM):loop.add_signal_handler(sig,stop.set)
    client=bot.TelegramClient(bot.SESSION,bot.API_ID,bot.API_HASH,catch_up=False,flood_sleep_threshold=0);client.session.save_entities=False
    await serve(account,ident,bot,client,listener,stop,BoundRuntime,bindings,events.NewMessage,functions.updates.GetStateRequest)

if __name__=='__main__': asyncio.run(main(sys.argv[1]))
