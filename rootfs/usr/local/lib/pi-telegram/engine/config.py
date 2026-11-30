"""Configuration boundary for the reference client. Provision privately before enrollment."""
import json, os
from pathlib import Path

_app = Path(os.environ['CREDENTIALS_DIRECTORY'])/'app' if os.getenv('CREDENTIALS_DIRECTORY') and (Path(os.environ['CREDENTIALS_DIRECTORY'])/'app').exists() else Path('/etc/pi-web-instance/telegram-client.json')
_settings = json.loads(_app.read_text())
API_ID = _settings['api_id']
API_HASH = _settings['api_hash']
if type(API_ID) is not int or API_ID <= 0 or not isinstance(API_HASH, str) or not API_HASH:
    raise ValueError('Private Telegram API credentials required')
SESSION = str(Path(os.environ.get('PI_TG_STATE','/opt/tg-agent'))/'account.session')
PROXY = _settings.get('proxy')
