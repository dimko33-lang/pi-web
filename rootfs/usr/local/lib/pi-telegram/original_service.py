"""Account plumbing for the original Telegram transport. The Frankfurt handlers retain ownership of turns, tools and polls."""
import os
from pathlib import Path

from account_ipc import service_config, verify_session

class OriginalService:
    def __init__(self, root, owner_id):
        account, self.identity = service_config('nikita', Path('/etc/pi-web-instance/telegram-accounts.json'), Path(os.environ['CREDENTIALS_DIRECTORY']))
        if account.get('original') is not True or Path(account['state']).resolve() != root or owner_id <= 0 or owner_id == self.identity or os.getenv('PI_TG_BOUND_ACCOUNT'):
            raise RuntimeError('Invalid original account scope')

    async def verify(self, client):
        return await verify_session(client, self.identity)
