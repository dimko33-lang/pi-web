"""Disposable site and trusted browser in one isolated network namespace."""
import base64
import hashlib
import json
from pathlib import Path
import os
import runpy
import secrets
import shutil
import stat
import subprocess
import tempfile
import time
from urllib.parse import urlsplit

# Linux counts Chromium threads as tasks in the container's pids cgroup.
BROWSER_TASKS = 256
DRIVER = '/usr/local/lib/pi-curvelab/preview.mjs'


def preview_input(params):
    if type(params) is not dict or set(params) - {'target', 'path', 'width', 'height', 'steps'} or params.get('target') != 'curvelab':
        raise ValueError('Invalid CurveLab preview request')
    path, width, height, steps = (params.get(k, default) for k, default in
        [('path', '/'), ('width', 1100), ('height', 770), ('steps', [])])
    if (type(path) is not str or not path.startswith('/') or path.startswith('//') or '\\' in path
            or len(path) > 240 or any(ord(c) < 32 for c in path) or urlsplit(path).netloc):
        raise ValueError('Use a relative preview path starting with one slash')
    if type(width) is not int or type(height) is not int or not (320 <= width <= 1440 and 240 <= height <= 1050):
        raise ValueError('Invalid preview viewport')
    if type(steps) is not list or len(steps) > 6:
        raise ValueError('At most six preview interactions per capture')
    for step in steps:
        if type(step) is not dict:
            raise ValueError('Invalid preview interaction')
        op = next((k for k in ('click', 'fill', 'waitFor') if k in step), None)
        if (op is None or set(step) != ({op, 'text'} if op == 'fill' else {op})
                or type(step[op]) is not str or not 1 <= len(step[op]) <= 240
                or (op == 'fill' and (type(step['text']) is not str or len(step['text']) > 1000))):
            raise ValueError('Invalid preview interaction')
    return {'path':path, 'width':width, 'height':height, 'steps':steps}


def _capture(spec, site, browser, docker, image, common, diagnostic):
    published = 'session' in spec
    result = subprocess.run([docker, 'run', '-i', '--name', browser, '--network=container:'+site, *common,
        f'--pids-limit={BROWSER_TASKS}', '--log-driver=none',
        '--mount', f'type=bind,src={DRIVER},dst=/capture/preview.mjs,readonly',
        image, 'timeout', '-k', '2s', '70s', 'node', '/capture/preview.mjs'],
        input=json.dumps(spec).encode(), capture_output=True, timeout=65)
    if result.returncode:
        if published:
            raise ValueError('Published CurveLab screenshot failed')
        if b'pthread_create: Resource temporarily unavailable' in result.stderr:
            raise ValueError(f'CurveLab Chromium could not create a thread (browser task limit {BROWSER_TASKS}).')
        raise ValueError('CurveLab screenshot failed: '+diagnostic(result.stderr))
    data = result.stdout
    if not (4 <= len(data) <= 720000 and data.startswith(b'\xff\xd8\xff') and data.endswith(b'\xff\xd9')):
        raise ValueError('Preview did not return a bounded JPEG')
    return {'id':hashlib.sha256(data).hexdigest(), 'data':base64.b64encode(data).decode(),
        'mimeType':'image/jpeg', 'capturedAt':int(time.time() * 1000), 'source':'curvelab-preview',
        'target':'published' if published else 'curvelab', 'width':spec['width'], 'height':spec['height']}


