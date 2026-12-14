"""Distribution boundary, independent of the private Save registry."""
import hashlib
import json
from pathlib import PurePosixPath
import re

PANEL='srv/pi-workspaces/browser/rootfs/opt/pi-web/'
TG='srv/pi-workspaces/nikita/rootfs/opt/projects/tg-agent/'
ENGINE='usr/local/lib/pi-telegram/engine/'
NOTES='var/lib/nikita-publications/'
EDITOR='opt/curvelab-editor/'
RELEASE='srv/nikita-projects/curvelab/release-c/'
RUNNER='srv/nikita-projects/curvelab/runner-build/'
PACKAGES={PANEL,'opt/pi-web-runtime/',RUNNER,'opt/nikita-dots-pilot/'} | {root+part+'/' for root in (TG,ENGINE) for part in ('mathrender','media-decoder')}
JSON={'etc/nikita-home-save/projects.json','etc/pi-web-instance/model-catalog.json','etc/pi-web-instance/public-notes.json','usr/local/lib/pi-tools/policy.json',ENGINE+'tool-policy.json'} | {p+n for p in PACKAGES for n in ('package.json','package-lock.json')}
EDITOR_FILES={'package.json','package-lock.json','project/curvelab.html','public/loopform.html','public/shell.html','public/presence.js','public/favicon.svg','public/editor/chrome.css','public/editor/camera.js','public/editor/selection-hover.js','server/editor-auth.ts','server/main.ts','server/presence.ts'}
EXAMPLES={'public/editor/examples/'+n+'.'+ext for n in ('night-optics','gravitational-lens','tidal-observatory','vira') for ext in ('json','svg')}

EDITOR_FILES.update({'AGENTS.md','README.md','INSTALL.md','deploy/README.md','docs/CODE-MAP.md','docs/EDITOR-AUDIT.md','docs/notes/editor.md','docs/notes/camera.md','docs/notes/selection.md','docs/notes/collaboration.md'})
EDITOR_FILES.update('tests/'+name for name in ('camera.cjs','chrome-browser.mjs','editor-audit.mjs','geometry-regressions.cjs','standalone.mjs'))
EXAMPLES.update('tests/'+name for name in ('build-glass.cjs','dependent-curves.cjs','lens-browser.mjs','light-browser.mjs','night-optics-browser.mjs','optics.cjs','tidal-browser.mjs','vira-browser.mjs','build-cathedral.py'))
EXAMPLES.update('public/editor/'+name for name in ('glass-curves.js','light-panel.css','light-panel.js','light-theatre.js'))
EXAMPLES.update('public/editor/examples/'+name for name in ('cathedral.json','cathedral.svg','cathedral.png','vespers.json','vespers.js','vespers-A.svg','vespers-B.svg'))

