"""Account service identity and session verification. No polling or login."""
import json, os, pwd
from pathlib import Path


def service_config(key, registry, credential_dir):
    accounts=json.loads(registry.read_bytes())
    matches=[a for a in accounts if a['key']==key]
    if len(matches)!=1: raise ValueError('Unknown or ambiguous service account')
    a=matches[0]; root=Path(a['state']).resolve(); panel=Path(a['data']).parent
    if (pwd.getpwuid(os.getuid()).pw_name!=a['user'] or Path.cwd().resolve()!=root
        or Path(os.environ['PI_TG_STATE']).resolve()!=root or Path(os.environ['PI_TG_PANEL']).resolve()!=panel.resolve()
        or Path(os.environ['HOME']).resolve()!=(root/'home').resolve()):
        raise ValueError('Service identity or account paths do not match registry')
    ident=json.loads((credential_dir/'account').read_bytes())['account_id']
    if type(ident) is not int or ident<=0: raise ValueError('Missing enrolled identity')
    return a,ident


async def verify_session(client, expected):
    if not await client.is_user_authorized(): raise ValueError('Unenrolled Telegram session')
    me=await client.get_me()
    if not me or me.bot or me.id!=expected: raise ValueError('Telegram identity mismatch')
    return me

