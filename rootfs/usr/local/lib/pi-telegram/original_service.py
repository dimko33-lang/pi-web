"""Account plumbing for the original Telegram transport. The Frankfurt handlers retain ownership of turns, tools and polls."""
import asyncio
import importlib.util
import logging
import os
from pathlib import Path
import pwd

from account_ipc import history_handler, inherited_socket, service_config, verify_session

log = logging.getLogger('nikita')

def exporter(name):
    spec = importlib.util.spec_from_file_location('salon_' + name, '/usr/local/lib/nikita-salon-' + name + '.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.collect

class OriginalService:
    def __init__(self, root, owner_id):
        account, self.identity = service_config('nikita', Path('/etc/pi-web-instance/telegram-accounts.json'), Path(os.environ['CREDENTIALS_DIRECTORY']))
        if account.get('original') is not True or Path(account['state']).resolve() != root or owner_id <= 0 or owner_id == self.identity or os.getenv('PI_TG_BOUND_ACCOUNT'):
            raise RuntimeError('Invalid original account scope')
        self.socket = inherited_socket()
        self.tasks = []

    async def verify(self, client):
        return await verify_session(client, self.identity)

    async def start(self, runtime, client):
        import conversation_profiles as profiles
        def peers():
            out = dict(profiles.CHAT_PROFILES)
            out.update((r['id'], 'guest_dm') for r in runtime.access.users() if r['active'] and r['id'] > 0)
            out[runtime.bot.OWNER_ID] = 'owner_dm'
            return out
        self.history = await asyncio.start_unix_server(history_handler(runtime, peers, pwd.getpwnam('pi-browser').pw_uid), sock=self.socket, limit=2048)
        history, preview = exporter('history'), exporter('piwep')
        lock = asyncio.Lock()
        async def cycle(kind, period):
            while True:
                try:
                    async with lock:
                        if kind == 'history':
                            await history(client)
                        else:
                            await preview(client)
                            await preview(client, lightcone=True)
                    log.info('Salon collector completed: %s', kind)
                except Exception as error:
                    log.warning('Salon collector deferred: %s (%s)', kind, type(error).__name__)
                await asyncio.sleep(period)
        self.tasks = [asyncio.create_task(cycle('history', 180)), asyncio.create_task(cycle('preview', 300))]

    async def close(self):
        self.history.close()
        await self.history.wait_closed()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
