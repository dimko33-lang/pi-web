"""Build the two immutable versions for the existing checked selector. No live installs or service operations."""
import hashlib,json,os,shutil,stat,subprocess,sys,tarfile,tempfile
from pathlib import Path,PurePosixPath
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE/'candidate/usr/local/lib/pi-tools'));import checked_versions as v
E=Path('/srv/pi-workspaces/nikita/rootfs/opt/projects/tg-agent');P=Path('/srv/pi-workspaces/browser/rootfs/opt/pi-web');T=Path('/usr/local/lib/pi-tools');IPC=Path('/usr/local/lib/pi-telegram');U=Path('/etc/systemd/system');STORE=HERE/'versions'

def draft():return json.loads((HERE/'source-draft.json').read_bytes())['changes']
# Preserve path layout, including the venv's external interpreter and the ELF loader. No account store or user HOME.
DIRS={'venv':E/'venv','python-lib':Path('/usr/lib/python3.12'),'native-libs':Path('/usr/lib/x86_64-linux-gnu'),'node':Path('/opt/node22'),'pi':Path('/opt/pi-web-runtime'),'panel-node':P/'node_modules','decoder':E/'media-decoder','math':E/'mathrender','notes':Path('/usr/local/lib/pi-nikita-notes')}
SINGLES=[Path('/usr/bin/python3.12'),Path('/usr/bin/python3'),Path('/usr/bin/env'),Path('/usr/local/bin/node'),Path('/usr/local/bin/pi'),Path('/usr/lib64/ld-linux-x86-64.so.2'),Path('/etc/python3.12/sitecustomize.py')]

TG_READER=E.parents[1]/'pi-web/server/pi-context-reader.mjs'
HOST_TAILS=[Path('/usr/lib/llvm-18/lib/libLLVM.so.1'),Path('/usr/lib/llvm-18/lib/libclang-cpp.so.18.1'),Path('/usr/lib/locale/C.utf8')]

def sha(f):
 with f.open('rb') as s:return hashlib.file_digest(s,'sha256').hexdigest()
def canon(x):return json.dumps(x,sort_keys=True,separators=(',',':')).encode()
def private_source(p):return p.name in ('config.py',) or p.name.startswith('.') or p.suffix in ('.pyc','.log','.sqlite3','.session') or '__pycache__' in p.parts

def entries():
 files=set(p for p in E.iterdir() if p.suffix in ('.py','.ts') and not private_source(p));files.update([TG_READER,IPC/'account_ipc.py',IPC/'original_service.py',Path('/usr/local/lib/nikita-salon-piwep.py'),Path('/usr/local/lib/nikita-salon-history.py'),P/'package.json',P/'package-lock.json'])
 files.update([Path('/usr/local/lib/curvelab-runner.py'),Path('/usr/local/lib/pi-project-storage.py')])
 # Some changes do not touch the runner or its unit overlays; they still need a full projection.
 for rel in ('tg-agent.service.d/profile-account.conf','curvelab-runner@.service.d/profile-versions.conf'):
  if (U/rel).is_file():files.add(U/rel)
 for root in [P/'server',P/'public',T]:files.update(p for p in root.rglob('*') if p.is_file() and not private_source(p))
 for r in draft():
  if r['before'] is not None:files.add(Path(r['path']))
 return sorted(files)

def copy_code(code,p,src):
 if src.is_symlink() or not src.is_file():raise ValueError('Unexpected code member: '+str(src))
 dst=code/str(p).lstrip('/');dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dst);dst.chmod(0o644)

def archive(out, paths):
 # Source roots are fixed; do not record uid, ACLs, xattrs, capabilities or privileged mode bits.
 with tarfile.open(out,'w',format=tarfile.PAX_FORMAT,dereference=False) as tar:
  def add(p):
   s=p.lstat();info=tarfile.TarInfo(str(p).lstrip('/'));info.mtime=0
   if stat.S_ISDIR(s.st_mode):
    info.type=tarfile.DIRTYPE;info.mode=0o755;tar.addfile(info)
    for q in sorted(p.iterdir()):add(q)
   elif stat.S_ISLNK(s.st_mode):info.type=tarfile.SYMTYPE;info.linkname=os.readlink(p);info.mode=0o777;tar.addfile(info)
   elif stat.S_ISREG(s.st_mode):
    with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW),'rb') as f:
     st=os.fstat(f.fileno());info.size=st.st_size;info.mode=0o755 if st.st_mode&0o111 else 0o644;tar.addfile(info,f)
   else:raise ValueError('Unexpected environment member: '+str(p))
  for p in paths:add(p)

def platform():
 # The OS and the installed unit policy are checked separately from the versioned runtime bytes.
 fixed={};
 for unit in ('tg-agent.service','pi-nikita.service','nikita-restart.service','curvelab-runner@.service','pi-telegram-history@nikita.socket'):
  for p in [U/unit,*sorted((U/(unit+'.d')).glob('*.conf'))]:
   if p.name!='98-nikita-checked.conf':fixed[str(p)]=sha(p)
 for s in ['/etc/os-release','/usr/lib/systemd/systemd','/usr/bin/bwrap','/usr/bin/docker']:
  fixed[s]=sha(Path(s))
 return v.digest({'machine':os.uname().machine,'kernel':os.uname().release,'host':fixed})

