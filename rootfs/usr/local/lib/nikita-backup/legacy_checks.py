"""Existing installed speech / public Notes recovery invariants."""
import hashlib, json, os, re, stat

GACRUX_SOCKET='pi-web-gacrux-@@INSTANCE@@.socket'
GACRUX_CONFIG='etc/pi-web-speech/@@INSTANCE@@/'
GACRUX_FILES=(GACRUX_CONFIG+'worker.py',GACRUX_CONFIG+'enabled',GACRUX_CONFIG+'google-key',
 'etc/systemd/system/'+GACRUX_SOCKET,'etc/systemd/system/pi-web-gacrux-@@INSTANCE@@@.service',
 'etc/systemd/system/'+GACRUX_SOCKET+'.d/70-dim-acl.conf')
GACRUX_CLIENT='srv/pi-workspaces/nikita/rootfs/opt/projects/tg-agent/'
ANAM_SOCKET='pi-web-circle-@@INSTANCE@@.socket'
ANAM_KEY=GACRUX_CONFIG+'anam-key'
ANAM_FILES=(ANAM_KEY,'etc/systemd/system/'+ANAM_SOCKET,'etc/systemd/system/pi-web-circle-@@INSTANCE@@@.service',
 'etc/systemd/system/'+ANAM_SOCKET+'.d/70-dim-acl.conf',
 *('opt/nikita-circle-reserve/'+p for p in ('circle_worker.py','circle_render.py','circle_match.py','circle_media.py','requirements.lock','install-runtime.sh')))


def check_anam(root,enabled):
 if ANAM_SOCKET not in enabled and not any(os.path.lexists(root/p) for p in ANAM_FILES):return
 files=ANAM_FILES+GACRUX_FILES+tuple(GACRUX_CLIENT+p for p in ('circle_reply.py','circle_media.py'))
 if any(not (root/p).is_file() or (root/p).is_symlink() for p in files):raise ValueError('Incomplete Anam recovery files')
 key=(root/ANAM_KEY).stat()
 if key.st_uid!=0 or key.st_mode&0o077 or not 0<key.st_size<=1025:raise ValueError('Invalid Anam credential permissions')
 if ANAM_SOCKET in enabled and GACRUX_SOCKET not in enabled:raise ValueError('Anam socket requires Gacrux on restore')


HEYGEN='pi-web-heygen-@@INSTANCE@@'
HEYGEN_FILES=(GACRUX_CONFIG+'heygen-portrait.jpg','etc/systemd/system/'+HEYGEN+'.socket',
 'etc/systemd/system/'+HEYGEN+'@.service','etc/systemd/system/'+HEYGEN+'.socket.d/70-dim-acl.conf',
 *('opt/'+HEYGEN+'/'+p for p in ('heygen_render.py','circle_media.py','circle_match.py','requirements.lock','install-runtime.sh')))

def check_heygen(root,enabled):
 key=root/(GACRUX_CONFIG+'heygen-key'); selector=root/(GACRUX_CONFIG+'circle-provider')
 selected=os.path.lexists(selector) and not selector.is_symlink() and selector.is_file() and selector.read_bytes().strip()==b'heygen'
 installed=any(os.path.lexists(root/p) for p in HEYGEN_FILES)
 active=HEYGEN+'.socket' in enabled
 if not (selected or installed or active):return
 files=HEYGEN_FILES+tuple(GACRUX_CLIENT+p for p in ('circle_reply.py','circle_media.py'))
 if any(not (root/p).is_file() or (root/p).is_symlink() for p in files):raise ValueError('Incomplete HeyGen recovery files')
 if any(not (root/p).is_file() for p in GACRUX_FILES):raise ValueError('HeyGen requires the saved Gacrux worker')
 if active!=selected:raise ValueError('Inconsistent HeyGen socket and selector')
 if active or os.path.lexists(key):
  if key.is_symlink() or not key.is_file():raise ValueError('Missing HeyGen credential')
  s=key.stat()
  if s.st_uid!=0 or s.st_mode&0o077 or not 0<s.st_size<=1025:raise ValueError('Invalid HeyGen credential permissions')
 state=root/('var/lib/private/'+HEYGEN)
 if os.path.lexists(state) and (state.is_symlink() or not state.is_dir() or state.stat().st_mode&0o077):raise ValueError('Invalid private HeyGen receipts directory')

