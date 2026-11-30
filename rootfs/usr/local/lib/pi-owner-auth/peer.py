"""systemd passes one accepted local socket on stdin/stdout."""
import os, pwd, socket, struct

OPS = {b'catalog\n': 'catalog', b'openai\n': 'openai', b'deepseek\n': 'deepseek'}
BASE = '/usr/local/lib/pi-owner-auth'
NODE = '/opt/node22/bin/node'
STORE = '/mnt'  # Private namespace bind of the terminal agent directory.

def main():
    conn = socket.fromfd(0, socket.AF_UNIX, socket.SOCK_STREAM)
    _, uid, _ = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    # Local service identities only. A socket permission alone is not a grant.
    if pwd.getpwuid(uid).pw_name not in ('pi-browser', 'pi-nikita', 'pi-tg-dim'):
        return
    conn.settimeout(2)
    allowed = OPS.copy()
    if pwd.getpwuid(uid).pw_name == 'pi-nikita':
        allowed.update({b'openrouter\n':'openrouter', b'moonshotai\n':'moonshotai'})
    op = allowed.get(conn.makefile('rb').readline(16))
    if not op:
        return
    conn.close()
    # No caller-controlled argv, runtime, config, proxy, preload, PATH or cwd.
    os.chdir('/')
    os.execve(NODE, [NODE, '--permission', '--allow-fs-read=/opt/pi-web-runtime',
        '--allow-fs-read='+BASE, '--allow-fs-read='+STORE, '--allow-fs-write='+STORE+'/auth.json',
        '--allow-fs-write='+STORE+'/auth.json.lock', BASE+'/resolve.mjs', op],
        {'HOME':'/nonexistent','PI_OFFLINE':'1','PATH':'/usr/bin:/bin','NO_COLOR':'1'})

if __name__ == '__main__':
    try: main()
    except Exception: pass  # Never relay arbitrary exception text to a client or journal.
