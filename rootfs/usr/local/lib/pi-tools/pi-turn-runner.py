"""Launch the existing, admitted Telegram Pi turn with workspace-only mounts."""
from contextlib import ExitStack
import os
from pathlib import Path
import pwd
import re
import select
import socket
import stat
import subprocess
import time

ROOT = Path('/srv/pi-workspaces/nikita/rootfs/opt/projects/tg-agent')
RUNTIME = '/opt/pi-web-runtime'
BOOT = '/usr/local/lib/pi-tools/pi-stdin.mjs'
AUTH = '/usr/local/lib/pi-owner-auth/client.py'
EXTENSION = ROOT / 'agent_tools.ts'
NOTES = Path('/usr/local/lib/pi-nikita-notes/extension.ts')
SKILLS = Path('/srv/nikita-projects/nikita/versions/skills')
ENV_KEYS = {'NIKITA_SOCKET', 'NIKITA_TOKEN', 'NIKITA_ROLE', 'NIKITA_SYSTEM_FILE', 'NIKITA_TOOLS_ENABLED',
            'PI_SCOPED_TOOLS', 'NIKITA_NOTES_AUDIT', 'NIKITA_GROUP_IDEAS', 'NIKITA_SALON_SHOWCASE',
            'NIKITA_PI_SITE', 'NIKITA_ARRI_SITE', 'NIKITA_PUBLIC_SITE', 'PI_TG_INSPECTION'}
PROVIDERS = {'openai', 'deepseek', 'moonshotai', 'openrouter'}


def native_args(plan):
    if not isinstance(plan, dict) or set(plan) != {'pid', 'cwd', 'argv', 'env', 'notes', 'inspect'}:
        raise ValueError('No admitted Pi turn')
    pid, cwd, argv, env = plan['pid'], Path(plan['cwd']), plan['argv'], plan['env']
    if (type(pid) is not int or pid <= 1 or cwd.parent != ROOT / 'workspaces' or not re.fullmatch(r'[0-9]+', cwd.name)
        or not isinstance(argv, list) or argv[:4] != ['--print', '--mode', 'json', '--no-session']
        or not all(isinstance(a, str) and '\x00' not in a for a in argv) or not isinstance(env, dict)
        or set(env) - ENV_KEYS or not all(isinstance(v, str) and '\x00' not in v for v in env.values())
        or env.get('NIKITA_SOCKET') != str(ROOT / 'agent-bridge.sock')
        or not re.fullmatch('[A-Za-z0-9_-]{43}', env.get('NIKITA_TOKEN', ''))
        or type(plan['notes']) is not bool or type(plan['inspect']) is not bool):
        raise ValueError('Invalid scoped Pi invocation')
    model = argv[argv.index('--model') + 1]
    provider = model.partition('/')[0]
    if provider not in PROVIDERS:
        raise ValueError('Unknown installed model provider')
    sources = {Path(env['NIKITA_SOCKET']): stat.S_IFSOCK, EXTENSION: stat.S_IFREG}
    directory = ROOT / 'pi-sessions' / cwd.name
    if 'NIKITA_SYSTEM_FILE' in env:
        sources[Path(env['NIKITA_SYSTEM_FILE'])] = stat.S_IFREG
    for idx, arg in enumerate(argv):
        if arg in ('--system-prompt', '--append-system-prompt') and argv[idx+1].startswith('/'):
            sources[Path(argv[idx+1])] = stat.S_IFREG
        elif arg == '--skill':
            path = Path(argv[idx+1])
            if path.parent.parent != SKILLS or not re.fullmatch('[0-9a-f]{64}', path.parent.name) or path.name != 'SKILL.md':
                raise ValueError('Unexpected native skill mount')
            sources[path.parent] = stat.S_IFDIR
        elif arg.startswith('@/'):
            sources[Path(arg[1:])] = stat.S_IFREG
    for path in sources:
        if ('..' in path.parts or not (path in (ROOT / 'agent-bridge.sock', EXTENSION, ROOT / 'working-rules.md')
                or (path.parent == directory and path.name == f"system-{env['NIKITA_TOKEN']}.txt")
                or (path.parent == cwd / 'uploads') or path.parent == SKILLS
                or (len(path.parts)==4 and path.parts[1]=='tmp' and path.parent.name.startswith('nikita-turn-photo-')))):
            raise ValueError('Unexpected turn input')
    return pid, cwd, argv, env, provider, sources


