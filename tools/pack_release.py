#!/usr/bin/env python3
"""Build a deterministic distribution using an explicit allowlist (not the checkout)."""
import argparse, gzip, hashlib, io, json, tarfile
from pathlib import Path
from prepare import REPO, verify
from install_config import VERSION

TOP='pi-web-v'+VERSION
EXTRA=('LICENSE README.md HISTORY.md deployment/source.json deployment/reference-defaults.json deployment/bindings.json deployment/binaries.json deployment/platform.json deployment/dependencies.json deployment/ownership.json tools/prepare.py tools/content_boundary.py tools/test_projects.py tools/test_web_read.py tools/test_pi_runtime.py tools/check.py tools/panel-smoke.py tools/install_config.py tools/ubuntu_install.py tools/apt_wait.py tools/test_installer.py tools/test_notes.py tools/pack_release.py tools/check_release_preface.py docs/reference-install.md docs/ubuntu-install.md docs/reference-review.md docs/licenses/README.md docs/licenses/dompurify.txt docs/licenses/inter-OFL.txt docs/licenses/katex-MIT.txt docs/licenses/katex-fonts-OFL.txt docs/licenses/marked.txt docs/licenses/pi-MIT.txt docs/licenses/plotly-MIT.txt').split()

EXTRA.extend(('tools/alexandria_runtime.py', 'tools/test_alexandria.py', 'docs/alexandria.md'))
EXTRA.extend('tools/recovery/'+name for name in ('test_memory.py','test_real.py','test_routes.py','test_panel.mjs','test_web.mjs','test_runner.py','test_exam.py','exam.mjs','run.py'))

def selected(manifest):return sorted(['rootfs/'+n for n in manifest['files']]+EXTRA)

def pack(dest):
    manifest,_=verify()
    defaults=json.loads((REPO/'deployment/reference-defaults.json').read_bytes())
    if defaults['browserSystem'] or any(defaults['roleFiles'].values()):raise ValueError('Private instructions in defaults')
    web=defaults['browserSettings']
    records=[web['compatibility'],web['profiles']['web']]
    for key,count in (('nikita',11),('dim',10)):
        account=defaults['accounts'][key];catalog=account['catalog']
        if len(catalog)!=count or set(account['profiles'])!={e['id'] for e in catalog} or len(account['profiles'])!=count:
            raise ValueError('Profile catalog mismatch')
        if not all(e['label'] and not e.get('chatId') and not e.get('chatIds') for e in catalog):
            raise ValueError('Missing label or a live peer in the reference catalog')
        records.extend([account['settings'],*account['profiles'].values()])
    for record in records:
        for k,value in record.items():
            if value and (k in {'basePrompt','character','customPrompt','nikitaCharacter','nikitaRules','root','publicNotes','memoryResetAt','memoryEpoch'} or k.startswith('tail') and not k.endswith('On')):
                raise ValueError('Private state in reference settings: '+k)
    with dest.open('xb') as raw,gzip.GzipFile(filename='',mode='wb',fileobj=raw,mtime=0) as gz,tarfile.open(fileobj=gz,mode='w|',format=tarfile.PAX_FORMAT) as out:
        for name in selected(manifest):
            f=REPO/name
            if f.is_symlink() or not f.is_file():raise ValueError('Unexpected source: '+name)
            data=f.read_bytes();meta=tarfile.TarInfo(TOP+'/'+name);meta.size=len(data);meta.mode=0o644
            out.addfile(meta,io.BytesIO(data))
    return hashlib.sha256(dest.read_bytes()).hexdigest()
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('archive',type=Path);a=ap.parse_args();digest=pack(a.archive);a.archive.with_suffix('.gz.sha256').write_text(digest+'  '+a.archive.name+'\n');print(digest,a.archive.name)
