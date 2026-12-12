#!/usr/bin/env python3
"""Verify or restore a trusted private Backup on a clean compatible Ubuntu host."""
import argparse
import grp
import hashlib
import json
import os
import platform
import pwd
import re
import shutil
import sqlite3
import stat
import subprocess
import tempfile
from pathlib import Path

from inventory import dist_inventory, need, relative


def run(*argv, **kw):
    return subprocess.run(argv, check=True, **kw)


def digest(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def verify(base, numeric_owners=False):
    m = json.loads((base / 'MANIFEST.json').read_text())
    need(m['format'] == 1, 'unsupported archive manifest')
    root = base / 'rootfs'
    expected = {relative(x['path']): x for x in m['files']}
    found = {p.relative_to(root).as_posix() for p in root.rglob('*')}
    need(set(expected) == found, 'rootfs file set differs from manifest')
    for name, row in expected.items():
        p = root / name
        s = p.lstat()
        need(stat.S_IMODE(s.st_mode) == row['mode'], 'file mode differs: ' + name)
        if numeric_owners:
            need((s.st_uid, s.st_gid) == (row['uid'], row['gid']), 'numeric owner differs: ' + name)
        if row['type'] == 'symlink':
            good = stat.S_ISLNK(s.st_mode) and os.readlink(p) == row['target']
        elif row['type'] == 'directory':
            good = stat.S_ISDIR(s.st_mode)
        elif row['type'] == 'hardlink':
            target = root / relative(row['target'])
            good = stat.S_ISREG(s.st_mode) and s.st_size == row['bytes'] and os.path.samefile(p, target)
        else:
            good = row['type'] == 'file' and stat.S_ISREG(s.st_mode) and s.st_size == row['bytes'] and digest(p) == row['sha256']
        need(good, 'manifest verification failed: ' + name)
    for name, row in m['assets'].items():
        p = base / relative(name)
        need(p.is_file() and not p.is_symlink() and p.stat().st_size == row['bytes']
             and stat.S_IMODE(p.stat().st_mode) == row['mode']
             and (row.get('sensitive') is True or digest(p) == row['sha256']), 'portable asset verification failed: ' + name)
    credentials = json.loads((base / 'CREDENTIALS.json').read_text())
    listed = {row['material'] for row in credentials}
    need(len(listed) == len(credentials) and listed == {p for p, r in m['assets'].items() if r.get('sensitive') is True},
         'portable credentials differ from archive manifest')
    for name in m['sqlite_snapshots']:
        p = root / relative(name)
        with sqlite3.connect(p.as_uri() + '?mode=ro&immutable=1', uri=True) as db:
            need(db.execute('PRAGMA quick_check').fetchall() == [('ok',)], 'invalid SQLite snapshot: ' + name)
    print(f'Verified {len(expected)} paths, {len(m["sqlite_snapshots"])} SQLite snapshots, {len(m["assets"])} portable assets.')
    return m


def check_os(recovery):
    local = platform.freedesktop_os_release()
    need(os.geteuid() == 0, 'restore must run as root on the clean target')
    for k in ('ID', 'VERSION_ID'):
        need(local.get(k) == recovery['os'].get(k), 'target distribution differs: ' + k)
    need(platform.machine() == recovery['architecture'], 'target architecture differs')


def install_os(rt, compatible):
    # apt may start new services; none of the project units/data is installed yet.
    run('apt-get', 'update')
    packages = rt['apt_roots'] if compatible else [f'{p}={v}' for p, v in rt['apt_versions'].items()]
    need(packages, 'no system package recipe in archive')
    run('apt-get', 'install', '-y', '--no-install-recommends', *packages,
        env={**os.environ, 'DEBIAN_FRONTEND': 'noninteractive'})


def groups_users(recovery):
    uidmap, gidmap = {}, {}
    for group in recovery['groups']:
        name, old = group['name'], group['gid']
        try:
            found = grp.getgrnam(name)
        except KeyError:
            try:
                grp.getgrgid(old)
            except KeyError:
                run('groupadd', '-g', str(old), name)
            else:
                run('groupadd', '--system', name)
            found = grp.getgrnam(name)
        gidmap[old] = found.gr_gid
    for a in recovery['accounts']:
        user, old = a['name'], a['uid']
        try:
            found = pwd.getpwnam(user)
        except KeyError:
            primary = gidmap.get(a['gid'], a['gid'])
            if old == 1000:
                # CurveLab containers use a fixed host UID; a provisioned initial target user may own it.
                try:
                    pwd.getpwuid(1000)
                except KeyError:
                    run('useradd', '-u', '1000', '-g', str(primary), '-M', '-d', a['home'], '-s', a['shell'], user)
                else:
                    uidmap[old] = 1000
                    continue
            else:
                try:
                    pwd.getpwuid(old)
                    uid_arg = ['--system']
                except KeyError:
                    uid_arg = ['-u', str(old)]
                run('useradd', *uid_arg, '-g', str(primary), '-M', '-d', a['home'], '-s', a['shell'], user)
            found = pwd.getpwnam(user)
        need(old != 1000 or found.pw_uid == old, 'CurveLab requires UID 1000')
        uidmap[old] = found.pw_uid
        extra = sorted({g['name'] for g in a['groups'] if g['gid'] != a['gid']})
        if extra and found.pw_uid != 0:
            run('usermod', '-a', '-G', ','.join(extra), user)
        if a['home'].startswith('/home/') and not Path(a['home']).exists():
            Path(a['home']).mkdir(mode=0o700, parents=True)
            os.chown(a['home'], found.pw_uid, found.pw_gid)
    return uidmap, gidmap


def mount_fresh(rt, manifest):
    for vol in rt['volume_recipes']:
        image = Path('/') / relative(vol['image'])
        mount = Path('/') / relative(vol['mount'])
        need(not os.path.lexists(image) and not os.path.ismount(mount), 'volume already exists; refusing to format: ' + str(mount))
        mount.mkdir(parents=True, exist_ok=True)
        need(not list(mount.iterdir()), 'refusing to obscure a populated mount point')
        image.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        used = sum(e.get('bytes', 0) for e in manifest['files'] if e['path'].startswith(vol['mount'] + '/'))
        with image.open('xb') as f:
            os.fchmod(f.fileno(), 0o600)
            f.truncate(max(vol['min_bytes'], 2 * used + 512 * 1024 * 1024))
        run('mkfs.ext4', '-q', str(image))
        run('mount', '-o', 'loop,nosuid,nodev', str(image), str(mount))


def systemd_credentials(base, target_root=Path('/')):
    for row in json.loads((base / 'CREDENTIALS.json').read_text()):
        path = target_root / relative(row['systemd_path'])
        material = base / relative(row['material'])
        need(path.is_file() and not path.is_symlink(), 'credential source missing: ' + str(path))
        need(material.is_file() and not material.is_symlink() and stat.S_IMODE(material.stat().st_mode) == 0o600,
             'portable credential missing or has unsafe permissions')
        need(re.fullmatch(r'[A-Za-z0-9_.-]+', row['id']), 'invalid credential identifier')
        metadata = path.stat()
        with tempfile.TemporaryDirectory(dir=path.parent, prefix='.restore-credential-') as name:
            target = Path(name) / 'new'
            with material.open('rb') as stream:
                run('systemd-creds', 'encrypt', '--with-key=host', '--name=' + row['id'], '-', str(target),
                    stdin=stream, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            os.chown(target, metadata.st_uid, metadata.st_gid)
            os.chmod(target, stat.S_IMODE(metadata.st_mode) & 0o600)
            os.replace(target, path)


def download(url, target):
    run('curl', '--fail', '--location', '--proto', '=https', '--proto-redir', '=https', '--output', str(target), url)


def install_node(node, architecture):
    ver = node['version']
    need(re.fullmatch(r'v\d+\.\d+\.\d+', ver), 'invalid Node release')
    cpu = {'x86_64': 'x64', 'aarch64': 'arm64'}[architecture]
    archive = f'node-{ver}-linux-{cpu}.tar.xz'
    prefix = Path('/') / relative(node['prefix'])
    actual = Path('/') / relative(node['binary'])
    url = f'https://nodejs.org/dist/{ver}/'
    need(not prefix.exists(), 'Node prefix exists; refusing to overwrite it')
    with tempfile.TemporaryDirectory() as name:
        temp = Path(name)
        download(url + 'SHASUMS256.txt', temp / 'sums')
        download(url + archive, temp / archive)
        match = [line.split()[0] for line in (temp / 'sums').read_text().splitlines() if line.split()[-1:] == [archive]]
        need(len(match) == 1 and match[0] == digest(temp / archive), 'Node release digest differs')
        run('tar', '-xJf', str(temp / archive), '-C', str(temp))
        dist = temp / archive.removesuffix('.tar.xz')
        need(digest(dist / 'bin/node') == node['sha256'], 'download does not contain the original Node binary')
        shutil.copytree(dist, prefix, symlinks=True)
        need(os.access(actual, os.X_OK), 'Node binary not installed')


def python_recipes(rt):
    for row in rt['python']:
        env = Path('/') / relative(row['target'])
        py = env / 'bin/python'
        if row['method'] == 'recipe':
            need(not os.path.lexists(env), 'Python runtime target already exists: ' + str(env))
            run('bash', '/' + relative(row['externalRecipe']), umask=0o022)
        elif row['method'] == 'pinned-inventory':
            need(not os.path.lexists(env), 'Python runtime target already exists: ' + str(env))
            exe = '/usr/bin/python' + '.'.join(row['python'].split('.')[:2])
            run(exe, '-m', 'venv', str(env), umask=0o022)
            with tempfile.NamedTemporaryFile(mode='w') as pins:
                pins.write(''.join(f'{k}=={v}\n' for k, v in row['packages'].items()))
                pins.flush()
                run(str(py), '-Im', 'pip', 'install', '--no-deps', '-r', pins.name, umask=0o022)
        else:
            need(row['method'] == 'preserved' and py.is_file(), 'preserved Python environment missing')
        run(str(py), '-Im', 'pip', 'check')
        actual, _ = dist_inventory(env)
        need(actual == row['packages'], 'resolved Python package versions differ: ' + row['target'])


def node_recipes(rt):
    env = {**os.environ, 'PATH': '/' + rt['node']['prefix'] + '/bin:' + os.environ['PATH']}
    for path in rt['npm_ci']:
        d = Path('/') / relative(path)
        need(not os.path.lexists(d / 'node_modules'), 'npm tree already exists: ' + str(d))
        run('npm', 'ci', '--no-audit', '--no-fund', cwd=d, env=env, umask=0o022)
    for b in rt['browser_recipes']:
        d = Path('/') / relative(b['app'])
        target = Path('/') / relative(b['target'])
        browser_env = {**env, 'PLAYWRIGHT_BROWSERS_PATH': str(target)}
        registry = json.loads((d / 'node_modules/playwright-core/browsers.json').read_text())
        revision = next(x['revision'] for x in registry['browsers'] if x['name'] == 'chromium')
        need(revision == b['chromium_revision'], 'browser revision differs from saved runtime')
        run('node', 'node_modules/playwright-core/cli.js', 'install', '--with-deps', 'chromium', cwd=d,
            env=browser_env, umask=0o022)
        executable = subprocess.check_output(['node', '-p', 'require("playwright-core").chromium.executablePath()'],
                                              cwd=d, env=browser_env, text=True).strip()
        need(Path(executable).is_file() and Path(executable).is_relative_to(target), 'configured Chromium is missing')


def docker_recipes(base, rt):
    run('systemctl', 'start', 'docker.service')
    for row in rt['docker']:
        if row['method'] == 'save':
            run('docker', 'image', 'load', '--input', str(base / relative(row['asset'])))
            image = subprocess.check_output(['docker', 'image', 'inspect', '--format', '{{.Id}}', row['tag']], text=True).strip()
            need(image == row['image_id'], 'loaded runtime image differs: ' + row['tag'])
        else:
            need(row['method'] == 'recipe', 'unknown Docker recovery mode')
            run('bash', '/' + relative(row['recipe']))


def project_runtime_files():
    for name in ('/var/lib/nikita-home-save', '/var/lib/nikita-science/work', '/var/www/dimko33-acme', '/var/www/instance-site-acme'):
        Path(name).mkdir(mode=0o700 if name == '/var/lib/nikita-home-save' else 0o755, parents=True, exist_ok=True)
    admin = Path('/var/lib/pi-browser-admin')
    admin.mkdir(mode=0o700, parents=True, exist_ok=True)
    (admin / 'state.json').write_text('{"root":false}\n')
    (admin / 'state.json').chmod(0o600)
    run('systemd-tmpfiles', '--create', '/etc/tmpfiles.d/pi-tg-panel-dim.conf')
    run('visudo', '-cf', '/etc/sudoers.d/pi-browser-launch')
    # The test SDK path is outside the deployed venv by design.
    lock = Path('/srv/nikita-projects/nikita/work/requirements.lock')
    need(lock.is_file(), 'Nikita test library lock is missing')
    with tempfile.TemporaryDirectory() as d:
        run('python3', '-m', 'venv', d)
        run(d + '/bin/python', '-Im', 'pip', 'install', '--target', '/srv/nikita-projects/nikita/test-libs',
            '-r', str(lock), umask=0o022)


def restore_curvelab_slot():
    route = Path('/etc/curvelab-route')
    line = (route / 'upstream.conf').read_text().strip()
    if line == 'proxy_pass http://127.0.0.1:5080;':
        return
    current = re.fullmatch(r'proxy_pass http://unix:/etc/curvelab-route/([abc])/http\.sock:;', line)
    need(current, 'saved CurveLab route is not a known persistent slot')
    slot = current[1]
    path = route / slot
    path.mkdir(mode=0o755, exist_ok=True)
    os.chown(path, 1000, 1000)
    need(not os.path.lexists(path / 'http.sock'), 'saved release socket path is already occupied')
    project = '/srv/nikita-projects/curvelab/release-' + slot
    data = '/srv/nikita-projects/curvelab/live-data/data'
    need(Path(project).is_dir() and Path(data).is_dir(), 'missing saved release or shared live data')
    image = 'curvelab-project-runtime:stage'
    site, relay = 'cl-site-' + slot, 'cl-ingress-' + slot
    common = ['--restart', 'unless-stopped', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
              '--read-only', '--user', '1000:1000', '--pids-limit', '128', '--log-opt', 'max-size=2m',
              '--log-opt', 'max-file=2', '--tmpfs', '/tmp:size=64m']
    detached = ['docker', 'run', '-d', '--pull=never']
    offline = (route / ('withdrawn-' + slot)).exists()
    command = ([image, 'node', '-e', "require('node:http').createServer((q,r)=>{r.writeHead(410);r.end('Project offline')}).listen(5080,'127.0.0.1')"] if offline
               else ['--env-file', '/etc/curvelab-editor.env', '-e', 'HOME=/tmp', '-w', '/project', '-v', project + ':/project:ro',
                     '-v', data + ':/project/data', image, 'npm', 'start'])
    created = []
    try:
        run(*detached, '--name', site, '--network', 'none', '--memory', '640m', '--cpus', '1.5', *common, *command)
        created.append(site)
        run(*detached, '--name', relay, '--network', 'container:' + site, '--memory', '128m', '--cpus', '0.5', *common,
            '-v', str(path) + ':/ingress', '-v', '/usr/local/lib/curvelab-http-relay.cjs:/relay.cjs:ro', image, 'node', '/relay.cjs')
        created.append(relay)
        import time
        for _ in range(25):
            r = subprocess.run(['curl', '--max-time', '1', '-s', '--unix-socket', str(path / 'http.sock'),
                                '-o', '/dev/null', '-w', '%{http_code}', 'http://localhost/'], stdout=subprocess.PIPE)
            if r.stdout == (b'410' if offline else b'200'):
                return
            time.sleep(.2)
        raise RuntimeError('restored CurveLab slot did not become ready')
    except BaseException:
        for box in reversed(created):
            subprocess.run(['docker', 'rm', '-f', box], check=False)
        raise


def transfer_rootfs(staged, destination, opts):
    # Copy the top-level entries, not the 0700 staging root's attributes onto /.
    paths = [str(staged) + '/./' + p.name for p in sorted(staged.iterdir())]
    need(paths, 'empty rootfs')
    run('rsync', '-R', *opts, '--', *paths, str(destination).rstrip('/') + '/')


def apply(base, manifest, recovery, rt, compatible):
    check_os(recovery)
    for p in ('/srv/pi-workspaces', '/etc/nikita-home-save', '/etc/systemd/system/pi-nikita.service'):
        need(not os.path.lexists(p), 'existing installation detected: ' + p)
    install_os(rt, compatible)
    uid, gid = groups_users(recovery)
    mount_fresh(rt, manifest)
    opts = ['-aHAX', '--numeric-ids', '--no-devices', '--no-specials']
    for kind, remap in (('user', uid), ('group', gid)):
        if any(a != b for a, b in remap.items()):
            opts.append('--' + kind + 'map=' + ','.join(f'{a}:{b}' for a, b in remap.items() if a != b))
    transfer_rootfs(base / 'rootfs', Path('/'), opts)
    systemd_credentials(base)
    install_node(rt['node'], recovery['architecture'])
    python_recipes(rt)
    node_recipes(rt)
    docker_recipes(base, rt)
    project_runtime_files()
    restore_curvelab_slot()
    run('systemctl', 'daemon-reload')
    print('Runtime restored. Follow RESTORE.md for TLS/DNS, writer fencing and explicit activation. No Telegram or MCP worker was started by restore.py.')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action', choices=['verify', 'apply'])
    ap.add_argument('directory', type=Path)
    ap.add_argument('--compatible-system-packages', action='store_true',
                    help='use supported repository versions if historical apt versions are no longer available')
    args = ap.parse_args()
    base = args.directory.resolve(strict=True)
    os.umask(0o077)
    m = verify(base, numeric_owners=args.action == 'apply')
    if args.action == 'apply':
        recovery = json.loads((base / 'RECOVERY.json').read_text())
        need(recovery['format'] == 3, 'unsupported recovery recipe')
        apply(base, m, recovery, json.loads((base / 'RUNTIME.json').read_text()), args.compatible_system_packages)


if __name__ == '__main__':
    main()