def pin(stack, base, path, kind):
    """Pin the exact object in the emitting worker's namespace, never a symlink."""
    fd = os.dup(base)
    try:
        for part in path.parts[1:]:
            next_fd = os.open(part, os.O_PATH | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        if stat.S_IFMT(os.fstat(fd).st_mode) != kind:
            raise ValueError('Invalid turn mount type')
    except BaseException:
        os.close(fd)
        raise
    stack.callback(os.close, fd)
    return fd


def read_prompt(fd, control):
    prompt = bytearray()
    while len(prompt) <= 16 * 1024 * 1024:
        ready, _, _ = select.select([fd, control], [], [], 10)
        if control in ready or not ready:
            raise ValueError('Pi request closed before launch')
        chunk = os.read(fd, 65536)
        if not chunk:
            return prompt
        prompt.extend(chunk)
    raise ValueError('Pi input exceeds maximum size')


def extend_runtime():
    # The existing project jobs retain RuntimeMaxSec. Only this admitted Pi job
    # renews its runtime; Telegram's own idle watchdog/cancellation stays in charge.
    address=os.environ.get('NOTIFY_SOCKET')
    if address:
        with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as notify:
            notify.sendto(b'EXTEND_TIMEOUT_USEC=60000000', '\0'+address[1:] if address.startswith('@') else address)


def launch(plan, pipes, control):
    pid, cwd, argv, env, provider, sources = native_args(plan)
    account = pwd.getpwnam('pi-nikita')
    prompt = read_prompt(pipes[0],control)
    with ExitStack() as stack:
        base = os.open(f'/proc/{pid}/root',os.O_PATH | os.O_DIRECTORY)
        stack.callback(os.close,base)
        mounts = ['/usr/bin/bwrap','--die-with-parent','--new-session','--unshare-pid','--unshare-ipc','--unshare-uts',
                  '--ro-bind','/usr','/usr','--symlink','usr/bin','/bin','--symlink','usr/lib','/lib',
                  '--symlink','usr/lib64','/lib64','--perms','0755','--dir','/opt',
                  '--ro-bind',RUNTIME,RUNTIME,'--ro-bind','/opt/node22','/opt/node22',
                  '--dev','/dev','--perms','1777','--tmpfs','/tmp', '--perms','0755','--tmpfs','/usr/local',
                  '--perms','0755','--dir','/usr/local/lib']
        fds=[]; created={Path('/'),Path('/tmp')}
        def mount(path, kind, *, target=None, writable=False):
            fd=pin(stack,base,path,kind)
            destination=Path(target or path)
            for ancestor in reversed(destination.parents):
                if ancestor not in created and not ancestor.is_relative_to(cwd):
                    mounts.extend(['--perms','0755','--dir',str(ancestor)]);created.add(ancestor)
            private_photo = (kind == stat.S_IFREG and len(path.parts) == 4
                             and path.parts[1] == 'tmp' and path.parent.name.startswith('nikita-turn-photo-'))
            if path in (EXTENSION, NOTES) or private_photo:
                # --ro-bind-fd can resolve the worker's pathname in the wrong mount namespace.
                # Copy bytes only from the pinned input, without exposing the worker's /tmp.
                fd=os.open(f'/proc/self/fd/{fd}',os.O_RDONLY|os.O_CLOEXEC)
                stack.callback(os.close,fd)
                mounts.extend(['--perms','0444','--ro-bind-data',str(fd),str(destination)])
            else:
                mounts.extend(['--bind-fd' if writable else '--ro-bind-fd',str(fd),str(destination)])
            fds.append(fd)
        mounts += ['--ro-bind','/usr/local/lib/pi-tools','/usr/local/lib/pi-tools',
                   '--perms','1777','--tmpfs','/agent','--perms','0755','--dir','/etc',
                   '--perms','0755','--dir','/etc/ssl','--ro-bind','/etc/hosts','/etc/hosts',
                   '--ro-bind','/etc/resolv.conf','/etc/resolv.conf','--ro-bind','/etc/ssl/certs','/etc/ssl/certs']
        mount(ROOT/'home/.pi/agent/models.json',stat.S_IFREG,target='/agent/models.json')
        mount(cwd,stat.S_IFDIR,writable=True)
        try: mount(cwd/'site',stat.S_IFDIR)
        except FileNotFoundError: pass
        for path,kind in sources.items():
            mount(path,kind)
        if plan['notes']:
            mount(NOTES,stat.S_IFREG)
            mount(Path('/run/nikita-notes.sock'),stat.S_IFSOCK)
        if plan['inspect']:
            for name,kind in (('armed',stat.S_IFREG),('submit.sock',stat.S_IFSOCK)):
                try: mount(Path('/run/nikita-owner-json')/name,kind)
                except FileNotFoundError: pass
        env={**env,'HOME':'/tmp','PI_CODING_AGENT_DIR':'/agent','PI_SKIP_VERSION_CHECK':'1',
             'PATH':'/opt/node22/bin:/usr/bin:/bin','LANG':'C.UTF-8'}
        mounts += ['--chdir',str(cwd),'--clearenv']
        for key,value in env.items(): mounts += ['--setenv',key,value]
        privileges=['/usr/bin/setpriv','--reuid',str(account.pw_uid),'--regid',str(account.pw_gid),
                    '--clear-groups','--no-new-privs','--bounding-set=-all']
        # The socket that returns raw owner credentials never enters the agent namespace.
        key=subprocess.check_output([*privileges,'/usr/bin/python3','-I',AUTH,provider],
                                    stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30).strip()
        if not key or len(key)>8192 or re.search(rb'[\x00-\x20\x7f]', key):
            raise ValueError('Pi provider authorization unavailable')
        if select.select([control],[],[],0)[0]:
            raise ValueError('Pi caller disconnected')
        extend_runtime()
        renew_at=time.monotonic()+20
        proc=subprocess.Popen([*mounts,'--',*privileges,'/opt/node22/bin/node',BOOT,*argv],stdin=subprocess.PIPE,
                              stdout=pipes[1],stderr=pipes[2],pass_fds=fds)
        try:
            try:
                proc.stdin.write(key+b'\n'); proc.stdin.write(prompt)
            except BrokenPipeError: pass
            finally: proc.stdin.close()
            while proc.poll() is None:
                if time.monotonic()>=renew_at:
                    extend_runtime()
                    renew_at=time.monotonic()+20
                if select.select([control],[],[],0.2)[0]:
                    raise ValueError('Pi caller disconnected')
            return proc.returncode
        finally:
            if proc.poll() is None: proc.kill()
            proc.wait()
