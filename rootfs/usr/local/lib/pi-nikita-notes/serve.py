"""Socket-activated, fixed-scope authoring service for the two original Pi service UIDs."""
import base64
import json
import os
import pwd
import re
import socket
import stat
import struct
import subprocess
from pathlib import Path
from publisher import CONFIG, PREFIX, STATE, Diary, NotesError, need, target, target_id

HERE = Path(__file__).resolve().parent
TG = Path('/srv/pi-workspaces/nikita/rootfs/opt/projects/tg-agent')

def trusted_file(path, private=False):
    info = path.lstat()
    return stat.S_ISREG(info.st_mode) and info.st_uid==0 and not info.st_mode & (0o077 if private else 0o022)

def read_consents():
    path = CONFIG/'consents.json'
    if not path.exists():
        return {}
    need(trusted_file(path, private=True) and path.stat().st_size<=128000, 'Consent ledger is unavailable.')
    grants = json.loads(path.read_bytes())
    need(type(grants) is dict and all(type(v) is str and 0<len(v.encode())<=4000 for v in grants.values()), 'Invalid consent ledger.')
    return grants

class RelayPublisher:
    def __init__(self, prefix=PREFIX, binding=None):
        self.prefix, self.binding = prefix, binding

    def publish(self, slug, files):
        # Ordinary Pi workers cannot reach the local root-only publisher socket.
        with socket.socket(socket.AF_UNIX) as relay:
            relay.settimeout(115)
            try:
                relay.connect(str(STATE/'publisher.sock'))
            except OSError:
                raise NotesError('The trusted Git publisher is offline. The draft stays private.') from None
            request = {'slug':slug,'target':self.binding,'files':{p:base64.b64encode(b).decode() for p,b in files.items()}}
            relay.sendall(json.dumps(request).encode()+b'\n')
            reply = json.loads(relay.makefile('rb').readline(2048))
        need(type(reply) is dict and type(reply.get('changed')) is bool
             and re.fullmatch('[a-f0-9]{40}', str(reply.get('commit',''))),
             'Publication was not verified. Check the branch; no automatic retry.')
        return reply['commit'], reply['changed']

def make_media(action, prompt):
    p = subprocess.run([str(TG/'venv/bin/python'),'-IB',str(HERE/'media.py'),action], input=prompt.encode(),
                       capture_output=True, timeout=278, user='pi-nikita',group='pi-nikita',extra_groups=[],
                       env={'PATH':'/usr/local/bin:/usr/bin:/bin','LANG':'C.UTF-8','HOME':str(TG/'home')})
    need(p.returncode!=11, 'The existing image quota guard blocked this illustration. Do not retry to bypass it.')
    need(p.returncode==0, 'Existing media worker failed; nothing was attached.')
    return p.stdout

def main():
    os.umask(0o077)
    with socket.socket(fileno=os.dup(0)) as conn:
        uid = struct.unpack('3i',conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]
        if uid not in {pwd.getpwnam(name).pw_uid for name in ('pi-nikita','pi-browser')}:
            return
        conn.settimeout(8)
        try:
            raw = conn.makefile('rb').readline(384001)
            need(raw.endswith(b'\n') and len(raw)<=384000, 'Invalid diary request.')
            request = json.loads(raw)
            if type(request) is dict and request.get('action')=='publish':
                path = Path('/etc/nikita-notes-publisher/target.json')
                need(path.exists() and trusted_file(path, private=True) and path.stat().st_size<=4096,
                     'The local Git publisher is not configured. The draft stays private.')
                repository, branch, prefix = target(path)
                relay = RelayPublisher(prefix, target_id(repository,branch,prefix))
                diary = Diary(STATE, relay, make_media, read_consents, repository=repository)
            else:
                diary = Diary(STATE, RelayPublisher(), make_media, read_consents)
            result = diary.execute(request)
        except NotesError as exc:
            result = {'error':str(exc)}
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            print('Diary failure '+type(exc).__name__,file=__import__('sys').stderr)
            result = {'error':'Diary operation failed. No automatic retry.'}
        try:
            conn.sendall(json.dumps(result,ensure_ascii=False).encode()+b'\n')
        except OSError:
            pass

if __name__=='__main__':
    main()
