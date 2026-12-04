"""One fixed host maintenance operation per confirmed project plan. No command interpreter."""
import json
import os
import pwd
import re
import shutil
import socket
import stat
import struct
import subprocess
from pathlib import Path

BRIDGE = '/srv/pi-workspaces/nikita/rootfs/opt/projects/tg-agent/agent-bridge.sock'
GATES = Path('/run/nikita-owner-json')
VOLUMES = {
    'piwep': ('/srv/nikita-projects/nikita', r'srv-nikita\x2dprojects-nikita.mount'),
    'curvelab': ('/srv/nikita-projects/curvelab', r'srv-nikita\x2dprojects-curvelab.mount'),
}


def verified_worker(sock):
    pid, uid, _ = struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    # A replacement socket under the Telegram service account is not the trusted transport.
    main = subprocess.check_output(['/usr/bin/systemctl','show','tg-agent.service','-p','MainPID','--value'], timeout=3)
    return pid > 1 and uid == pwd.getpwnam('pi-nikita').pw_uid and str(pid).encode() == main.strip()


def claim(token, *, action='claim_project_storage', limit=512):
    if not isinstance(token, str) or not re.fullmatch('[0-9a-f]{64}', token):
        raise ValueError('Invalid approval ticket')
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(3)
        sock.connect(BRIDGE)
        if not verified_worker(sock):
            raise ValueError('Trusted Telegram transport unavailable')
        sock.sendall(json.dumps({action:token}).encode() + b'\n')
        with sock.makefile('rb') as stream:
            line = stream.readline(limit)
            if not line.endswith(b'\n'):
                raise ValueError('Invalid approval response')
            return json.loads(line)


def check_gate(plan):
    if not isinstance(plan, dict) or set(plan) != {'profile','peer','epoch','storage'}:
        raise ValueError('No confirmed owner task')
    profile, peer, nonce = plan['profile'], plan['peer'], plan['epoch']
    if (profile not in VOLUMES or type(peer) is not int or not -2**53 < peer < 0
            or not isinstance(nonce, str) or not re.fullmatch('[a-f0-9]{32}', nonce)
            or plan['storage'] not in ('inspect', 'ensure')):
        raise ValueError('Unsupported project operation')
    panel = pwd.getpwnam('pi-browser').pw_uid
    d = GATES.lstat()
    if d.st_uid != panel or not stat.S_ISDIR(d.st_mode) or d.st_mode & 0o022:
        raise ValueError('Unsafe gate directory')
    fd = os.open(GATES / f'task-gate.{profile}.{peer}', os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDONLY)
    with os.fdopen(fd, 'rb') as gate:
        st = os.fstat(fd)
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != panel or st.st_mode & 0o022
                or gate.read(33) != nonce.encode('ascii')):
            raise ValueError('Project gate is closed or has changed')


def run(token):
    plan = claim(token)
    check_gate(plan)
    root, unit = VOLUMES[plan['profile']]
    if plan['storage'] == 'ensure' and not os.path.ismount(root):
        check_gate(plan)
        subprocess.run(['/usr/bin/systemctl','start',unit], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=30)
    mounted = os.path.ismount(root)
    if not mounted and plan['storage'] == 'ensure':
        raise ValueError('Configured project volume did not become available')
    return {'mounted':mounted, 'freeBytes':shutil.disk_usage(root).free if mounted else None}