def check_gacrux(root):
 if not any(os.path.lexists(root/p) for p in GACRUX_FILES):return
 files=GACRUX_FILES+tuple(GACRUX_CLIENT+p for p in ('spoken_reply.py','media-decoder/voice-pack.cjs','media-decoder/package.json','media-decoder/package-lock.json'))
 if any(not (root/p).is_file() or (root/p).is_symlink() for p in files):raise ValueError('Incomplete Gacrux speech recovery files')
 cred=(root/(GACRUX_CONFIG+'google-key')).stat()
 if cred.st_uid!=0 or cred.st_mode&0o077 or not 0<cred.st_size<=1025:raise ValueError('Invalid Gacrux speech credential permissions')

PUBLIC_WEB_FILES=(
 'opt/nikita-web/install-runtime.sh','opt/nikita-web/requirements.lock','opt/nikita-web/web_service.py','opt/nikita-web/web_worker.py',
 'etc/systemd/system/nikita-web.service','etc/systemd/system/nikita-web.service.d/70-public-browser.conf',
 'etc/pi-web-instance/public-browser.nft','etc/pi-web-instance/public-notes.json',
 'etc/systemd/system/nikita-history-view.service','etc/systemd/system/nikita-history-view.socket','usr/local/lib/nikita-history-view.py',
 'etc/nginx/sites-available/dimko33-reader','etc/nginx/sites-available/pi-web-public','etc/nginx/conf.d/nikita-salon-access.conf',
 'etc/nginx/snippets/nikita-public-site.conf','etc/nginx/snippets/pi-web-owner-notes.conf',
 'var/www/pi-web-card/robots.txt','var/www/nikita-site/index.html','var/www/nikita-site/app.js','var/www/nikita-site/style.css',
 'var/www/nikita-site/vendor/marked.js','var/www/nikita-site/vendor/purify.js','var/www/nikita-site/vendor/plotly.js',
 'var/www/nikita-site/vendor/katex/katex.min.js','var/www/nikita-site/vendor/katex/katex.min.css',
 'var/lib/nikita-publications/index.owner.json','etc/systemd/system/tg-agent.service.d/45-public-site.conf',
 'srv/pi-workspaces/nikita/rootfs/opt/projects/tg-agent/public_site.py',
 'srv/pi-workspaces/nikita/rootfs/opt/pi-web/data/conversation-profiles.json',
 'srv/pi-workspaces/browser/rootfs/opt/pi-web/server/conversation-profiles.ts',
)

def check_public_web(root):
 if any(not (root/p).is_file() for p in PUBLIC_WEB_FILES):raise ValueError('Public web runtime or Notes reader files missing from Save')
 manifest=root/'etc/pi-web-instance/public-notes.json'
 s=manifest.lstat()
 if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022:raise ValueError('Invalid public Notes manifest ownership')
 legacy=json.loads(manifest.read_bytes())
 owner=json.loads((root/'var/lib/nikita-publications/index.owner.json').read_bytes())
 rows=[(r,r['sha256'],False) for r in legacy]
 rows.extend((r,r['publicSha256'],True) for r in owner if 'publicSha256' in r)
 ids,slugs=set(),set()
 for r,digest,automatic in rows:
  identity,slug=r['id'],r['slug']
  if (not re.fullmatch('[a-f0-9]{24}',identity) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}/[a-z0-9]+(?:-[a-z0-9]+)*',slug)
     or identity in ids or slug in slugs):raise ValueError('Invalid public Notes permalink')
  ids.add(identity);slugs.add(slug)
  article=root/'var/lib/nikita-publications'/(identity+'.json')
  if article.is_symlink():raise ValueError('Invalid public Notes file')
  doc=json.loads(article.read_bytes())
  raw=json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
  if (doc.get('id')!=identity or hashlib.sha256(raw).hexdigest()!=digest
      or (automatic and ('share' in r or doc.get('publicSlug')!=slug))):
   raise ValueError('Public Notes content does not match its saved publication receipt')

