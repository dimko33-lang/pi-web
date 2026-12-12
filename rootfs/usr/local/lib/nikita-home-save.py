#!/usr/bin/python3 -I
"""Socket-activated, owner-authorized recovery export; no listening web server."""
import datetime
import fcntl
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, '/usr/local/lib/nikita-backup')
from archive import finish_archive, image_assets, load_config, recovery_accounts, sha256, write_bundle
from inventory import Incomplete, need, output, system_units
from legacy_checks import check_anam, check_gacrux, check_heygen, check_public_web
from runtime import package_closure, system_packages


OUT = sys.stdout.buffer
CONFIG = Path('/etc/nikita-home-save')


def validate(root, enabled):
    required = ('var/www/nikita-site/index.html', 'var/lib/nikita-publications/index.json',
                'srv/pi-workspaces/nikita/rootfs/opt/projects/tg-agent/agent_server.py',
                'opt/curvelab-editor/project/curvelab.html', 'etc/curvelab-editor.env',
                'etc/nginx/snippets/nikita-home-save.conf', 'srv/nikita-projects/nikita/work/.git/HEAD',
                r'etc/systemd/system/srv-nikita\x2dprojects-nikita.mount',
                r'etc/systemd/system/var-lib-nikita\x2dscience-work.mount',
                'etc/systemd/system/tg-agent.service.d/30-science.conf', 'opt/nikita-science/image-id')
    for k in required:
        need((root / k).is_file(), 'missing deployed recovery input: ' + k)
    check_public_web(root)
    check_gacrux(root)
    check_anam(root, enabled)
    check_heygen(root, enabled)


def response(status, headers=''):
    OUT.write(f'HTTP/1.1 {status}\r\nCache-Control: no-store\r\nConnection: close\r\n{headers}\r\n'.encode())
    OUT.flush()


def runtime_metadata(temp, now, runtime):
    packages = system_packages()
    details = runtime.describe(packages)
    names = {p for p, version in details.pop('system_packages').items() if version is not None}
    for path in runtime.scope.executables:
        # Include distribution tools used by new project service units.
        info = subprocess.run(['dpkg-query', '-S', '/' + path], text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=10)
        owners = info.stdout.split(': ', 1)[0].split(', ')
        if info.returncode == 0:
            names.update(p for p in owners if p in packages or p + ':amd64' in packages)
    details['apt_roots'] = sorted(names)
    details['apt_versions'] = package_closure(packages, names)
    node = details['node']
    node['version'] = output('/' + node['binary'], '--version').strip()
    node['sha256'] = sha256(Path('/') / node['binary'])
    details['docker'] = image_assets(runtime, temp)
    details.update(created=now.isoformat(), os=platform.freedesktop_os_release(), architecture=platform.machine())
    (temp / 'package-versions.tsv').write_text(''.join(f'{k}\t{v}\n' for k, v in sorted(packages.items())))
    return details


def main():
    if sys.stdin.buffer.readline(4096).split()[:2] != [b'GET', b'/export']:
        response('405 Method Not Allowed')
        return
    for _ in range(80):
        if sys.stdin.buffer.readline(8192) in (b'\r\n', b'\n'):
            break
    else:
        response('400 Bad Request')
        return
    with open('/var/lib/nikita-home-save/lock', 'a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            response('409 Conflict')
            return
        cfg = load_config(CONFIG)
        for volume in cfg['runtime']['volumes']:
            need(os.path.ismount('/' + volume['mount']), 'missing live project mount: ' + volume['mount'])
        now = datetime.datetime.now(datetime.timezone.utc)
        with tempfile.TemporaryDirectory(prefix='nikita-private-save-') as d:
            temp = Path(d)
            write_bundle(Path('/'), cfg, system_units(), temp, validate,
                         lambda runtime: runtime_metadata(temp, now, runtime), recovery_accounts)
            shutil.copyfile(CONFIG / 'RESTORE.md', temp / 'RESTORE.md')
            for name in ('restore.py', 'inventory.py'):
                shutil.copyfile(Path('/usr/local/lib/nikita-backup') / name, temp / name)
            path = finish_archive(temp, 'nikita-home-' + now.strftime('%Y%m%dT%H%M%SZ'))
            response('200 OK', 'Set-Cookie: pi_save_ready=1; Path=/; Max-Age=60; Secure; SameSite=Strict\r\n'
                     'Content-Type: application/gzip\r\nX-Content-Type-Options: nosniff\r\n'
                     f'Content-Disposition: attachment; filename="{path.name}"\r\nContent-Length: {path.stat().st_size}\r\n')
            with path.open('rb') as f:
                shutil.copyfileobj(f, OUT)


if __name__ == '__main__':
    try:
        main()
    except (BrokenPipeError, ConnectionResetError):
        pass
    except Incomplete as e:
        print('Backup blocked:', e, file=sys.stderr)
        response('503 Service Unavailable')
    except Exception as e:
        # No credentials or source command arguments in journal entries.
        print('Backup failed:', type(e).__name__, file=sys.stderr)
        response('503 Service Unavailable')
