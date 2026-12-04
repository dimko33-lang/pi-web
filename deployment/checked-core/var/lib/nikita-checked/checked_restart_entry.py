#!/usr/bin/python3
"""Independent entry for the existing detached service. Never execute a file from the Telegram workspace as root."""
import os,stat,sys
from pathlib import Path
base=Path('/var/lib/nikita-checked');entry=base/'checked_restart_entry.py'
if os.getuid()!=0 or Path(__file__).resolve()!=entry or sys.argv[1:] not in ([],['--verify-boot']) or not sys.flags.isolated:raise SystemExit('Protected checked restart only')
lib=base/'candidate/usr/local/lib/pi-tools/checked_versions.py'
for p in [*entry.parents,*lib.parents,lib,entry,base/'site_update.py',base/'layout.py',base/'projection.py',base/'portal.py',base/'boot_select.py']: 
 st=p.lstat()
 if st.st_uid or stat.S_ISLNK(st.st_mode) or st.st_mode&0o022:raise SystemExit('Unprotected checked updater')
sys.path.insert(0,str(base));import site_update
if __name__=='__main__':print(site_update.verify_boot() if sys.argv[1:] else site_update.main(),flush=True)