def preview(params, root, name, docker, image, diagnostic=lambda _: 'unavailable'):
    common = ['--pull=never', '--rm', '--cap-drop=ALL', '--security-opt=no-new-privileges', '--read-only',
        '--user=1000:1000', '--memory=480m', '--cpus=1',
        '--tmpfs=/tmp:rw,nosuid,nodev,size=64m', '-e', 'HOME=/tmp']
    if isinstance(params, dict) and params.get('target') == 'published':
        if set(params) - {'target', 'width', 'height'}:
            raise ValueError('Only a fixed published screenshot is available')
        spec = preview_input({**params, 'target':'curvelab'})
        release = runpy.run_path('/usr/local/lib/curvelab-release.py')
        slot = release['current_slot']()
        if slot not in ('a','b','c'):
            raise ValueError('No active container release')
        spec['session'] = release['health'](slot, 200, for_preview=True)
        # Never mount the live project or stop its container. Only the trusted driver gets stdin.
        try:
            return _capture(spec, release['names'](slot)[0], name+'-browser', docker, image, common, diagnostic)
        except subprocess.TimeoutExpired:
            raise ValueError('Published screenshot timed out') from None
    spec = preview_input(params)
    spec['password'] = secrets.token_hex(24)
    work = Path(root) / 'work'
    if work.is_symlink() or not (work / 'package.json').is_file():
        raise ValueError('CurveLab working copy has no package.json')
    # The disposable snapshot shares a bounded volume with the worktree. Leave space
    # for edits even if the runner has to copy a large dependency tree or sparse files.
    budget = min(384 * 1024**2, shutil.disk_usage(root).free - 128 * 1024**2)
    files = 0
    for folder, dirs, names in os.walk(work, followlinks=False):
        if Path(folder) == work:
            dirs[:] = [d for d in dirs if d not in ('.git', 'data', 'live-data', '.snapshots')]
        for entry in [*dirs, *names]:
            info = (Path(folder) / entry).lstat()
            files += 1
            budget -= 4096 + (info.st_size if stat.S_ISREG(info.st_mode) else 0)
            if budget < 0 or files > 60000:
                raise ValueError('CurveLab working copy exceeds the disposable preview budget')
    site, browser = name + '-site', name + '-browser'
    with tempfile.TemporaryDirectory(prefix='.preview-', dir=root) as directory:
        try:
            subprocess.run(['/usr/bin/rsync', '-rlpog', '--chown=1000:1000', '--safe-links', '--no-specials', '--no-devices',
                '--exclude=.git', '--exclude=/data', '--exclude=/live-data', '--exclude=/.snapshots',
                '--exclude=.env*', '--exclude=*.session*',
                '--', str(work)+'/', directory+'/'], check=True, timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            raise ValueError('Could not create a disposable CurveLab snapshot') from error
        # A clean worktree can use the runner image's pinned editor dependencies.
        # The link is in the disposable snapshot, never the editable worktree.
        modules = Path(directory) / 'node_modules'
        if not modules.exists() and not modules.is_symlink():
            modules.symlink_to('/opt/editor-runtime/node_modules', target_is_directory=True)
        # Only the test instance can write these scratch mounts, never live data or the worktree.
        for entry in ('data', '.snapshots'):
            (Path(directory) / entry).mkdir()
        Path(directory).chmod(0o755)
        try:
            subprocess.run([docker, 'run', '-d', '--name', site, '--network=none', *common, '--pids-limit=128',
                '--log-driver=json-file', '--log-opt=max-size=1m', '--log-opt=max-file=1',
                '--mount', f'type=bind,src={directory},dst=/project,readonly',
                '--tmpfs=/project/data:rw,nosuid,nodev,uid=1000,gid=1000,mode=0700,size=16m',
                '--tmpfs=/project/.snapshots:rw,nosuid,nodev,uid=1000,gid=1000,mode=0700,size=16m',
                '-w', '/project', '-e', 'PORT=5080', '-e', 'EDITOR_BASE_PATH=/',
                '-e', 'EDITOR_PASSWORD', '-e', 'EDITOR_PUBLIC_VIEW=0', image, 'timeout', '-k', '2s', '120s', 'npm', 'start'],
                env={**os.environ,'EDITOR_PASSWORD':spec['password']},
                check=True, timeout=15, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            return _capture(spec, site, browser, docker, image, common, diagnostic)
        except subprocess.CalledProcessError as error:
            raise ValueError('Could not start CurveLab preview. Probe http://127.0.0.1:5080/ (HTTP not reached); stderr: '+diagnostic(error.stderr)) from None
        except subprocess.TimeoutExpired as error:
            raise ValueError('Isolated CurveLab preview timed out') from error
        finally:
            try:
                subprocess.run([docker, 'rm', '-f', browser, site], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12)
            except subprocess.TimeoutExpired:
                pass  # The containers also have their own process lifetimes.
