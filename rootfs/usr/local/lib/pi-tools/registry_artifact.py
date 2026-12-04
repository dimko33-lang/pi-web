"""Existing registry fetch job; verified artifact only, no project, profile or Telegram mounts."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import tempfile

LIMIT = 24 * 1024 * 1024
VERSION = r'[0-9][0-9A-Za-z.!+_-]{0,63}'
NPM_NAME = r'(?:@[a-z0-9][a-z0-9._-]{0,63}/)?[a-z0-9][a-z0-9._-]{0,100}'
# Keep both package managers out of the worktree during resolution. No source distributions or lifecycle scripts.
FETCH = '''set -eu
node /relay.cjs &
sleep .15
cd /tmp
if [ "$1" = pypi ]; then
    python3 -m venv /tmp/venv
    /tmp/venv/bin/python -Im pip --isolated --disable-pip-version-check download --index-url https://pypi.org/simple --no-cache-dir --only-binary=:all: --no-deps --dest /out "$2==$3"
else
    npm pack --registry=https://registry.npmjs.org --ignore-scripts --no-audit --no-fund --cache=/tmp/cache --pack-destination=/out "$2@$3"
fi'''


def spec(command):
    parts = command.split(' ')
    if len(parts) not in (4, 5) or parts[0] != '@deps':
        raise ValueError('Use @deps pypi|npm name exact-version [sha256]')
    _, kind, name, version, *pin = parts
    valid = ((kind == 'pypi' and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,100}', name) and re.fullmatch(VERSION, version))
             or (kind == 'npm' and re.fullmatch(NPM_NAME, name) and re.fullmatch(r'(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?', version)))
    if not valid or len(version) > 64 or pin and not re.fullmatch('[0-9a-f]{64}', pin[0]):
        raise ValueError('Use a registry package, exact version and optional lowercase SHA-256')
    return kind, name, version, pin[0] if pin else None


def job(docker, image, args, stage):
    name = 'nikita-dep-' + secrets.token_hex(8)
    fixed = [docker, 'run', '--name',name,'--pull=never','--network=none','--cap-drop=ALL','--security-opt=no-new-privileges',
             '--read-only','--user=1000:1000','--pids-limit=96','--memory=320m','--cpus=1','--log-driver=none',
             '--ulimit',f'fsize={LIMIT}:{LIMIT}','--tmpfs','/tmp:rw,nosuid,nodev,size=96m','-e','HOME=/tmp','-w','/tmp']
    flags, entry = args
    try:
        proc = subprocess.run([*fixed,*flags,image,*entry],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=105)
        if proc.returncode:
            raise ValueError(f'Dependency {stage} failed (exit {proc.returncode}); no install was run')
    except subprocess.TimeoutExpired:
        raise ValueError(f'Dependency {stage} timed out') from None
    finally:
        subprocess.run([docker,'rm','-f',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)


@contextmanager
def downloaded(command, docker, image):
    kind, package, version, expected = spec(command)
    with tempfile.TemporaryDirectory(prefix='nikita-dep-',dir='/run') as stage:
        out = Path(stage) / 'out'; out.mkdir(mode=0o755); os.chown(out,1000,1000)
        job(docker,image,(['-v',f'{out}:/out:rw','-v','/run/curvelab-deps.sock:/run/deps.sock:ro',
                           '-v','/usr/local/lib/curvelab-relay.cjs:/relay.cjs:ro',
                           '-e','HTTPS_PROXY=http://127.0.0.1:18880','-e','HTTP_PROXY=http://127.0.0.1:18880',
                           '-e','NO_PROXY=localhost,127.0.0.1'],['sh','-c',FETCH,'fetch',kind,package,version]),'fetch')
        entries=list(out.iterdir())
        if len(entries)!=1: raise ValueError('Expected a single distribution artifact')
        artifact=entries[0]; meta=artifact.lstat()
        if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink!=1 or not 0<meta.st_size<=LIMIT or
                not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.+!-]{0,210}',artifact.name) or
                not artifact.name.endswith('.whl' if kind=='pypi' else '.tgz')):
            raise ValueError('Unexpected package artifact')
        digest=hashlib.sha256(artifact.read_bytes()).hexdigest()
        if expected and digest!=expected: raise ValueError('Package SHA-256 mismatch; nothing copied')
        yield artifact,digest