def build():
 if STORE.exists() or not str(HERE).startswith('/root/nikita-core-check.') or os.getuid()!=0:raise ValueError('Private empty staging required')
 if shutil.disk_usage(HERE).free<6_500_000_000:raise ValueError('Insufficient staging space')
 STORE.mkdir();c=STORE/'core';c.mkdir();g=c/'generations';g.mkdir();(c/'spent').mkdir();build=HERE/'build';build.mkdir();env=build/'environment';env.mkdir();code=build/'code';code.mkdir();paths=entries()
 for r in draft():
  p=Path(r['path']);assert (sha(p) if p.is_file() else None)==r['before'] and not p.is_symlink(),p
  assert sha(HERE/'candidate'/str(p).lstrip('/'))==r['candidate'],p
 for p in paths:copy_code(code,p,p)
 # All restart-relevant source is mapped; secrets/personal prompts and state are explicitly external.
 (build/'platform.sha256').write_text(platform());archive(env/'system.tar',SINGLES);archive(env/'tails.tar',HOST_TAILS)
 for key,p in DIRS.items():archive(env/(key+'.tar'),[p]);print('sealed',key,flush=True)
 base,_=v.bundle_identity(build,'core');build.rename(g/base);subprocess.run(['cp','-a','--reflink=auto',str(g/base),str(build)],check=True)
 for r in draft():
  p=Path(r['path']);copy_code(build/'code',p,HERE/'candidate'/str(p).lstrip('/'))
 target,_=v.bundle_identity(build,'core');build.rename(g/target);store=version_store();v.put(store.statefile,dict(active=base,previous=None,pending=None));v.put(HERE/'pair.json',{'base':base,'target':target});print('pair',base,target,'code members',len(paths),flush=True)

def version_store():return v.Versions(STORE,'core',lambda k:k==platform())

from contextlib import contextmanager
@contextmanager
def read_tar(path):
 if path.suffix!='.zst':
  with tarfile.open(path,'r:') as t:yield t
 else:
  with subprocess.Popen(['/usr/bin/zstd','-dc','--',str(path)],stdout=subprocess.PIPE) as dec:
   try:
    with tarfile.open(fileobj=dec.stdout,mode='r|') as t:yield t
    while dec.stdout.read(1024*1024):pass
    if dec.wait()!=0:raise ValueError('Damaged runtime archive')
   finally:dec.stdout.close()
def materialize(key,dest):
 st=version_store();st.verified(key);gen=st.root/'generations'/key
 if dest.exists():raise ValueError('Materialize into an empty, independently owned directory')
 dest.mkdir(mode=0o755);dest.chmod(0o755);links={};members=set();dirs={dest}
 def mkdirs(p):
  # Bind-mounted children must be traversable even when the operator uses umask 077.
  if p not in dirs:
   mkdirs(p.parent);p.mkdir(mode=0o755);p.chmod(0o755);dirs.add(p)
 for arc in sorted((gen/'environment').glob('*.tar*')):
  with read_tar(arc) as t:
   for m in t:
    rel=PurePosixPath(m.name)
    if rel.is_absolute() or '..' in rel.parts or not rel.parts or m.name in members:raise ValueError('Bad archive path')
    members.add(m.name);p=dest/rel;mkdirs(p.parent)
    if m.isdir():mkdirs(p)
    elif m.isfile():
     with p.open('xb') as out:shutil.copyfileobj(t.extractfile(m),out,1024*1024)
     p.chmod(m.mode&0o755)
    elif m.issym():links[p]=m.linkname
    else:raise ValueError('Bad archive member')
 for p in (gen/'code').rglob('*'):
  if p.is_file():
   rel=p.relative_to(gen/'code');mkdirs((dest/rel).parent);copy_code(dest,Path('/')/rel,p)
 # No writes through archive links. Even an absolute symlink is resolved only in the service's own root.
 for p,s in links.items():p.symlink_to(s)
 return dest

def audit_payload(key,dest):
 gen=version_store().root/'generations'/key;seen=set();files=total=0
 def compare(rel,kind,mode,source=None,link=None):
  nonlocal files,total
  p=dest/rel;s=p.lstat();seen.add(rel)
  if kind=='dir':assert stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o755,rel
  elif kind=='link':assert stat.S_ISLNK(s.st_mode) and os.readlink(p)==link,rel
  else:
   assert stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==mode,rel
   with p.open('rb') as f:assert hashlib.file_digest(f,'sha256').digest()==hashlib.file_digest(source,'sha256').digest(),rel
   files+=1;total+=s.st_size
 for arc in sorted((gen/'environment').glob('*.tar*')):
  with read_tar(arc) as t:
   for m in t:
    if m.isfile():
     with t.extractfile(m) as src:compare(m.name,'file',m.mode&0o755,src)
    else:compare(m.name,'dir' if m.isdir() else 'link',m.mode,link=m.linkname)
 for p in (gen/'code').rglob('*'):
  if p.is_file():
   with p.open('rb') as f:compare(str(p.relative_to(gen/'code')),'file',0o644,f)
 extra=[str(p.relative_to(dest)) for p in dest.rglob('*') if (p.is_symlink() or not p.is_dir()) and str(p.relative_to(dest)) not in seen];assert not extra,extra
 return {'files':files,'bytes':total}

if __name__=='__main__':build()
