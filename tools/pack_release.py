#!/usr/bin/env python3
"""Build a deterministic distribution using an explicit allowlist (not the checkout)."""
import argparse, gzip, hashlib, io, json, tarfile
from pathlib import Path
from prepare import REPO, verify
from install_config import VERSION

TOP='pi-web-v'+VERSION
EXTRA=('LICENSE README.md HISTORY.md deployment/source.json deployment/reference-defaults.json deployment/bindings.json deployment/binaries.json deployment/platform.json deployment/dependencies.json deployment/ownership.json tools/prepare.py tools/content_boundary.py tools/test_projects.py tools/test_web_read.py tools/test_pi_runtime.py tools/check.py tools/panel-smoke.py tools/install_config.py tools/ubuntu_install.py tools/prepare_room.py tools/apt_wait.py tools/test_installer.py tools/test_notes.py tools/test_checked_core.py tools/pack_release.py tools/check_release_preface.py docs/reference-install.md docs/ubuntu-install.md docs/checked-core.md docs/reference-review.md docs/licenses/README.md docs/licenses/dompurify.txt docs/licenses/inter-OFL.txt docs/licenses/katex-MIT.txt docs/licenses/katex-fonts-OFL.txt docs/licenses/marked.txt docs/licenses/pi-MIT.txt docs/licenses/plotly-MIT.txt').split()

# Recovery sources are shipped separately from the fresh-install rootfs. The
# live selector, sealed pair, credentials, decisions and receipts are private.
CHECKED_CORE = (
    'etc/systemd/system-generators/nikita-checked',
    'etc/systemd/system/nikita-checked-boot.service',
    'etc/systemd/system/nikita-restart.path',
    *(f'etc/systemd/system/{unit}.d/98-nikita-checked.conf' for unit in (
        'curvelab-runner@.service', 'nikita-restart.service', 'pi-nikita.service', 'tg-agent.service')),
    *('var/lib/nikita-checked/'+name for name in (
        'boot_select.py', 'bridge_probe.py', 'checked_restart_entry.py', 'layout.py',
        'portal.py', 'projection.py', 'site_update.py', 'boot-guard.conf', 'updater.conf',
        'nikita-restart.path', 'nikita-checked-boot.service', 'candidate/usr/local/lib/pi-tools/checked_versions.py')),
)

def selected(manifest):return sorted(['rootfs/'+n for n in manifest['files']]+EXTRA+['deployment/checked-core/'+n for n in CHECKED_CORE])

def pack(dest):
    manifest,_=verify()
    if not all(e['label'] for e in json.loads((REPO/'deployment/reference-defaults.json').read_bytes())['catalog']):
        raise ValueError('Publication hold: unresolved private label in the reference catalog')
    with dest.open('xb') as raw,gzip.GzipFile(filename='',mode='wb',fileobj=raw,mtime=0) as gz,tarfile.open(fileobj=gz,mode='w|',format=tarfile.PAX_FORMAT) as out:
        for name in selected(manifest):
            f=REPO/name
            if f.is_symlink() or not f.is_file():raise ValueError('Unexpected source: '+name)
            data=f.read_bytes();meta=tarfile.TarInfo(TOP+'/'+name);meta.size=len(data);meta.mode=0o644
            out.addfile(meta,io.BytesIO(data))
    return hashlib.sha256(dest.read_bytes()).hexdigest()
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('archive',type=Path);a=ap.parse_args();digest=pack(a.archive);a.archive.with_suffix('.gz.sha256').write_text(digest+'  '+a.archive.name+'\n');print(digest,a.archive.name)
