"""systemd passes one accepted local socket on stdin/stdout."""
import json, os, pwd, re, socket, stat, struct

OPS = {b'catalog\n': 'catalog', b'openai\n': 'openai', b'openai-key\n': 'openai-key', b'deepseek\n': 'deepseek'}
BASE = '/usr/local/lib/pi-owner-auth'
NODE = '/opt/node22/bin/node'
STORE = '/mnt'  # Private namespace bind of the terminal agent directory.
PAID_KEY = '/etc/credstore/pi-openai-astra.key'


def paid_key():
    try:
        with os.fdopen(os.open(PAID_KEY, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o077:
                return None
            value = f.read(1024).strip()
        return value.decode('ascii') if re.fullmatch(rb'sk-[A-Za-z0-9_-]{20,500}', value) else None
    except OSError:
        return None


def main():
    conn = socket.fromfd(0, socket.AF_UNIX, socket.SOCK_STREAM)
    _, uid, _ = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    # Local service identities only. A socket permission alone is not a grant.
    user = pwd.getpwuid(uid).pw_name
    if user == 'nikita-image':
        allowed = {b'image-slot\n': 'image-slot'}
    elif user in ('pi-browser', 'pi-nikita', 'pi-tg-dim'):
        allowed = OPS.copy()
        if user == 'pi-nikita':
            allowed.update({b'openrouter\n':'openrouter', b'moonshotai\n':'moonshotai'})
    else:
        return
    conn.settimeout(2)
    op = allowed.get(conn.makefile('rb').readline(16))
    if not op:
        return
    if op == 'openai-key':
        value = paid_key()
        conn.sendall(json.dumps({'value': value} if value else {'error': 'not_connected'}).encode() + b'\n')
        return
    conn.close()
    # Send the catalog just one availability bit, not the paid credential.
    extra = ['paid-ready'] if op == 'catalog' and paid_key() else []
    # No caller-controlled argv, runtime, config, proxy, preload, PATH or cwd.
    os.chdir('/')
    write = ['--allow-fs-write='+STORE+'/auth.json.lock']
    if op != 'image-slot':
        write.append('--allow-fs-write='+STORE+'/auth.json')
    os.execve(NODE, [NODE, '--permission', '--allow-fs-read=/opt/pi-web-runtime',
        '--allow-fs-read='+BASE, '--allow-fs-read='+STORE, *write, BASE+'/resolve.mjs', op, *extra],
        {'HOME':'/nonexistent','PI_OFFLINE':'1','PATH':'/usr/bin:/bin','NO_COLOR':'1'})

if __name__ == '__main__':
    try: main()
    except Exception: pass  # Never relay arbitrary exception text to a client or journal.
