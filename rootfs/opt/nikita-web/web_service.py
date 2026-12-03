"""Private fixed-command web worker, running under a separate unprivileged Unix UID."""
import asyncio
import json
import os
from pathlib import Path
import pwd
import signal
import socket
import struct
import subprocess

# Service-wide capacity; individual agents have a separate monotonic turn budget.
LIMIT = asyncio.Semaphore(2)
WORKER_TIME = 48

async def handle(reader, writer):
    proc = None
    tasks = []
    try:
        peer = writer.get_extra_info('socket').getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        _, uid, _ = struct.unpack('3i', peer)
        browser = uid == pwd.getpwnam('pi-browser').pw_uid
        if not browser and uid != 0 and pwd.getpwuid(uid).pw_name not in ('pi-nikita','pi-tg-dim'):
            raise ValueError('Not authorized')
        request = await asyncio.wait_for(reader.readline(), 5)
        if len(request) > 8192:
            raise ValueError('Web request is too large')
        data = json.loads(request)
        action = data.get('action')
        if action not in ('web_read','web_search','browser') or (browser and action == 'web_search'):
            raise ValueError('Unknown web action')
        await asyncio.wait_for(LIMIT.acquire(), 5)
        try:
            proc = await asyncio.create_subprocess_exec(
                '/opt/nikita-web-venv/bin/python', '/opt/nikita-web/web_worker.py',
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
                env={'PATH':'/usr/bin:/bin','HOME':'/var/lib/nikita-web','PLAYWRIGHT_BROWSERS_PATH':'/opt/nikita-web-browsers',
                     'PI_PUBLIC_BROWSER_EGRESS':os.environ.get('PI_PUBLIC_BROWSER_EGRESS','')})
            work = asyncio.create_task(proc.communicate(json.dumps(data, ensure_ascii=False).encode()))
            tasks.append(work)
            if action == 'browser':
                # Native callers keep the request side open; closing it cancels the job.
                disconnected = asyncio.create_task(reader.read(1))
                tasks.append(disconnected)
                done, _ = await asyncio.wait(tasks, timeout=WORKER_TIME, return_when=asyncio.FIRST_COMPLETED)
                if disconnected in done or work not in done:
                    raise ValueError('Browser job cancelled or timed out')
            output, _ = await asyncio.wait_for(work, WORKER_TIME)
            if proc.returncode or len(output) > 1_000_000:
                raise ValueError('Web worker failed')
            json.loads(output)
        finally:
            if proc:
                try: os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError: pass
                await proc.wait()
            for task in tasks:
                if not task.done(): task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            LIMIT.release()
    except Exception:
        output = b'{"error":"Web job unavailable, busy, or timed out; do not claim successful verification."}'
    try:
        writer.write(output.rstrip(b'\n') + b'\n')
        await writer.drain()
    except ConnectionError:
        pass
    finally:
        writer.close()
        try: await writer.wait_closed()
        except ConnectionError: pass

async def main():
    address = Path('/run/nikita-web/worker.sock')
    address.unlink(missing_ok=True)
    server = await asyncio.start_unix_server(handle, str(address), limit=10000)
    address.chmod(0o660)
    # Grant only traversal and access to this socket, never membership in the Telegram group.
    subprocess.run(['/usr/bin/setfacl', '-m', 'u:pi-browser:--x', str(address.parent)], check=True)
    subprocess.run(['/usr/bin/setfacl', '-m', 'u:pi-browser:rw-', str(address)], check=True)
    subprocess.run(['/usr/bin/setfacl','-m','u:pi-tg-dim:--x',str(address.parent)],check=True)
    subprocess.run(['/usr/bin/setfacl','-m','u:pi-tg-dim:rw-',str(address)],check=True)
    async with server:
        await server.serve_forever()

if __name__ == '__main__':
    asyncio.run(main())