def check_public_path(name):
    p=PurePosixPath(name)
    if p.is_absolute() or '..' in p.parts or str(p)!=name:raise ValueError('Invalid public source path')
    if name.startswith('opt/nikita-alexandria/'):
        allowed=name.split('/',2)[2] in {
            'catalog.py','group_catalog.py','library.py','meridian.py','room_features.py',
            'room_import.py','room_index.py','room_research.py','room_studies.py',
            'room_updates.py','schema.sql','source.py','storage.py','sync.py',
            'synthetic.py','tool.json','worker.py',
        }
    elif name.startswith(RUNNER):
        allowed=name[len(RUNNER):] in {'Dockerfile','package.json','package-lock.json'}
    elif name.startswith((EDITOR,RELEASE)):
        allowed=(name[len(EDITOR):] in EDITOR_FILES if name.startswith(EDITOR) else
                 name[len(RELEASE):] in EDITOR_FILES | EXAMPLES | {'public/editor/dependent-curves.js','server/editor-chrome.ts'})
    elif name.startswith('var/lib/'):
        allowed=name.startswith(NOTES) and re.fullmatch(r'(?:index(?:\.owner)?|[a-f0-9]{24})\.json',name[len(NOTES):])
    elif name.startswith('var/www/'):
        allowed=name in {'var/www/pi-web-public/'+n for n in ('index.html','riemann.jpg','morok/index.html','morok/morok.json')}
        allowed |= name in {'var/www/pi-web-card/'+n for n in ('home.html','robots.txt','share.html','pi-web-card-v2.png','pi-web-card-c83fed50.png','pi-web-install-graphite.png','pi-web-curl-graphite-v4.png')}
        allowed |= name in {'var/www/nikita-site/'+n for n in ('app.js','style.css','index.html')} or (name.startswith('var/www/nikita-site/vendor/') and p.suffix in ('.js','.css','.woff2') and not any(s.startswith('.') for s in p.parts))
    else:
        private={'work','workspaces','alexandria-data','alexandria-inbox','release-a','release-b','release-c','data','sessions','users','uploads','backups','code-backups','.snapshots','node_modules','.git','messages','photos','.article-links','__pycache__'}
        allowed=not private.intersection(p.parts) and p.suffix.lower() not in {'.zip','.tar','.gz','.tgz','.db','.session','.sqlite','.sqlite3','.env','.pem','.key','.mp4','.ogg','.jpg','.jpeg','.webp','.ext4'}
        if name.startswith('opt/projects/') or name.startswith(PANEL+'projects/'):allowed=False
        if name.startswith('srv/') and not name.startswith((PANEL,TG,'srv/pi-workspaces/browser/rootfs/opt/site-entry/')):allowed=False
        if p.suffix=='.json' and name not in JSON:allowed=False
        if name.startswith('etc/pi-web-speech/'):
            allowed=name in ('etc/pi-web-speech/@@INSTANCE@@/worker.py','etc/pi-web-speech/@@INSTANCE@@/enabled')
        if name.startswith('etc/pi-web-instance/') and name not in JSON and p.name!='public-browser.nft':allowed=False
    if not allowed:raise ValueError('Instance content is not public software: '+name)

def check_notes(root, files):
    """Accept only exact public documents, not arbitrary files from the owner index."""
    load=lambda name:json.loads((root/name).read_bytes())
    legacy=load('etc/pi-web-instance/public-notes.json')
    owners=load(NOTES+'index.owner.json'); index=load(NOTES+'index.json')
    hashes={r['id']:(r['slug'],r['sha256']) for r in legacy}
    expected={NOTES+'index.json',NOTES+'index.owner.json'}; slugs=set(); seen=set()
    if len(legacy)!=16 or len(legacy)!=len(hashes) or any(set(r)!={'id','slug','sha256'} for r in legacy) or len(owners)!=24 or len(index)!=len(owners):raise ValueError('Invalid Notes indexes')
    for r,public in zip(owners,index):
        key,slug=r['id'],r['slug']; auto=key not in hashes
        if not re.fullmatch('[a-f0-9]{24}',key) or key in seen or slug in slugs or not re.fullmatch(r'\d{4}-\d{2}-\d{2}/[a-z0-9]+(?:-[a-z0-9]+)*',slug):raise ValueError('Invalid public permalink')
        if set(r)!=({'id','title','created','slug'} | ({'publicSha256'} if auto else set())) or public!={k:v for k,v in r.items() if k!='publicSha256'}:raise ValueError('Private Notes metadata')
        doc=load(NOTES+key+'.json'); seen.add(key);slugs.add(slug);expected.add(NOTES+key+'.json')
        digest=hashlib.sha256(json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        receipt=(doc.get('publicSlug'),r.get('publicSha256')) if auto else hashes[key]
        if receipt!=(slug,digest) or set(doc)!=({'id','title','created','body'} | ({'publicSlug'} if auto else set())) or any(doc[k]!=r[k] for k in ('id','title','created')):raise ValueError('Unverified public Note')
    if not hashes.keys()<=seen or expected!={n for n in files if n.startswith(NOTES)}:raise ValueError('Unexpected or missing Notes document')
