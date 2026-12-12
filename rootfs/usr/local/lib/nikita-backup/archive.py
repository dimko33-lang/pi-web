"""Private staging, SQLite snapshots, and portable Backup artifacts."""
import collections
import hashlib
import json
import os
import pwd
import grp
import re
import shutil
import sqlite3
import stat
import subprocess
import tempfile
import time
from pathlib import Path

from inventory import Incomplete, Scope, below, need, output, relative
from runtime import Runtime


EXCLUDED_PATTERNS = {
    '__pycache__/': 'Python bytecode cache', '*.pyc': 'Python bytecode cache',
    '.DS_Store': 'macOS Finder metadata', '.snapshots/': 'old editor checkpoints',
    '.npm/_cacache/': 'npm download cache', '.pytest_cache/': 'pytest cache',
    'code-backups/': 'older source recovery copies',
}


def load_config(directory):
    cfg = json.loads((directory / 'projects.json').read_text())
    need(cfg.get('format') == 2, 'unsupported private backup configuration')
    sub = directory / 'components.d'
    if sub.exists():
        s = sub.lstat()
        need(stat.S_ISDIR(s.st_mode) and not s.st_mode & 0o022 and s.st_uid == 0, 'untrusted component registry')
    for f in sorted(sub.glob('*.json')):
        s = f.lstat()
        need(stat.S_ISREG(s.st_mode) and not s.st_mode & 0o022 and s.st_uid == 0, 'untrusted component declaration')
        extra = json.loads(f.read_text())
        expect = {'roots', 'units', 'boundaries', 'requiredStateFiles', 'systemPackages', 'python'}
        need(not extra.keys() - expect, 'unknown component declaration field')
        cfg['projects']['component:' + f.stem] = extra.get('roots', [])
        for field, add in (('namedUnits', 'units'), ('pathBoundaries', 'boundaries'), ('requiredStateFiles', 'requiredStateFiles')):
            cfg.setdefault(field, []).extend(extra.get(add, []))
        for field in ('systemPackages', 'python'):
            cfg['runtime'][field].extend(extra.get(field, []))
    return cfg


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def rsync_selected(scope, runtime, stage):
    # Keep both the lexical StateDirectory symlink and the independently selected physical path.
    args = ['rsync', '-aHAXR', '--numeric-ids', '--no-devices', '--no-specials']
    args.extend('--exclude=' + pat for pat in EXCLUDED_PATTERNS)
    args.extend(runtime.rules.values())
    args.extend(['--', *sorted(scope.paths), str(stage) + '/'])
    for _ in range(2):
        subprocess.run(args, cwd=scope.base, check=True, timeout=100, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def snapshot_sqlite(source_root, stage):
    paths = []
    for p in stage.rglob('*'):
        if p.name.endswith(('-wal', '-shm', '-journal')) or not stat.S_ISREG(p.lstat().st_mode):
            continue
        with p.open('rb') as f:
            if f.read(16) == b'SQLite format 3\0':
                paths.append(p)
    entries = []
    seen = {}
    for p in sorted(paths):
        rel = p.relative_to(stage)
        live = source_root / rel
        key = (p.stat().st_dev, p.stat().st_ino)
        sidecars = [Path(str(p) + s) for s in ('-wal', '-shm', '-journal')]
        for f in [p, *sidecars]:
            live_file = source_root / f.relative_to(stage)
            need(not f.is_symlink() and not live_file.is_symlink(), 'unexpected SQLite symlink: ' + str(rel))
        if key in seen:
            p.unlink()
            os.link(seen[key], p)
        else:
            fd, name = tempfile.mkstemp(dir=p.parent)
            os.close(fd)
            snap = Path(name)
            deadline = time.monotonic() + 15
            def bounded(status, remaining, total):
                need(time.monotonic() < deadline, 'busy live SQLite database: ' + str(rel))
            src = dst = None
            try:
                src = sqlite3.connect(live.as_uri() + '?mode=ro', uri=True, timeout=3)
                dst = sqlite3.connect(snap, timeout=3)
                src.backup(dst, pages=128, progress=bounded, sleep=0.05)
                need(dst.execute('PRAGMA journal_mode=DELETE').fetchone() == ('delete',), 'SQLite snapshot left a WAL: ' + str(rel))
                need(dst.execute('PRAGMA quick_check').fetchall() == [('ok',)], 'invalid SQLite backup: ' + str(rel))
            finally:
                for db in (dst, src):
                    if db is not None:
                        db.close()
            info = p.stat()
            os.chown(snap, info.st_uid, info.st_gid)
            shutil.copystat(p, snap, follow_symlinks=False)
            # rsync copied hard links; keep their inode relationships for the rebuilt database.
            os.replace(snap, p)
            seen[key] = p
        for f in sidecars:
            f.unlink(missing_ok=True)
        entries.append(str(rel))
    return entries


def portable_credentials(scope, directory, stage):
    rows = []
    if scope.credentials:
        (directory / 'portable-credentials').mkdir(mode=0o700)
    for i, (path, entry) in enumerate(sorted(scope.credentials.items())):
        name = f'portable-credentials/{i:04d}.credential'
        target = directory / name
        # All staging is private. Values never appear in stderr, argv or metadata.
        with target.open('xb') as stream:
            os.fchmod(stream.fileno(), 0o600)
            r = subprocess.run(['systemd-creds', 'decrypt', '--name=' + entry['id'], str(stage / path), '-'],
                               stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.DEVNULL, timeout=30)
        need(r.returncode == 0 and target.stat().st_size > 0, 'cannot make portable credential for ' + ', '.join(entry['units']))
        rows.append({'systemd_path': path, 'material': name, **entry})
    return rows


def image_assets(runtime, directory):
    images = []
    cfg = runtime.cfg.get('docker', [])
    if any(img['method'] == 'save' for img in cfg):
        (directory / 'runtime-assets').mkdir(mode=0o700)
    for i, img in enumerate(cfg):
        tag = img['tag']
        image_id, digests, size = output('docker', 'image', 'inspect', '--format', '{{.Id}}\n{{json .RepoDigests}}\n{{.Size}}', tag).splitlines()
        row = dict(img, image_id=image_id, repository_digests=json.loads(digests) or [], logical_bytes=int(size))
        need(re.fullmatch(r'sha256:[a-f0-9]{64}', row['image_id']), 'invalid image ID')
        if img['method'] == 'save':
            asset = f'runtime-assets/{i:04d}.docker.tar'
            subprocess.run(['docker', 'image', 'save', '--output', str(directory / asset), tag],
                           check=True, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            need(output('docker', 'image', 'inspect', '--format', '{{.Id}}', tag).strip() == row['image_id'],
                 'runtime image changed during save: ' + tag)
            row.update(asset=asset, saved_bytes=(directory / asset).stat().st_size)
        images.append(row)
    return images


def manifest(stage, scope):
    entries = []
    inodes = {}
    selected = sorted(scope.paths, key=lambda x: (-x.count('/'), x))
    totals = collections.Counter()
    for path in sorted(stage.rglob('*')):
        rel = path.relative_to(stage).as_posix()
        s = path.lstat()
        row = {'path': rel, 'mode': stat.S_IMODE(s.st_mode), 'uid': s.st_uid, 'gid': s.st_gid}
        if stat.S_ISLNK(s.st_mode):
            row.update(type='symlink', target=os.readlink(path))
        elif stat.S_ISDIR(s.st_mode):
            row['type'] = 'directory'
        elif stat.S_ISREG(s.st_mode):
            first = inodes.get((s.st_dev, s.st_ino))
            if first:
                row.update(type='hardlink', target=first, bytes=s.st_size)
            else:
                row.update(type='file', bytes=s.st_size, sha256=sha256(path))
                inodes[(s.st_dev, s.st_ino)] = rel
                owner = next((p for p in selected if below(rel, p)), '?')
                totals[owner] += s.st_size
        else:
            raise Incomplete('unexpected special file in archive staging')
        entries.append(row)
    return entries, totals


def check_selected(stage, scope, runtime):
    for path, roles in scope.paths.items():
        if any(below(path, p) for p in runtime.rules):
            need(all(role.startswith('project Python executable environment for ') for role in roles), 'registered data excluded: ' + path)
            need(any(below(path, row['target']) and row['method'] != 'preserved' for row in runtime.python.values()),
                 'excluded executable has no restore recipe: ' + path)
        else:
            need(os.path.lexists(stage / path), 'selected path lost before archive: ' + path)
    for link, value in scope.links.items():
        saved = stage / link
        need(saved.is_symlink() and os.readlink(saved) == value, 'managed symlink changed during backup: ' + link)
    scope.check_expected(stage)
    runtime.check_recipes(stage)


def recovery_accounts(entries, scope):
    uids = {r['uid'] for r in entries}
    gids = {r['gid'] for r in entries}
    dynamic_names = {d.get('user') or name.rsplit('.', 1)[0] for name, d in scope.units.items() if d.get('dynamic')}
    users = []
    for p in pwd.getpwall():
        if p.pw_name in dynamic_names or not (p.pw_uid in uids or p.pw_name.startswith(('pi-', 'nikita-', 'curvelab'))):
            continue
        groups = os.getgrouplist(p.pw_name, p.pw_gid)
        gids.update(groups)
        users.append({'name': p.pw_name, 'uid': p.pw_uid, 'gid': p.pw_gid, 'home': p.pw_dir,
                      'shell': p.pw_shell, 'groups': [{'name': grp.getgrgid(g).gr_name, 'gid': g} for g in groups]})
    return users, [{'name': g.gr_name, 'gid': g.gr_gid} for g in grp.getgrall() if g.gr_gid in gids and g.gr_name not in dynamic_names]


def write_bundle(base, cfg, units, temp, validate, runtime_metadata, make_accounts):
    scope = Scope(base, cfg)
    scope.register_units(*units)
    runtime = Runtime(scope).plan()
    stage = temp / 'rootfs'
    stage.mkdir(mode=0o700)
    rsync_selected(scope, runtime, stage)
    check_selected(stage, scope, runtime)
    sqlite = snapshot_sqlite(scope.base, stage)
    for path in cfg.get('requiredDatabases', []):
        need(path in sqlite, 'required SQLite database is not portable: ' + path)
    enabled = sorted(x for x, u in scope.units.items() if u['status'] in ('enabled', 'linked'))
    validate(stage, enabled)
    creds = portable_credentials(scope, temp, stage)
    metadata = runtime_metadata(runtime)
    entries, sizes = manifest(stage, scope)
    users, groups = make_accounts(entries, scope)
    assets = {p.relative_to(temp).as_posix(): {'bytes': p.stat().st_size, 'mode': stat.S_IMODE(p.stat().st_mode),
              **({'sha256': sha256(p)} if name == 'runtime-assets' else {'sensitive': True})}
              for name in ('runtime-assets', 'portable-credentials') for p in (temp / name).glob('*')}
    write_json(temp / 'PROJECTS.json', cfg)
    write_json(temp / 'CREDENTIALS.json', creds)
    write_json(temp / 'RECOVERY.json', {'format': 3, 'created': metadata.pop('created'), 'os': metadata.pop('os'),
               'architecture': metadata.pop('architecture'), 'accounts': users, 'groups': groups,
               'enabled': enabled, 'units': scope.units, 'roots': sorted(scope.paths)})
    write_json(temp / 'RUNTIME.json', metadata)
    write_json(temp / 'MANIFEST.json', {'format': 1, 'files': entries, 'assets': assets, 'sqlite_snapshots': sqlite,
               'roots': dict(sorted((p, {'reasons': sorted(r), 'logical_bytes': sizes.get(p, 0)}) for p, r in scope.paths.items())),
               'excluded_patterns': EXCLUDED_PATTERNS, 'excluded_paths': {**runtime.excluded, **scope.omitted},
               'outside_scope': cfg['outsideScope']})
    return scope


def finish_archive(temp, name):
    files = sorted(p.name for p in temp.iterdir())
    result = temp / (name + '.tar.gz')
    subprocess.run(['tar', '--acls', '--xattrs', '--numeric-owner', '-czf', str(result), '-C', str(temp), '--', *files],
                   check=True, timeout=180, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    result.chmod(0o600)
    subprocess.run(['gzip', '-t', str(result)], check=True, timeout=120, stderr=subprocess.DEVNULL)
    return result
