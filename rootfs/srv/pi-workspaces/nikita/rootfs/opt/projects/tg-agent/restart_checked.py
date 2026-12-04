#!/usr/bin/env python3
"""Detached startup rollback. Never snapshots/restores credentials or conversations."""
import ast
import fcntl
import hashlib
from pathlib import Path
import shutil
import socket
import subprocess
import time

ROOT = Path(__file__).resolve().parent
FILES = ('agent_server.py','agent_runtime.py','lc_recovery.py','piweb_recall.py','telegram_search.py','model_settings.py','recent_context.py','lightcone_context.py','lightcone_archive.py','debri_archive.py','rich_replies.py','telegram_blocks.py','lightcone-agent.md','agent_tools.ts','approval_state.py',
         'conversation_profiles.py','image_delivery.py','tool_policy.py','reply_delivery.py','public_site.py','character.md','working-rules.md','channel-agent.md','owner-agent.md','guest-agent.md','live_archive.py','telegraph_publish.py')


def cmd(*args):
    return subprocess.run(args,capture_output=True,text=True,timeout=30)


def good(root=ROOT):
    before = cmd('systemctl','show','-p','MainPID','--value','tg-agent').stdout.strip()
    time.sleep(8)
    after = cmd('systemctl','show','-p','MainPID','--value','tg-agent').stdout.strip()
    if before in ('','0') or before != after or cmd('systemctl','is-active','--quiet','tg-agent').returncode:
        return False
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
            client.settimeout(3)
            client.connect(str(root/'agent-bridge.sock'))
            client.sendall(b'{"token":"health-check-invalid"}\n')
            return b'error' in client.recv(2000)
    except OSError:
        return False


def checked_generation(store, review_directory, owner_directory, panel_uid, base, target, verify_loaded):
    """Detached-core adapter. Provision under the independent maintainer before enabling a live caller.

    verify_loaded is a trusted site probe of loaded code/environment and application behavior, not a bot reply.
    No target service, path, command, or probe is accepted from the panel or a chat.
    """
    if store.scope!='core':raise PermissionError('Fixed core target required')
    # Never run this mode out of the writable Telegram installation used by today's legacy unit.
    helper=Path('/usr/local/lib/pi-tools/restart_checked.py')
    if Path(__file__).resolve()!=helper or any(p.lstat().st_uid!=0 or p.lstat().st_mode&0o022 for p in (helper,helper.parent)):
        raise PermissionError('Independent checked updater not provisioned')
    engine=Path('/srv/pi-workspaces/nikita/rootfs/opt/projects/tg-agent')
    def restart_and_probe(version):
        result=cmd('/usr/bin/systemctl','restart','tg-agent.service')
        return result.returncode==0 and good(engine) and verify_loaded(version) is True
    # Recovery does not need the bot, an unexpired approval, or even a pending proposal.
    restored=store.recover(restart_and_probe)
    if restored is not None:return restored
    return store.apply_core(base,target,review_directory,owner_directory,panel_uid,restart_and_probe)


def main():
    with (ROOT/'restart.lock').open('w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        try:
            for name in FILES:
                if name.endswith('.py'): ast.parse((ROOT/name).read_text())
            shared = Path('/usr/local/lib/pi-tools')
            catalog = '\n'.join(hashlib.sha256((shared/name).read_bytes()).hexdigest()
                                for name in ('policy.json','registry.ts','browser.ts'))
        except Exception:
            return 1  # Leave current running process untouched on syntax failure.
        last = ROOT/'last-good'
        marker = last/'shared-catalog.sha256'
        cmd('systemctl','restart','tg-agent')
        if good():
            last.mkdir(exist_ok=True)
            for name in FILES: shutil.copy2(ROOT/name,last/name)
            marker.write_text(catalog)
            (ROOT/'restart-result.txt').write_text('Restart successful.\n')
            return 0
        if not marker.is_file() or marker.read_text() != catalog:
            (ROOT/'restart-result.txt').write_text('Startup failed; no known-good snapshot for this shared catalog. Manual recovery needed.\n')
            return 1
        for name in FILES:
            if not (last/name).is_file():
                (ROOT/'restart-result.txt').write_text('Startup failed; known-good source missing. Manual recovery needed.\n')
                return 1
        for name in FILES: shutil.copy2(last/name,ROOT/name)
        cmd('systemctl','restart','tg-agent')
        ok = good()
        (ROOT/'restart-result.txt').write_text('Startup failed; previous known-good sources restored. Recovery '+('successful' if ok else 'failed')+'.\n')
        return 0 if ok else 1


if __name__=='__main__':
    import sys
    if sys.argv[1:]: raise SystemExit('No self-update CLI on the legacy restart service')
    raise SystemExit(main())
